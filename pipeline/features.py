"""
SATIM merchant-day feature table.

One row per (merchant_id, date). Every "normal reference" is CAUSAL: it only uses
days strictly BEFORE the current day, exactly like a live monitoring system, so
the same code runs on train and on test (with train as history) without leakage.

    python pipeline/features.py --tx artifacts/X_train_clean.csv \
        --grid Data/y_train_labels.csv --out artifacts/features_train.csv

    # test: give train + test transactions so test days have history
    python pipeline/features.py --tx artifacts/X_train_clean.csv artifacts/X_test_clean.csv \
        --grid Data/y_pred_template.csv --out artifacts/features_test.csv

Feature families
  A. raw daily activity      counts, status rates, amounts, hours, cards, channels
  B. normal reference        weekday-adjusted rolling median of the merchant's past
                             (category peers for new merchants)
  C. deviation / surprise    ratios + exact Poisson / binomial tail probabilities
                             (daily counts are Poisson: var/mean = 1.02 on normal days)
  D. multi-day windows       3-day sums -> catches low-volume drops that one day hides
  E. channel health          per-channel volume and declines vs the merchant's own mix
  F. network context         how many merchants / which channel deviate the same day
  G. calendar                weekday, weekend (Fri/Sat), Algerian public holidays
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

WINDOW = 28          # days of history used for the normal reference
MIN_OWN_HISTORY = 14  # below this, blend with category peers (cold start)
PRIOR_STRENGTH = 30   # pseudo-transactions pulling rare-event rates toward the network rate
EPS = 1e-12

CHANNELS = {
    "E-commerce (CIB / Edahabia)": "ecom",
    "TPE / POS Terminal": "pos",
    "Mobile App": "app",
    "Contactless / NFC": "nfc",
    "Bank Transfer / Virement": "transfer",
    "Unknown": "unknown",
}
MAIN_CHANNELS = ["ecom", "pos", "app", "nfc"]

# Algerian public holidays (fixed national holidays, Law 63-278 as amended;
# Islamic holidays follow the lunar calendar - dates are official estimates and
# should be confirmed against the announcement of the Ministry of Religious Affairs).
DZ_HOLIDAYS_2026 = {
    "2026-01-01": "New Year", "2026-01-12": "Yennayer", "2026-03-20": "Eid al-Fitr",
    "2026-03-21": "Eid al-Fitr (2)", "2026-05-01": "Labour Day", "2026-05-27": "Eid al-Adha",
    "2026-05-28": "Eid al-Adha (2)", "2026-06-16": "Awal Muharram", "2026-06-25": "Ashura",
    "2026-07-05": "Independence Day", "2026-08-25": "Mawlid", "2026-11-01": "Revolution Day",
}


# --------------------------------------------------------------------------- #
# A. raw daily activity
# --------------------------------------------------------------------------- #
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

    # time profile: active hours, first/last activity, longest silence (incl. day borders)
    secs = tx["ts"].dt.hour * 3600 + tx["ts"].dt.minute * 60 + tx["ts"].dt.second
    tx["sec"] = secs

    def longest_gap(s: pd.Series) -> float:
        v = np.sort(s.to_numpy())
        edges = np.concatenate([[0], v, [86400]])
        return float(np.diff(edges).max()) / 3600

    out["active_hours"] = g["hour"].nunique()
    out["first_hour"] = g["hour"].min()
    out["last_hour"] = g["hour"].max()
    out["max_gap_hours"] = tx.groupby(key)["sec"].apply(longest_gap)

    # customers: distinct cards and share of cards never seen before at this merchant
    out["n_cards"] = g["card_token"].nunique()
    first_seen = tx.groupby(["merchant_id", "card_token"])["date"].transform("min")
    tx["new_card"] = first_seen.eq(tx["date"])
    out["new_card_share"] = tx.groupby(key)["new_card"].mean()

    # channels: volume and declines per channel
    chc = pd.crosstab([tx["merchant_id"], tx["date"]], tx["ch"])
    chd = pd.crosstab([tx["merchant_id"], tx["date"]],
                      tx["ch"].where(tx["transaction_status"] == "Declined"))
    for c in CHANNELS.values():
        out[f"ch_{c}_n"] = chc[c] if c in chc else 0
        out[f"ch_{c}_declined"] = chd[c] if c in chd else 0
    return out.reset_index()


def amount_shift(tx: pd.DataFrame, min_history_tx: int = 30) -> pd.DataFrame:
    """Amount test with a real probability: in the merchant's previous WINDOW days,
    25% of payments are above its 75th percentile (q75). If today far more than 25% of
    payments are above that old q75, amounts have shifted up (binomial test).
    Same for the 25th percentile (amounts shifted down). Causal: history only."""
    v = tx[tx["amount_valid"]].copy()
    v["d"] = pd.to_datetime(v["date"])
    rows = []
    for m, g in v.groupby("merchant_id"):
        g = g.sort_values("d")
        for d, today in g.groupby("d"):
            past = g[(g["d"] < d) & (g["d"] >= d - pd.Timedelta(days=WINDOW))]["amount"]
            if len(past) < min_history_tx:
                continue
            q25, q50, q75 = past.quantile([0.25, 0.5, 0.75])
            a = today["amount"]
            rows.append((m, d.strftime("%Y-%m-%d"), len(a), int((a > q75).sum()), int((a < q25).sum()), q50, q75))
    return pd.DataFrame(rows, columns=["merchant_id", "date", "n_amount_valid", "n_above_ref_q75",
                                       "n_below_ref_q25", "ref_amount_q50_tx", "ref_amount_q75_tx"])


def build_grid(grid_file: str | None, act: pd.DataFrame, tx: pd.DataFrame) -> pd.DataFrame:
    """Every merchant-day that must exist, INCLUDING days with zero transactions
    (those are the interruption signal). History days before the grid are added too
    so test days get a normal reference from train."""
    dates = pd.date_range(tx["date"].min(), tx["date"].max()).strftime("%Y-%m-%d")
    first = tx.groupby("merchant_id")["date"].min()
    rows = [(m, d) for m, f in first.items() for d in dates if d >= f]
    grid = pd.DataFrame(rows, columns=["merchant_id", "date"])
    if grid_file:
        req = pd.read_csv(grid_file)[["merchant_id", "date"]]
        grid = pd.concat([grid, req]).drop_duplicates()
    return grid.merge(act, on=["merchant_id", "date"], how="left")


# --------------------------------------------------------------------------- #
# B. normal reference (causal)
# --------------------------------------------------------------------------- #
def past_rolling(df: pd.DataFrame, col: str, fn: str, window: int = WINDOW, min_periods: int = 1):
    """Rolling statistic over the merchant's PREVIOUS days only (shift(1))."""
    return df.groupby("merchant_id")[col].transform(
        lambda s: getattr(s.shift(1).rolling(window, min_periods=min_periods), fn)())


NETWORK_PRIOR_RATE = 0.05   # neutral starting assumption (generic, not estimated from this data)
NETWORK_PRIOR_WEIGHT = 200  # worth 200 transactions: fades out after a few days of history


def past_network_rate(df: pd.DataFrame, num: str, den: str) -> pd.Series:
    """Network-wide rate num/den using ONLY dates strictly before each row's date (no look-ahead),
    blended with a neutral prior so that 1-2 days of history cannot produce a 0% reference."""
    by_date = df.groupby("date")[[num, den]].sum().sort_index()
    cum = by_date.cumsum().shift(1).fillna(0)
    rate = (cum[num] + NETWORK_PRIOR_WEIGHT * NETWORK_PRIOR_RATE) / (cum[den] + NETWORK_PRIOR_WEIGHT)
    return df["date"].map(rate)


def weekday_factors(df: pd.DataFrame) -> pd.Series:
    """Network-level weekday seasonality, causal: for each date, mean activity of the
    same weekday over the previous WINDOW days / mean activity over those days."""
    net = df.groupby("date")["tx_count"].mean()
    net.index = pd.to_datetime(net.index)
    fac = {}
    for d in net.index:
        past = net[(net.index < d) & (net.index >= d - pd.Timedelta(days=WINDOW))]
        same = past[past.index.dayofweek == d.dayofweek]
        fac[d.strftime("%Y-%m-%d")] = (same.mean() / past.mean()) if len(past) >= 14 and len(same) >= 2 else 1.0
    return pd.Series(fac)


def add_reference(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["merchant_id", "date"]).reset_index(drop=True)
    df["dow_factor"] = df["date"].map(weekday_factors(df))
    # a merchant's history starts at its FIRST transaction: days before onboarding are not
    # "quiet days" (they would drag its normal level down and fake a surge later)
    active = df.groupby("merchant_id")["tx_count"].transform(lambda s: s.cumsum() > 0)
    df["history_days"] = active.astype(int).groupby(df["merchant_id"]).transform(
        lambda s: s.shift(1, fill_value=0).cumsum())

    # expected count = merchant level (weekday-adjusted median of past days) x today's weekday factor
    df["_adj"] = (df["tx_count"] / df["dow_factor"]).where(active)
    own_level = past_rolling(df, "_adj", "median")
    # cold start: category peers' level on the same date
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

    # pooled past rates, shrunk toward the network rate (stable with ~13 tx/day).
    # The network rate itself is causal: only days BEFORE the current date.
    for name in ["declined", "cancelled", "refunded"]:
        num = past_rolling(df, f"n_{name}", "sum")
        den = past_rolling(df, "tx_count", "sum")
        net_rate = past_network_rate(df, f"n_{name}", "tx_count")
        df[f"ref_{name}_rate"] = (num.fillna(0) + PRIOR_STRENGTH * net_rate) / (den.fillna(0) + PRIOR_STRENGTH)

    df["ref_amount_median"] = past_rolling(df, "amount_median", "median")
    df["ref_max_gap_hours"] = past_rolling(df, "max_gap_hours", "median")
    df["ref_active_hours"] = past_rolling(df, "active_hours", "median")
    df["ref_new_card_share"] = past_rolling(df, "new_card_share", "median")

    # each channel's usual share of this merchant's activity
    tot = past_rolling(df, "tx_count", "sum")
    for c in CHANNELS.values():
        df[f"ref_ch_{c}_share"] = past_rolling(df, f"ch_{c}_n", "sum") / tot
        dn = past_rolling(df, f"ch_{c}_declined", "sum")
        dd = past_rolling(df, f"ch_{c}_n", "sum")
        net_rate = past_network_rate(df, f"ch_{c}_declined", f"ch_{c}_n")
        df[f"ref_ch_{c}_declined_rate"] = (dn.fillna(0) + PRIOR_STRENGTH * net_rate) / (dd.fillna(0) + PRIOR_STRENGTH)
    return df.drop(columns="_adj")


# --------------------------------------------------------------------------- #
# C/D. deviation and surprise
# --------------------------------------------------------------------------- #
def surprise(p) -> np.ndarray:
    """-log10(probability): 2 = 1-in-100 event, 3 = 1-in-1000 ..."""
    return -np.log10(np.clip(np.asarray(p, dtype=float), EPS, 1))


def add_deviations(df: pd.DataFrame) -> pd.DataFrame:
    k, mu = df["tx_count"], df["expected_count"].clip(lower=0.5)
    df["count_ratio"] = (k + 1) / (mu + 1)
    df["log_count_ratio"] = np.log(df["count_ratio"])
    df["surprise_low_count"] = surprise(stats.poisson.cdf(k, mu))       # P(X <= k)
    df["surprise_high_count"] = surprise(stats.poisson.sf(k - 1, mu))   # P(X >= k)

    # 3-day window: three quiet days in a row is far less likely than one
    g = df.groupby("merchant_id")
    k3 = g["tx_count"].transform(lambda s: s.rolling(3, min_periods=1).sum())
    mu3 = g["expected_count"].transform(lambda s: s.clip(lower=0.5).rolling(3, min_periods=1).sum())
    df["count_ratio_3d"] = (k3 + 1) / (mu3 + 1)
    # a multi-day score only counts while TODAY still deviates in the same direction,
    # otherwise the alarm would linger for 2 days after the merchant has recovered
    # (today must itself be at least a 1-in-10 event in that direction)
    df["surprise_low_count_3d"] = np.where(df["surprise_low_count"] >= 1, surprise(stats.poisson.cdf(k3, mu3)), 0.0)
    df["surprise_high_count_3d"] = np.where(df["surprise_high_count"] >= 1, surprise(stats.poisson.sf(k3 - 1, mu3)), 0.0)
    df["zero_activity"] = (k == 0).astype(int)
    df["zero_streak"] = g["zero_activity"].transform(
        lambda s: s.groupby((s != s.shift()).cumsum()).cumsum())

    # status rates vs the merchant's own past (binomial tail: n tx, p = reference rate)
    n = df["tx_count"]
    for name in ["declined", "cancelled", "refunded"]:
        rate = df[f"n_{name}"] / n.replace(0, np.nan)
        df[f"{name}_rate"] = rate
        df[f"{name}_rate_excess"] = rate - df[f"ref_{name}_rate"]
        df[f"surprise_{name}"] = np.where(
            n > 0, surprise(stats.binom.sf(df[f"n_{name}"] - 1, n.clip(lower=1), df[f"ref_{name}_rate"])), 0)

    # amounts: binomial test on the share of payments above the merchant's past q75 / below q25
    na = df["n_amount_valid"].fillna(0)
    df["share_above_ref_q75"] = df["n_above_ref_q75"] / na.replace(0, np.nan)
    df["surprise_amount_high"] = np.where(
        na > 0, surprise(stats.binom.sf(df["n_above_ref_q75"].fillna(0) - 1, na.clip(lower=1), 0.25)), 0.0)
    df["surprise_amount_low"] = np.where(
        na > 0, surprise(stats.binom.sf(df["n_below_ref_q25"].fillna(0) - 1, na.clip(lower=1), 0.25)), 0.0)
    df["log_amount_median_ratio"] = np.log(df["amount_median"] / df["ref_amount_median"])

    # silence: probability that a pause at least this long happens by chance when
    # ~mu transactions arrive at random over 24h (scan approximation; exact for a full-day gap)
    gap = df["max_gap_hours"].fillna(24).clip(upper=24)
    p_gap = (1 + mu * (24 - gap) / 24) * np.exp(-mu * gap / 24)
    df["surprise_gap"] = surprise(p_gap.clip(upper=1))
    df["amount_accepted_sum_ratio"] = (df["amount_accepted_sum"].fillna(0) + 1) / (
        df["ref_amount_median"] * df["expected_count"] + 1)

    # time profile & customers
    df["gap_excess_hours"] = df["max_gap_hours"].fillna(24) - df["ref_max_gap_hours"]
    df["active_hours_ratio"] = (df["active_hours"].fillna(0) + 1) / (df["ref_active_hours"] + 1)
    df["new_card_share_excess"] = df["new_card_share"] - df["ref_new_card_share"]

    # E. channel health: worst channel volume drop, worst channel decline spike
    lows, decs = [], []
    for c in MAIN_CHANNELS:
        exp_c = df["expected_count"] * df[f"ref_ch_{c}_share"]
        df[f"ch_{c}_count_ratio"] = (df[f"ch_{c}_n"] + 1) / (exp_c + 1)
        df[f"surprise_ch_{c}_low"] = np.where(exp_c >= 1, surprise(stats.poisson.cdf(df[f"ch_{c}_n"], exp_c.clip(lower=0.5))), 0)
        nc = df[f"ch_{c}_n"]
        df[f"surprise_ch_{c}_declined"] = np.where(
            nc > 0, surprise(stats.binom.sf(df[f"ch_{c}_declined"] - 1, nc.clip(lower=1), df[f"ref_ch_{c}_declined_rate"])), 0)
        lows.append(df[f"surprise_ch_{c}_low"]); decs.append(df[f"surprise_ch_{c}_declined"])
    df["surprise_channel_low_max"] = np.max(lows, axis=0)
    df["surprise_channel_declined_max"] = np.max(decs, axis=0)
    df["worst_channel_low"] = np.array(MAIN_CHANNELS)[np.argmax(lows, axis=0)]
    df["worst_channel_declined"] = np.array(MAIN_CHANNELS)[np.argmax(decs, axis=0)]
    return df


# --------------------------------------------------------------------------- #
# F. network context (same day, all merchants) - multi-merchant incidents
# --------------------------------------------------------------------------- #
def add_network_context(df: pd.DataFrame) -> pd.DataFrame:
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


def add_calendar(df: pd.DataFrame) -> pd.DataFrame:
    d = pd.to_datetime(df["date"])
    df["day_of_week"] = d.dt.dayofweek
    df["is_weekend"] = df["day_of_week"].isin([4, 5]).astype(int)
    df["holiday_name"] = df["date"].map(DZ_HOLIDAYS_2026).fillna("")
    df["is_holiday"] = (df["holiday_name"] != "").astype(int)
    return df


def build_features(tx: pd.DataFrame, grid_file: str | None) -> pd.DataFrame:
    act = daily_activity(tx).merge(amount_shift(tx), on=["merchant_id", "date"], how="left")
    df = build_grid(grid_file, act, tx)
    count_cols = ["tx_count", "n_accepted", "n_declined", "n_cancelled", "n_refunded"] + \
                 [c for c in df.columns if c.startswith("ch_")]
    df[count_cols] = df[count_cols].fillna(0)
    cat = tx.groupby("merchant_id")["merchant_category"].agg(lambda s: s.mode().iloc[0])
    df["merchant_category"] = df["merchant_id"].map(cat).fillna("Unknown")
    df = add_calendar(df)
    df = add_reference(df)
    df = add_deviations(df)
    df = add_network_context(df)
    # no history at all (very first day in the data): nothing to compare with -> no surprise
    none = df["reference_source"].eq("no_history")
    s_cols = [c for c in df.columns if c.startswith("surprise_")]
    df.loc[none, s_cols] = 0.0
    df[s_cols] = df[s_cols].fillna(0.0)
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
    df = build_features(tx, a.grid)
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
