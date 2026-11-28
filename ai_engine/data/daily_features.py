"""Clean transactions -> one row per merchant-day with every feature.

    python data/daily_features.py --tx X_clean.csv --grid labels.csv --out daily.csv
"""
from __future__ import annotations

import argparse
import hashlib
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

WINDOW = 28
MIN_OWN_HISTORY = 14
PRIOR_STRENGTH = 30
EPS = 1e-12
# spread of the amount magnitude statistic on TRAIN-window normal days with >= 14 days of history (sd 1.093
# instead of 1): the statistic is divided by it so that its probabilities hold on normal days
AMOUNT_Z_SCALE = 1.09
# clean reference: days at least this unusual are left out of the merchant's normal, for at most MASK_MAX_DAYS
# consecutive days (then the change is the new normal)
CLEAN_REFERENCE = False  # built, not validated yet (retrain interrupted)
MASK_EVIDENCE = 3.5
MASK_MAX_DAYS = 14

CHANNELS = {
    "E-commerce (CIB / Edahabia)": "ecom",
    "TPE / POS Terminal": "pos",
    "Mobile App": "app",
    "Contactless / NFC": "nfc",
    "Bank Transfer / Virement": "transfer",
    "Unknown": "unknown",
}
MAIN_CHANNELS = ["ecom", "pos", "app", "nfc"]

DZ_HOLIDAYS_2026 = {
    "2026-01-01": "New Year", "2026-01-12": "Yennayer", "2026-03-20": "Eid al-Fitr",
    "2026-03-21": "Eid al-Fitr (2)", "2026-05-01": "Labour Day", "2026-05-27": "Eid al-Adha",
    "2026-05-28": "Eid al-Adha (2)", "2026-06-16": "Awal Muharram", "2026-06-25": "Ashura",
    "2026-07-05": "Independence Day", "2026-08-25": "Mawlid", "2026-11-01": "Revolution Day",
}
# Fixed-date holidays (Law 63-278 as amended) hold every year; the religious ones follow the lunar calendar,
# are confirmed by moon sighting the evening before and can move by one day, so they are listed per year only
# and unlisted quiet days are also detected from the data (add_day_factors).
DZ_FIXED_HOLIDAYS = {"01-01": "New Year", "01-12": "Yennayer", "05-01": "Labour Day",
                     "07-05": "Independence Day", "11-01": "Revolution Day"}
QUIET_NETWORK_FACTOR = 0.75
QUIET_CHANNEL_FACTOR = 0.85
CATEGORY_SHRINK = 20.0


def daily_activity(tx: pd.DataFrame) -> pd.DataFrame:
    tx = tx.copy()
    tx["ts"] = pd.to_datetime(tx["transaction_date"])
    tx["ch"] = tx["payment_channel"].map(CHANNELS).fillna("unknown")
    key = ["merchant_id", "date"]
    g = tx.groupby(key)

    out = g.size().rename("tx_count").to_frame()
    st = pd.crosstab([tx["merchant_id"], tx["date"]], tx["transaction_status"])
    for s, name in [("Accepted", "accepted"), ("Declined", "declined"),
                    ("Cancelled", "cancelled"), ("Refunded", "refunded")]:
        out[f"n_{name}"] = st[s] if s in st else 0

    valid = tx[tx["amount_valid"]]
    gv = valid.groupby(key)["amount"]
    out["amount_median"] = gv.median()
    out["amount_p90"] = gv.quantile(0.9)
    out["amount_max"] = gv.max()
    acc = valid[valid["transaction_status"] == "Accepted"]
    out["amount_accepted_sum"] = acc.groupby(key)["amount"].sum()
    # largest accepted contactless payment (same payments as rules.py CONTACTLESS_CAP): read only by the priority
    # score (models/priority.py), never by detection
    nfc_acc = tx[(tx["ch"] == "nfc") & (tx["transaction_status"] == "Accepted")]
    out["nfc_accepted_max"] = nfc_acc.groupby(key)["amount"].max()
    out["amount_accepted_max"] = acc.groupby(key)["amount"].max()   # food limit rule (models/rules.py), priority only

    secs = tx["ts"].dt.hour * 3600 + tx["ts"].dt.minute * 60 + tx["ts"].dt.second
    tx["sec"] = secs

    # Longest silence of the day and where it sits. For each merchant-day the gaps are the differences between
    # consecutive edges [0, sorted payment seconds..., 86400]; the longest one (first one on a tie, as np.argmax).
    # Vectorised (was one Python call per merchant-day): same integers, same /3600 floats, same tie rule.
    srt = tx[key + ["sec"]].sort_values(key + ["sec"], kind="stable")
    grp = srt.groupby(key, sort=False)["sec"]
    prev = grp.shift(1).fillna(0).astype(srt["sec"].dtype)
    inner = srt["sec"] - prev                                   # gaps before each payment, in order
    first_max = inner.groupby([srt[k] for k in key], sort=False).idxmax()   # first occurrence of the max
    last = grp.max()
    tail = 86400 - last                                         # gap after the last payment (last edge)
    inner_max = inner.loc[first_max.to_numpy()].set_axis(first_max.index)
    use_inner = inner_max >= tail                               # inner gaps come first: a tie keeps the inner one
    g_start = np.where(use_inner, prev.loc[first_max.to_numpy()].to_numpy(), last.reindex(first_max.index).to_numpy())
    g_end = np.where(use_inner, srt["sec"].loc[first_max.to_numpy()].to_numpy(), 86400)
    gaps = pd.DataFrame({"gap_start_h": g_start.astype(float) / 3600, "gap_end_h": g_end.astype(float) / 3600,
                         "max_gap_hours": np.maximum(inner_max.to_numpy(), tail.reindex(first_max.index).to_numpy())
                         .astype(float) / 3600}, index=first_max.index)
    out["gap_start_h"] = gaps["gap_start_h"]
    out["gap_end_h"] = gaps["gap_end_h"]
    hc = pd.crosstab([tx["merchant_id"], tx["date"]], tx["hour"]).reindex(columns=range(24), fill_value=0)
    for h in range(24):
        out[f"h{h:02d}"] = hc[h]
    out["active_hours"] = g["hour"].nunique()
    out["first_hour"] = g["hour"].min()
    out["last_hour"] = g["hour"].max()
    out["max_gap_hours"] = gaps["max_gap_hours"]

    out["n_cards"] = g["card_token"].nunique()
    first_seen = tx.groupby(["merchant_id", "card_token"])["date"].transform("min")
    tx["new_card"] = first_seen.eq(tx["date"])
    out["new_card_share"] = tx.groupby(key)["new_card"].mean()

    tx["_double"] = tx["dup_count"].fillna(1).astype(int) - 1 if "dup_count" in tx else 0
    tx["_retry"] = tx["is_retry"].astype(str).str.lower().eq("true") if "is_retry" in tx else False
    tx["_bad_amount"] = ~tx["amount_valid"].astype(bool)
    out["n_double"] = tx.groupby(key)["_double"].sum()
    out["n_retry"] = tx.groupby(key)["_retry"].sum()
    out["n_amount_missing"] = tx.groupby(key)["_bad_amount"].sum()
    missing_ch = (tx["payment_channel"].isna() | tx["payment_channel"].eq("Unknown").fillna(False)).astype(bool)
    out["n_channel_missing"] = missing_ch.groupby([tx[k] for k in key]).sum()

    chc = pd.crosstab([tx["merchant_id"], tx["date"]], tx["ch"])
    chd = pd.crosstab([tx["merchant_id"], tx["date"]],
                      tx["ch"].where(tx["transaction_status"] == "Declined"))
    for c in CHANNELS.values():
        out[f"ch_{c}_n"] = chc[c] if c in chc else 0
        out[f"ch_{c}_declined"] = chd[c] if c in chd else 0
    return out.reset_index()


_SHIFT_CACHE: dict = {}          # amount_shift results by fingerprint (see amount_shift); lives as long as the process
_SHIFT_CACHE_MAX = 500_000


def amount_shift(tx: pd.DataFrame, min_history_tx: int = 30) -> pd.DataFrame:
    """Amount test with a real probability: in the merchant's previous WINDOW days,
    25% of payments are above its 75th percentile (q75). If today far more than 25% of
    payments are above that old q75, amounts have shifted up (binomial test).
    Same for the 25th percentile (amounts shifted down). Causal: history only.
    """
    v = tx[tx["amount_valid"].astype(bool) & tx["amount"].gt(0)].copy()
    v["d"] = pd.to_datetime(v["date"])
    # A merchant-day's result depends only on that day's amounts and the amounts of its previous WINDOW days. Each
    # day gets an exact fingerprint (hash of its sorted amounts); a result is reused when the fingerprints of the day
    # and of its window are unchanged. Same numbers as recomputing, but a live refresh (history + a few new days)
    # only computes the days that changed instead of every day again.
    day_fp = {k: hashlib.blake2b(np.sort(a.to_numpy(dtype=float)).tobytes(), digest_size=16).digest()
              for k, a in v.groupby(["merchant_id", "d"])["amount"]}
    if len(_SHIFT_CACHE) > _SHIFT_CACHE_MAX:
        _SHIFT_CACHE.clear()
    rows = []
    for m, g in v.groupby("merchant_id"):
        g = g.sort_values("d")
        days = list(dict.fromkeys(g["d"]))
        for d, today in g.groupby("d"):
            lo = d - pd.Timedelta(days=WINDOW)
            h = hashlib.blake2b(f"{m}|{d:%Y-%m-%d}|{WINDOW}|{min_history_tx}".encode(), digest_size=16)
            for x in days:
                if lo <= x <= d:
                    h.update(x.strftime("%Y%m%d").encode() + day_fp[(m, x)])
            ck = h.digest()
            if ck in _SHIFT_CACHE:
                if _SHIFT_CACHE[ck] is not None:
                    rows.append(_SHIFT_CACHE[ck])
                continue
            past = g[(g["d"] < d) & (g["d"] >= lo)]["amount"]
            if len(past) < min_history_tx:
                _SHIFT_CACHE[ck] = None
                continue
            q25, q50, q75 = past.quantile([0.25, 0.5, 0.75])
            a = today["amount"]
            # magnitude test on log amounts: a spike multiplies every payment, so the mean log-distance to the
            # merchant's usual level (robust centre and spread of the past window) grows with sqrt(n)
            lp = np.log(past.to_numpy())
            centre = np.median(lp)
            spread = max(1.4826 * np.median(np.abs(lp - centre)), 0.2)
            z = np.clip((np.log(a.to_numpy()) - centre) / spread, -4, 4)
            row = (m, d.strftime("%Y-%m-%d"), len(a), int((a > q75).sum()), int((a < q25).sum()), q50, q75,
                   # fsum: exact, so the result does not depend on the order of the day's payments
                   math.fsum(z) / math.sqrt(len(z)), float(np.median(np.log(a.to_numpy())) - centre))
            _SHIFT_CACHE[ck] = row
            rows.append(row)
    return pd.DataFrame(rows, columns=["merchant_id", "date", "n_amount_valid", "n_above_ref_q75",
                                       "n_below_ref_q25", "ref_amount_q50_tx", "ref_amount_q75_tx",
                                       "amount_mag_z", "amount_log_ratio"])


def build_grid(grid_file: str | None, act: pd.DataFrame, tx: pd.DataFrame) -> pd.DataFrame:
    """Every merchant-day that must exist, INCLUDING days with zero transactions
    (those are the interruption signal). History days before the grid are added too
    so test days get a normal reference from train.
    """
    dates = pd.date_range(tx["date"].min(), tx["date"].max()).strftime("%Y-%m-%d")
    first = tx.groupby("merchant_id")["date"].min()
    rows = [(m, d) for m, f in first.items() for d in dates if d >= f]
    grid = pd.DataFrame(rows, columns=["merchant_id", "date"])
    if grid_file:
        req = pd.read_csv(grid_file)[["merchant_id", "date"]]
        grid = pd.concat([grid, req]).drop_duplicates()
    return grid.merge(act, on=["merchant_id", "date"], how="left")


def past_rolling(df: pd.DataFrame, col: str, fn: str, window: int = WINDOW, min_periods: int = 1):
    """Rolling statistic over the merchant's PREVIOUS days only (shift(1))."""
    return df.groupby("merchant_id")[col].transform(
        lambda s: getattr(s.shift(1).rolling(window, min_periods=min_periods), fn)())


NETWORK_PRIOR_RATE = 0.05
NETWORK_PRIOR_WEIGHT = 200


def past_network_rate(df: pd.DataFrame, num: str, den: str) -> pd.Series:
    """Network-wide rate num/den using ONLY dates strictly before each row's date (no look-ahead),
    blended with a neutral prior so that 1-2 days of history cannot produce a 0% reference.
    """
    by_date = df.groupby("date")[[num, den]].sum().sort_index()
    cum = by_date.cumsum().shift(1).fillna(0)
    rate = (cum[num] + NETWORK_PRIOR_WEIGHT * NETWORK_PRIOR_RATE) / (cum[den] + NETWORK_PRIOR_WEIGHT)
    return df["date"].map(rate)


def weekday_factors(df: pd.DataFrame) -> pd.Series:
    """Network-level weekday seasonality, causal: for each date, mean activity of the
    same weekday over the previous WINDOW days / mean activity over those days.
    """
    net = df.groupby("date")["tx_count"].mean()
    net.index = pd.to_datetime(net.index)
    fac = {}
    for d in net.index:
        past = net[(net.index < d) & (net.index >= d - pd.Timedelta(days=WINDOW))]
        same = past[past.index.dayofweek == d.dayofweek]
        fac[d.strftime("%Y-%m-%d")] = (same.mean() / past.mean()) if len(past) >= 14 and len(same) >= 2 else 1.0
    return pd.Series(fac)


def abnormal_days(df: pd.DataFrame) -> dict[str, pd.Series]:
    """Days clearly abnormal for one kind of reference (1-in-3,000 or rarer), limited to the first MASK_MAX_DAYS
    days of each abnormal run: after that the change is the merchant's new normal. Causal: day t only uses its own
    first-pass evidence, and it only leaves the references of LATER days."""
    def first_days(m: pd.Series) -> pd.Series:
        run = (m != m.groupby(df["merchant_id"]).shift()).cumsum()
        pos = m.astype(int).groupby([df["merchant_id"], run]).cumsum()
        return m & (pos <= MASK_MAX_DAYS)
    zero = df["tx_count"].eq(0) & df["expected_count"].fillna(0).ge(3)
    count = (df["surprise_low_count"] >= MASK_EVIDENCE) | (df["surprise_high_count"] >= MASK_EVIDENCE) | zero
    return {"count": first_days(count.fillna(False)),
            **{n: first_days((df[f"surprise_{n}"] >= MASK_EVIDENCE).fillna(False))
               for n in ["declined", "cancelled", "refunded"]}}


def add_reference(df: pd.DataFrame, masks: dict[str, pd.Series] | None = None) -> pd.DataFrame:
    """masks (clean reference, second pass): days left out of the merchant's normal for counts and each rate."""
    df = df.sort_values(["merchant_id", "date"]).reset_index(drop=True)
    masks = {k: v.reindex(df.index).fillna(False).astype(bool) for k, v in (masks or {}).items()}
    df["dow_factor"] = df["date"].map(weekday_factors(df))
    active = df.groupby("merchant_id")["tx_count"].transform(lambda s: s.cumsum() > 0)
    df["history_days"] = active.astype(int).groupby(df["merchant_id"]).transform(
        lambda s: s.shift(1, fill_value=0).cumsum())

    df["_adj"] = (df["tx_count"] / df["dow_factor"]).where(active)
    if "count" in masks:
        df["_adj"] = df["_adj"].where(~masks["count"])
    own_level = past_rolling(df, "_adj", "median")
    peer_ok = df.assign(_lvl=own_level).loc[lambda x: x["history_days"] >= MIN_OWN_HISTORY]
    peer = peer_ok.groupby(["merchant_category", "date"])["_lvl"].median()
    net_peer = peer_ok.groupby("date")["_lvl"].median()
    peer_level = pd.Series([peer.get((c, d), np.nan) for c, d in zip(df["merchant_category"], df["date"])],
                           index=df.index).fillna(df["date"].map(net_peer))
    w = (df["history_days"] / MIN_OWN_HISTORY).clip(0, 1)
    level = (w * own_level.fillna(peer_level) + (1 - w) * peer_level).fillna(own_level)
    df["expected_count"] = level * df["dow_factor"]
    df["reference_source"] = np.select(
        [df["expected_count"].isna(), w >= 1, w > 0],
        ["no_history", "own_history", "blend_peers"], default="category_peers")

    for name in ["declined", "cancelled", "refunded"]:
        keep = ~masks[name] if name in masks else pd.Series(True, index=df.index)
        num = past_rolling(df.assign(_n=df[f"n_{name}"].where(keep, 0)), "_n", "sum")
        den = past_rolling(df.assign(_d=df["tx_count"].where(keep, 0)), "_d", "sum")
        net_rate = past_network_rate(df, f"n_{name}", "tx_count")
        df[f"ref_{name}_rate"] = (num.fillna(0) + PRIOR_STRENGTH * net_rate) / (den.fillna(0) + PRIOR_STRENGTH)

    df["ref_amount_median"] = past_rolling(df, "amount_median", "median")
    df["ref_max_gap_hours"] = past_rolling(df, "max_gap_hours", "median")
    df["ref_active_hours"] = past_rolling(df, "active_hours", "median")
    df["ref_new_card_share"] = past_rolling(df, "new_card_share", "median")

    tot = past_rolling(df, "tx_count", "sum")
    for c in CHANNELS.values():
        df[f"ref_ch_{c}_share"] = past_rolling(df, f"ch_{c}_n", "sum") / tot
        dn = past_rolling(df, f"ch_{c}_declined", "sum")
        dd = past_rolling(df, f"ch_{c}_n", "sum")
        net_rate = past_network_rate(df, f"ch_{c}_declined", f"ch_{c}_n")
        df[f"ref_ch_{c}_declined_rate"] = (dn.fillna(0) + PRIOR_STRENGTH * net_rate) / (dd.fillna(0) + PRIOR_STRENGTH)
    return df.drop(columns="_adj")


def count_cdf(k, mu, dispersion: float = 1.0):
    """P(X <= k) for a daily count with mean mu. dispersion = variance / mean:
    1 -> Poisson (exactly the original behaviour); > 1 -> negative binomial with that variance.
    """
    if dispersion <= 1.0:
        return stats.poisson.cdf(k, mu)
    mu = np.asarray(mu, dtype=float)
    return stats.nbinom.cdf(k, mu / (dispersion - 1.0), 1.0 / dispersion)


def count_sf_ge(k, mu, dispersion: float = 1.0):
    """P(X >= k), same count model as count_cdf."""
    if dispersion <= 1.0:
        return stats.poisson.sf(k - 1, mu)
    mu = np.asarray(mu, dtype=float)
    return stats.nbinom.sf(np.asarray(k) - 1, mu / (dispersion - 1.0), 1.0 / dispersion)


def surprise(p) -> np.ndarray:
    """-log10(probability): 2 = 1-in-100 event, 3 = 1-in-1000 ..."""
    return -np.log10(np.clip(np.asarray(p, dtype=float), EPS, 1))


def add_deviations(df: pd.DataFrame, dispersion: float = 1.0) -> pd.DataFrame:
    k, mu = df["tx_count"], df["expected_count"].clip(lower=0.5)
    df["count_ratio"] = (k + 1) / (mu + 1)
    df["log_count_ratio"] = np.log(df["count_ratio"])
    df["surprise_low_count"] = surprise(count_cdf(k, mu, dispersion))
    df["surprise_high_count"] = surprise(count_sf_ge(k, mu, dispersion))

    g = df.groupby("merchant_id")
    k3 = g["tx_count"].transform(lambda s: s.rolling(3, min_periods=1).sum())
    mu3 = g["expected_count"].transform(lambda s: s.clip(lower=0.5).rolling(3, min_periods=1).sum())
    df["count_ratio_3d"] = (k3 + 1) / (mu3 + 1)
    df["surprise_low_count_3d"] = np.where(df["surprise_low_count"] >= 1, surprise(count_cdf(k3, mu3, dispersion)), 0.0)
    df["surprise_high_count_3d"] = np.where(df["surprise_high_count"] >= 1, surprise(count_sf_ge(k3, mu3, dispersion)), 0.0)
    df["zero_activity"] = (k == 0).astype(int)
    df["zero_streak"] = g["zero_activity"].transform(
        lambda s: s.groupby((s != s.shift()).cumsum()).cumsum())

    n = df["tx_count"]
    for name in ["declined", "cancelled", "refunded"]:
        rate = df[f"n_{name}"] / n.replace(0, np.nan)
        df[f"{name}_rate"] = rate
        df[f"{name}_rate_excess"] = rate - df[f"ref_{name}_rate"]
        df[f"surprise_{name}"] = np.where(
            n > 0, surprise(stats.binom.sf(df[f"n_{name}"] - 1, n.clip(lower=1), df[f"ref_{name}_rate"])), 0)

    na = df["n_amount_valid"].fillna(0)
    df["share_above_ref_q75"] = df["n_above_ref_q75"] / na.replace(0, np.nan)
    df["surprise_amount_high"] = np.where(
        na > 0, surprise(stats.binom.sf(df["n_above_ref_q75"].fillna(0) - 1, na.clip(lower=1), 0.25)), 0.0)
    df["surprise_amount_low"] = np.where(
        na > 0, surprise(stats.binom.sf(df["n_below_ref_q25"].fillna(0) - 1, na.clip(lower=1), 0.25)), 0.0)
    mag = df["amount_mag_z"].fillna(0) / AMOUNT_Z_SCALE
    df["surprise_amount_mag"] = np.where(na >= 2, surprise(stats.norm.sf(mag)), 0.0)
    df["surprise_amount_mag_low"] = np.where(na >= 2, surprise(stats.norm.cdf(mag)), 0.0)
    df["log_amount_median_ratio"] = np.log(df["amount_median"] / df["ref_amount_median"])

    gap = df["max_gap_hours"].fillna(24).clip(upper=24)
    p_gap = (1 + mu * (24 - gap) / 24) * np.exp(-mu * gap / 24)
    df["surprise_gap"] = surprise(p_gap.clip(upper=1))
    df["amount_accepted_sum_ratio"] = (df["amount_accepted_sum"].fillna(0) + 1) / (
        df["ref_amount_median"] * df["expected_count"] + 1)

    df["gap_excess_hours"] = df["max_gap_hours"].fillna(24) - df["ref_max_gap_hours"]
    df["active_hours_ratio"] = (df["active_hours"].fillna(0) + 1) / (df["ref_active_hours"] + 1)
    df["new_card_share_excess"] = df["new_card_share"] - df["ref_new_card_share"]

    lows, decs = [], []
    for c in MAIN_CHANNELS:
        exp_c = df["expected_count"] * df[f"ref_ch_{c}_share"]
        df[f"ch_{c}_count_ratio"] = (df[f"ch_{c}_n"] + 1) / (exp_c + 1)
        df[f"surprise_ch_{c}_low"] = np.where(exp_c >= 1, surprise(count_cdf(df[f"ch_{c}_n"], exp_c.clip(lower=0.5), dispersion)), 0)
        nc = df[f"ch_{c}_n"]
        df[f"surprise_ch_{c}_declined"] = np.where(
            nc > 0, surprise(stats.binom.sf(df[f"ch_{c}_declined"] - 1, nc.clip(lower=1), df[f"ref_ch_{c}_declined_rate"])), 0)
        lows.append(df[f"surprise_ch_{c}_low"]); decs.append(df[f"surprise_ch_{c}_declined"])
    df["surprise_channel_low_max"] = np.max(lows, axis=0)
    df["surprise_channel_declined_max"] = np.max(decs, axis=0)
    df["worst_channel_low"] = np.array(MAIN_CHANNELS)[np.argmax(lows, axis=0)]
    df["worst_channel_declined"] = np.array(MAIN_CHANNELS)[np.argmax(decs, axis=0)]
    return df


HOUR_COLS = [f"h{h:02d}" for h in range(24)]
OWN_PROFILE_PRIOR = 50.0   # weight (in payments) of the category profile in the merchant's own profile
BLOCKS = [(0, 6), (6, 12), (12, 18), (18, 24)]


def _rolling_past(frame: pd.DataFrame, by: str) -> pd.DataFrame:
    """Hourly counts summed over each group's previous WINDOW days (today excluded)."""
    return frame.groupby(by)[HOUR_COLS].transform(lambda s: s.shift(1).rolling(WINDOW, min_periods=1).sum())


def _mass(profile: np.ndarray, start: np.ndarray, end: np.ndarray) -> np.ndarray:
    """Share of a 24-hour profile (rows sum to 1) falling between start and end (hours, fractional)."""
    cdf = np.concatenate([np.zeros((len(profile), 1)), np.cumsum(profile, axis=1)], axis=1)

    def at(x):
        x = np.clip(x, 0, 24)
        h = np.minimum(np.floor(x).astype(int), 23)
        return cdf[np.arange(len(x)), h] + (x - h) * profile[np.arange(len(x)), h]
    return np.clip(at(end) - at(start), 0, 1)


def add_intraday(df: pd.DataFrame) -> pd.DataFrame:
    """Two intraday layers, both learned from past days only.
    Layer 1 - the shop type: 24 hourly weights (sum 1) learned per category from the previous 28 days.
    Layer 2 - the merchant itself: its own hourly weights over its previous 28 days, pulled towards its category
              when it has few payments (a merchant may keep its own hours, e.g. open late).
    Two tests per layer: (a) the longest silence of the day, weighted by how busy those hours usually are
    (a night silence at a shop that sleeps is normal); (b) whether the day's payments fit the usual shape
    (4 blocks of 6 hours, chi-square). A day is unusual only if BOTH layers find it unusual: the evidence kept
    is the smaller of the two.
    """
    df = df.copy()  # one block in memory (avoids slow, fragmented frames)
    cat = df.groupby(["merchant_category", "date"])[HOUR_COLS].sum().reset_index().sort_values("date")
    cat_past = _rolling_past(cat, "merchant_category")
    cat_prof = (cat_past.to_numpy() + 1) / (cat_past.sum(axis=1).to_numpy()[:, None] + 24)
    key = cat["merchant_category"] + "|" + cat["date"]
    idx = pd.Series(np.arange(len(cat)), index=key.to_numpy())
    rows = idx.reindex((df["merchant_category"] + "|" + df["date"]).to_numpy()).to_numpy()
    p_cat = np.where(np.isnan(rows)[:, None], 1 / 24, cat_prof[np.nan_to_num(rows).astype(int)])
    own = _rolling_past(df, "merchant_id").to_numpy()
    p_own = (own + OWN_PROFILE_PRIOR * p_cat) / (own.sum(axis=1)[:, None] + OWN_PROFILE_PRIOR)
    df[[f"wcat_{h:02d}" for h in range(24)]] = np.round(p_cat, 4)

    mu = df["expected_count"].clip(lower=0.5).to_numpy()
    start = df["gap_start_h"].fillna(0).to_numpy()
    end = df["gap_end_h"].fillna(24).to_numpy()
    obs = df[HOUR_COLS].to_numpy()
    n = obs.sum(axis=1)
    out = {}
    for name, p in [("cat", p_cat), ("own", p_own)]:
        m = _mass(p, start, end)
        out[f"gap_mass_{name}"] = m
        p_gap = np.clip((1 + mu * (1 - m)) * np.exp(-mu * m), EPS, 1)
        out[f"surprise_gap_{name}"] = surprise(p_gap)
        ob = np.stack([obs[:, a:b].sum(axis=1) for a, b in BLOCKS], axis=1)
        ex = np.stack([p[:, a:b].sum(axis=1) for a, b in BLOCKS], axis=1) * n[:, None]
        chi = ((ob - ex) ** 2 / np.maximum(ex, 1e-9)).sum(axis=1)
        out[f"surprise_shape_{name}"] = np.where(n >= 8, surprise(stats.chi2.sf(chi, len(BLOCKS) - 1)), 0.0)
    for k, v in out.items():
        df[k] = v
    df["surprise_gap_profile"] = np.minimum(out["surprise_gap_cat"], out["surprise_gap_own"])
    df["surprise_hours"] = np.minimum(out["surprise_shape_cat"], out["surprise_shape_own"])
    df["hour_profile_peak"] = np.argmax(p_cat, axis=1)
    return df


def add_day_factors(df: pd.DataFrame) -> pd.DataFrame:
    """How busy the network and each category are today vs their expected level (same-day, no look-ahead).
    cat_day_factor leaves the merchant itself out and is pulled towards the network factor for small
    categories, so one merchant's own incident cannot excuse itself. A day when the whole network is much
    quieter on every channel without more declines is treated like a holiday even if it is not in the calendar
    (lunar holidays can move by a day; a nationwide event can close shops).
    """
    df = df.copy()
    ok = df["reference_source"].ne("no_history") & df["expected_count"].notna()
    tx = df["tx_count"].where(ok, 0.0)
    ex = df["expected_count"].where(ok, 0.0)
    day = df["date"]
    net = (tx.groupby(day).transform("sum") + 1) / (ex.groupby(day).transform("sum") + 1)
    df["net_day_factor"] = net
    keys = [day, df["merchant_category"]]
    s_tx = tx.groupby(keys).transform("sum") - tx
    s_ex = ex.groupby(keys).transform("sum") - ex
    df["cat_day_factor"] = (s_tx + CATEGORY_SHRINK * net) / (s_ex + CATEGORY_SHRINK)
    ch_f = []
    for c in MAIN_CHANNELS:
        exp_c = (df["expected_count"] * df[f"ref_ch_{c}_share"]).where(ok, 0.0).fillna(0.0)
        obs_c = df[f"ch_{c}_n"].where(ok, 0.0)
        ch_f.append((obs_c.groupby(day).transform("sum") + 1) / (exp_c.groupby(day).transform("sum") + 1))
    n_tx = tx.groupby(day).transform("sum").clip(lower=1)
    dec_today = df["n_declined"].where(ok, 0.0).groupby(day).transform("sum") / n_tx
    dec_usual = (df["ref_declined_rate"].fillna(0) * tx).groupby(day).transform("sum") / n_tx
    quiet = (net < QUIET_NETWORK_FACTOR) & (np.max(ch_f, axis=0) < QUIET_CHANNEL_FACTOR) & (dec_today < 2 * dec_usual + 0.01)
    df["is_quiet_day"] = quiet.astype(int)
    unlisted = quiet & df["is_holiday"].eq(0)
    df.loc[unlisted, "is_holiday"] = 1
    df.loc[unlisted, "holiday_name"] = "an unlisted network-wide quiet day"
    return df


def add_network_context(df: pd.DataFrame) -> pd.DataFrame:
    df = add_day_factors(df).copy()
    by = df.groupby("date")
    df["net_share_merchants_low"] = by["surprise_low_count"].transform(lambda s: (s > 2).mean())
    df["net_share_merchants_declined"] = by["surprise_declined"].transform(lambda s: (s > 2).mean())
    df["net_log_count_ratio"] = np.log(by["tx_count"].transform("sum") / by["expected_count"].transform("sum"))
    cat = df.groupby(["date", "merchant_category"])
    df["cat_log_count_ratio"] = np.log((cat["tx_count"].transform("sum") + 1) / (cat["expected_count"].transform("sum") + 1))
    for c in MAIN_CHANNELS:
        df[f"net_ch_{c}_share_declined"] = by[f"surprise_ch_{c}_declined"].transform(lambda s: (s > 2).mean())
        df[f"net_ch_{c}_share_low"] = by[f"surprise_ch_{c}_low"].transform(lambda s: (s > 2).mean())
    df["net_channel_incident_max"] = df[[f"net_ch_{c}_share_declined" for c in MAIN_CHANNELS] +
                                        [f"net_ch_{c}_share_low" for c in MAIN_CHANNELS]].max(axis=1)
    return df


def add_model_features(df: pd.DataFrame) -> pd.DataFrame:
    """Extra inputs for the learned layer (causal: today and the past only).
    prev_surprise_max  - how unusual yesterday was (helps continuing problems and soft second days)
    count_ratio_7d     - payments over the last 7 days vs expected (mild drops that last)
    cards_ratio        - distinct customers today vs the merchant's usual
    dq_share           - share of today's records merged or incomplete
    """
    df = df.sort_values(["merchant_id", "date"]).reset_index(drop=True)
    g = df.groupby("merchant_id")
    daily_max = df[["surprise_low_count", "surprise_high_count", "surprise_declined", "surprise_amount_mag"]].max(axis=1)
    df["prev_surprise_max"] = daily_max.groupby(df["merchant_id"]).shift(1).fillna(0)
    k7 = g["tx_count"].transform(lambda s: s.rolling(7, min_periods=1).sum())
    e7 = g["expected_count"].transform(lambda s: s.clip(lower=0.5).rolling(7, min_periods=1).sum())
    df["count_ratio_7d"] = (k7 + 1) / (e7 + 1)
    ref_cards = past_rolling(df, "n_cards", "median")
    df["cards_ratio"] = (df["n_cards"].fillna(0) + 1) / (ref_cards.fillna(df["n_cards"].fillna(0)) + 1)
    df["dq_share"] = (df["n_double"] + df["n_amount_missing"] + df["n_channel_missing"]) / (df["tx_count"] + 1)
    return df


def add_calendar(df: pd.DataFrame) -> pd.DataFrame:
    d = pd.to_datetime(df["date"])
    df["day_of_week"] = d.dt.dayofweek
    df["is_weekend"] = df["day_of_week"].isin([4, 5]).astype(int)
    df["holiday_name"] = df["date"].map(DZ_HOLIDAYS_2026).fillna(df["date"].str[5:].map(DZ_FIXED_HOLIDAYS)).fillna("")
    df["is_holiday"] = (df["holiday_name"] != "").astype(int)
    return df


def build_features(tx: pd.DataFrame, grid_file: str | None, dispersion: float = 1.0) -> pd.DataFrame:
    act = daily_activity(tx).merge(amount_shift(tx), on=["merchant_id", "date"], how="left")
    df = build_grid(grid_file, act, tx)
    count_cols = ["tx_count", "n_accepted", "n_declined", "n_cancelled", "n_refunded", "n_double", "n_retry",
                  "n_amount_missing", "n_channel_missing"] + [c for c in df.columns if c.startswith("ch_")] + HOUR_COLS
    df[count_cols] = df[count_cols].fillna(0)
    cat = tx.groupby("merchant_id")["merchant_category"].agg(lambda s: s.mode().iloc[0])
    df["merchant_category"] = df["merchant_id"].map(cat).fillna("Unknown")
    df = add_calendar(df)
    df = add_reference(df)
    df = add_deviations(df, dispersion)
    if CLEAN_REFERENCE:
        df = add_deviations(add_reference(df, abnormal_days(df)), dispersion)
    df = add_intraday(df)
    df = add_network_context(df)
    df = add_model_features(df)
    none = df["reference_source"].eq("no_history")
    s_cols = [c for c in df.columns if c.startswith("surprise_")]
    df.loc[none, s_cols] = 0.0
    df[s_cols] = df[s_cols].fillna(0.0)
    return df


TREND_FEATURE = "trend_z_7v28"


def add_trend(df: pd.DataFrame) -> pd.DataFrame:
    """Slow-decline signal, added as a column: transactions over the last 7 days (today included)
    vs 7x the daily mean of the 28 days before them (days 8-35 ago), as a Poisson z-score.
    Causal (past and today only); 0 when there is not enough history.
    """
    d = df.sort_values(["merchant_id", "date"])
    g = d.groupby("merchant_id")["tx_count"]
    s7 = g.transform(lambda s: s.rolling(7, min_periods=7).sum())
    base = g.transform(lambda s: s.shift(7).rolling(28, min_periods=14).mean())
    e = 7 * base
    out = df.copy()
    out[TREND_FEATURE] = ((s7 - e) / np.sqrt(e + 1)).reindex(df.index).fillna(0)
    return out


def build_daily(tx: pd.DataFrame, grid_file: str | None = None, labels: pd.DataFrame | None = None,
                dispersion: float = 1.0) -> pd.DataFrame:
    """Clean transactions -> one row per merchant-day with every feature (incl. the trend),
    optionally with the labels attached (is_anomaly, anomaly_type, is_synthetic, episode_id).
    dispersion: variance / mean of daily counts used by the count tests (1 = Poisson).
    """
    df = add_trend(build_features(tx, grid_file, dispersion))
    if labels is not None:
        keep = [c for c in ["merchant_id", "date", "is_anomaly", "anomaly_type", "is_synthetic", "episode_id"] if c in labels]
        df = df.merge(labels[keep], on=["merchant_id", "date"], how="left")
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tx", nargs="+", required=True, help="clean transaction file(s): history first")
    ap.add_argument("--grid", help="labels or template file: merchant-days that must be present")
    ap.add_argument("--labels", help="optional labels to attach (is_anomaly, anomaly_type)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only-grid", action="store_true",
                    help="keep only the rows listed in --grid (inspection only: the detector needs history rows)")
    a = ap.parse_args()

    tx = pd.concat([pd.read_csv(f) for f in a.tx], ignore_index=True)
    df = add_trend(build_features(tx, a.grid))
    if a.grid and a.only_grid:
        df = pd.read_csv(a.grid)[["merchant_id", "date"]].merge(df, on=["merchant_id", "date"], how="left")
    if a.labels:
        lab = pd.read_csv(a.labels)
        keep = [c for c in ["merchant_id", "date", "is_anomaly", "anomaly_type", "is_synthetic", "episode_id"] if c in lab]
        df = df.merge(lab[keep], on=["merchant_id", "date"], how="left")
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"{len(df):,} merchant-days x {df.shape[1]} columns -> {out}")


if __name__ == "__main__":
    main()
