"""Layer 1a - statistical engine: probability signals, episodes, criticality, explanations."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from data.daily_features import count_cdf, count_sf_ge

T_HIGH = 4.0
T_LOW = 2.0
SCORE_SCALE = 1.5
BURN_IN_DAYS = 7
WARMUP_DAYS = 7
WARMUP_EXTRA = 1.5
NETWORK_MIN_MERCHANTS = 3
CHANNEL_HIT = 2.0
NETWORK_CONFIRM = 4.0
NETWORK_RESIDUAL = 3.0
SCAN_WINDOWS = (4, 5, 6, 7)
EPS = 1e-12

# Switches for the improvements of 27 Nov (each one measured on its own in audit/round3; see DECISION_LOG D-26+)
OPTIONS = {
    "category_holiday": True,    # holidays judged against the merchant's own category that day (not the network)
    "amount_magnitude": True,    # amount spikes also tested on the size of the shift (log amounts), not only its share
    "network_extension": True,   # a network-wide incident includes every merchant it visibly reached
    "scan_drop": False,          # slow drops: 4-7 day windows of active days (multiple-testing corrected)
    "hour_profiles": True,       # two intraday layers: learned 24-hour profile of the shop type, then the merchant's own
    "drop_continuation": False,  # tested and rejected (round 3d, A): +3 false days on CV, nothing more caught
    "network_pooled": True,      # N6: a channel failing at a few merchants at once, each too weak alone (round 3f)
}
POOL_K = range(3, 9)             # combine the k most affected merchants of the channel, k = 3..8
POOL_MEMBER_Z = 1.0              # a merchant joins the incident if its own channel evidence is at least this (z)
# pooled statistic above which the channel is failing: highest value of any channel on the normal days of the TRAIN
# window (5.54, audit/pooled_network_calibration.py) + a 0.5 margin
POOL_THRESHOLD = 6.0
CONTINUATION_MAX_RATIO = 0.8     # ... and today is at most 80% of its expected level

BASE_SEVERITY = {
    "CHANNEL_OUTAGE": "HIGH",
    "INTERRUPTION": "HIGH",
    "SPIKE_DECLINED": "HIGH",
    "DROP_VOLUME": "MEDIUM",
    "PARTIAL_OUTAGE": "MEDIUM",
    "CHANNEL_DECLINED": "MEDIUM",
    "ATYPICAL_SURGE": "MEDIUM",
    "SPIKE_AMOUNT": "MEDIUM",
    "CHANNEL_DROP": "LOW",
    "CANCELLATION_SPIKE": "LOW",
    "REFUND_SPIKE": "LOW",
    "UNUSUAL_HOURS": "LOW",
    "AMOUNT_DROP": "LOW",
}
LOSS_TYPES = {"INTERRUPTION", "DROP_VOLUME", "PARTIAL_OUTAGE", "CHANNEL_DROP",
              "SPIKE_DECLINED", "CHANNEL_DECLINED", "CHANNEL_OUTAGE"}
LOSS_ESCALATION = 100_000

# Severity 0-100 = how far past the alert threshold (intensity) + how many consecutive days (duration) + how often
# it came back within 7 days (recurrence) + money at stake (impact). Cut-offs per type: payment-loss types
# escalate sooner (B1 impact matrix). Alerts raised by the learned layers alone are capped at MEDIUM.
# Severity = confidence x soft-OR of what is at stake and how long / urgent it is:
#   100 x confidence x (1 - product over reasons of (1 - ceiling x part)), each part in [0, 1].
# One strong reason alone reaches its ceiling, more reasons add less and less, the score never sticks at 100.
# Confidence multiplies (a doubtful alert cannot become CRITICAL through money alone).
SEVERITY_WEIGHTS = {"size": 0.70, "duration": 0.50, "breadth": 0.50, "money": 0.35, "importance": 0.25,
                    "recurrence": 0.25, "ongoing": 0.20}
TYPE_IMPORTANCE = {  # B1: how bad the type is for SATIM (payments lost first)
    "INTERRUPTION": 1.0, "CHANNEL_OUTAGE": 0.9, "SPIKE_DECLINED": 0.9, "DROP_VOLUME": 0.8, "PARTIAL_OUTAGE": 0.8,
    "CHANNEL_DECLINED": 0.7, "SPIKE_AMOUNT": 0.6, "ATYPICAL_SURGE": 0.5, "CHANNEL_DROP": 0.5,
    "CANCELLATION_SPIKE": 0.4, "REFUND_SPIKE": 0.4, "UNUSUAL_HOURS": 0.3}
EVIDENCE_SCALE = 4.0
CONTEXT_DISCOUNT = 0.85   # holiday or new merchant: the reference itself is less certain
ML_ONLY_DISCOUNT = 0.80
EVIDENCE_FULL = 12.0
IMPACT_FLOOR_DZD, IMPACT_FULL_DZD = 10_000, 10_000_000
RECURRENCE_WINDOW_DAYS = 7
SEVERITY_CUTS = {  # (MEDIUM from, HIGH from, CRITICAL from) on the 0-100 soft-capped score
    "INTERRUPTION": (30, 55, 80), "CHANNEL_OUTAGE": (30, 55, 80), "SPIKE_DECLINED": (35, 60, 85),
    "DROP_VOLUME": (40, 65, 88), "PARTIAL_OUTAGE": (40, 65, 88), "CHANNEL_DECLINED": (40, 65, 88),
    "ATYPICAL_SURGE": (50, 75, 92), "SPIKE_AMOUNT": (50, 75, 92),
    "CHANNEL_DROP": (50, 75, 92), "CANCELLATION_SPIKE": (50, 75, 92), "REFUND_SPIKE": (50, 75, 92),
    "UNUSUAL_HOURS": (50, 75, 92),
}
NETWORK_HIGH_MERCHANTS = 5
NETWORK_CRITICAL_MERCHANTS = 10

CHANNEL_NAMES = {"ecom": "E-commerce (CIB / Edahabia)", "pos": "TPE / POS terminal",
                 "app": "Mobile App", "nfc": "Contactless / NFC"}
CHANNELS = list(CHANNEL_NAMES)

SIGNALS = {
    "sig_interruption": "INTERRUPTION",
    "sig_network": "CHANNEL_OUTAGE",
    "sig_declined": "SPIKE_DECLINED",
    "sig_drop": "DROP_VOLUME",
    "sig_surge": "ATYPICAL_SURGE",
    "sig_amount_high": "SPIKE_AMOUNT",
    "sig_partial": "PARTIAL_OUTAGE",
    "sig_channel_declined": "CHANNEL_DECLINED",
    "sig_channel_drop": "CHANNEL_DROP",
    "sig_cancelled": "CANCELLATION_SPIKE",
    "sig_refunded": "REFUND_SPIKE",
    "sig_hours": "UNUSUAL_HOURS",
}
VOLUME_SIGNALS = ["sig_interruption", "sig_drop", "sig_surge", "sig_partial", "sig_channel_drop"]

FORBIDDEN_TERMS = ["fraud", "fraude", "suspicious", "suspect", "criminal", "launder",
                   "poisson", "z-score", "surprise", "log10", "p-value"]

TYPE_LABEL = {
    "INTERRUPTION": "Activity interruption", "CHANNEL_OUTAGE": "Channel outage (several merchants)",
    "SPIKE_DECLINED": "Rise in declined payments", "DROP_VOLUME": "Drop in activity",
    "ATYPICAL_SURGE": "Unusual surge in activity", "SPIKE_AMOUNT": "Unusually high payment amounts",
    "PARTIAL_OUTAGE": "Activity stopped during the day", "CHANNEL_DECLINED": "Declines on one channel",
    "CHANNEL_DROP": "One channel stopped", "CANCELLATION_SPIKE": "Rise in cancellations",
    "REFUND_SPIKE": "Rise in refunds", "AMOUNT_DROP": "Unusually low payment amounts",
    "UNUSUAL_HOURS": "Payments at unusual hours",
    # rule anomalies (models/rules.py, scored in models/priority.py): shown and ranked, never in the submission
    "CONTACTLESS_OVER_LIMIT": "Contactless payment above 2,500 DZD",
    "FOOD_AMOUNT_OVER_LIMIT": "Food payment above 25,000 DZD",
}


def network_group_for(merchant_ids: pd.Series) -> pd.Series:
    """Virtual merchants copied from one real merchant (SYN-TR-1741-012, SYN-1741-047 ...) are not
    independent: they count as that real merchant in the multi-merchant network check.
    """
    return merchant_ids.str.replace(r"^SYN-(?:[A-Z]{2}-)?(\d+)-\d+$", r"MER-\1", regex=True)


def s_of(p) -> np.ndarray:
    return -np.log10(np.clip(np.asarray(p, dtype=float), EPS, 1))


def _world_counts(df: pd.DataFrame, grp: pd.Series, world: pd.Series, hit: pd.Series, users: pd.Series):
    """Per row: number of independent merchants hit / using the channel that day, counted in the
    row's own network: real rows -> the real network; a virtual row -> the real network with the
    scenario's source merchants replaced by the scenario's virtual merchants.
    """
    real = world.eq("REAL")
    date = df["date"]
    k_real = grp.where(hit & real).groupby(date).transform("nunique")
    n_real = grp.where(users & real).groupby(date).transform("nunique")
    key = date.astype(str) + "|" + grp.astype(str)
    real_hit = dict(zip(key[real], hit[real]))
    real_use = dict(zip(key[real], users[real]))
    src_hit = key.map(real_hit).fillna(False).astype(int).where(~real, 0)
    src_use = key.map(real_use).fillna(False).astype(int).where(~real, 0)
    wk = [date, world]
    k_w = grp.where(hit & ~real).groupby(wk).transform("nunique")
    n_w = grp.where(users & ~real).groupby(wk).transform("nunique")
    k = np.where(real, k_real, k_real - src_hit.groupby(wk).transform("sum") + k_w)
    n = np.where(real, n_real, n_real - src_use.groupby(wk).transform("sum") + n_w)
    return pd.Series(k, index=df.index), pd.Series(n, index=df.index).clip(lower=1)


def channel_z(df: pd.DataFrame, hol: pd.Series, c: str, mode: str) -> pd.Series:
    """Per merchant-day, how unusual the channel is, as a z-score from a mid-p value (works with small counts):
    mode "low" = fewer payments than expected on the channel, "declined" = more declines than usual on it."""
    if mode == "low":
        exp_c = df["expected_count"].clip(lower=0.5) * df[f"ref_ch_{c}_share"].fillna(0)
        exp_c = np.where(hol, exp_c * df.get("day_factor_used", 1.0), exp_c)
        k = df[f"ch_{c}_n"].fillna(0)
        p = stats.poisson.cdf(k, np.clip(exp_c, 1e-6, None)) - 0.5 * stats.poisson.pmf(k, np.clip(exp_c, 1e-6, None))
        p = np.where(hol | (exp_c < 1), 0.5, p)
    else:
        n = df[f"ch_{c}_n"].fillna(0).astype(int)
        k = df[f"ch_{c}_declined"].fillna(0).astype(int)
        r = df[f"ref_ch_{c}_declined_rate"].fillna(0.05).clip(1e-4, 0.99)
        p = stats.binom.sf(k - 1, n.clip(lower=1), r) - 0.5 * stats.binom.pmf(k, n.clip(lower=1), r)
        p = np.where(n == 0, 0.5, p)
    return pd.Series(np.clip(stats.norm.isf(np.clip(p, 1e-12, 1 - 1e-12)), -3, 8), index=df.index)


def _pool_stat(z: np.ndarray) -> tuple[float, int]:
    """Largest (sum of the k largest z) / sqrt(k) over k in POOL_K, and the k that reaches it."""
    zs = np.sort(z)[::-1]
    best, best_k = -np.inf, 0
    for k in POOL_K:
        if len(zs) >= k:
            v = zs[:k].sum() / np.sqrt(k)
            if v > best:
                best, best_k = v, k
    return best, best_k


def pooled_network(df: pd.DataFrame, hol: pd.Series, world: pd.Series | None) -> None:
    """N6: one channel failing at a FEW merchants at once, each too weak to be noticed alone (e.g. e-commerce
    silent at 6 merchants that each usually have 3-4 e-commerce payments). Among the merchants that use the channel,
    the k most affected are combined (k = 3..8); the channel is failing if that pooled statistic passes
    POOL_THRESHOLD, a level that no channel reaches on any normal day of the TRAIN window (calibration in
    audit/pooled_network_calibration.py). Members = merchants with their own z >= POOL_MEMBER_Z.
    Virtual merchants are pooled with the real network of their own scenario (real merchants they replace removed)."""
    real = world.eq("REAL") if world is not None else pd.Series(True, index=df.index)
    grp = (df["network_group"] if "network_group" in df else df["merchant_id"]).astype(str)
    dates = df["date"].astype(str)
    penalty = s_of(stats.norm.sf(POOL_THRESHOLD)) - 3.0   # evidence 3.0 (network level) exactly at the threshold
    for c in CHANNELS:
        users = (df[f"ref_ch_{c}_share"].fillna(0) > 0.05) & df["reference_source"].ne("no_history")
        for mode in ("low", "declined"):
            z = channel_z(df, hol, c, mode)
            pools = []
            for d, idx in df[users & real].groupby(dates).groups.items():
                pools.append((idx, idx))
            if world is not None and (~real).any():
                cand = df.index[users & ~real & (z >= POOL_MEMBER_Z)]
                for (d, w), vidx in df.loc[cand].groupby([dates[cand], world[cand]]).groups.items():
                    vrows = df.index[users & ~real & dates.eq(d) & world.eq(w)]
                    srcs = set(grp[vrows])
                    ridx = df.index[users & real & dates.eq(d) & ~grp.isin(srcs)]
                    pools.append((vrows.append(ridx), vrows))
            for pool, flaggable in pools:
                t, k = _pool_stat(z[pool].to_numpy())
                if t < POOL_THRESHOLD:
                    continue
                members = [i for i in pool if z[i] >= POOL_MEMBER_Z]
                if len(members) < NETWORK_MIN_MERCHANTS:
                    continue
                ev = float(s_of(stats.norm.sf(t))) - penalty
                up = [i for i in members if i in set(flaggable) and df.at[i, "sig_network"] < ev]
                df.loc[up, "sig_network"] = ev
                df.loc[up, "network_channel"] = c
                df.loc[up, "network_merchants"] = np.maximum(df.loc[up, "network_merchants"], len(members))


def extend_network_incidents(df: pd.DataFrame, hol: pd.Series, world: pd.Series | None, dispersion: float) -> None:
    """A confirmed network incident (one channel failing at >= 3 merchants, evidence >= NETWORK_CONFIRM) is
    also tested on the REST of the network that day. If the merchants that were not hit are still far from
    normal on that channel as a group (evidence >= NETWORK_RESIDUAL), the failure is network-wide, and every
    merchant it visibly reached (at least one declined payment on the channel, or the channel almost silent)
    joins the incident. Real merchants only: virtual merchants keep their own simulated network.
    """
    real = world.eq("REAL") if world is not None else pd.Series(True, index=df.index)
    for c in CHANNELS:
        conf = real & df["network_channel"].eq(c) & df["sig_network"].ge(NETWORK_CONFIRM)
        for d in df.loc[conf, "date"].unique():
            day = real & df["date"].eq(d)
            hit = day & df["network_channel"].eq(c) & df["sig_network"].gt(0)
            exp_c = (df["expected_count"].clip(lower=0.5) * df[f"ref_ch_{c}_share"].fillna(0))
            if hol.any():
                exp_c = np.where(hol, exp_c * df["day_factor_used"], exp_c)
            exp_c = pd.Series(exp_c, index=df.index)
            rest = day & ~hit & (df[f"ref_ch_{c}_share"].fillna(0) > 0.05) & df["reference_source"].ne("no_history")
            n, k = df.loc[rest, f"ch_{c}_n"].sum(), df.loc[rest, f"ch_{c}_declined"].sum()
            p0 = float((df.loc[rest, f"ref_ch_{c}_declined_rate"] * df.loc[rest, f"ch_{c}_n"]).sum() / max(n, 1))
            s_dec = float(s_of(stats.binom.sf(k - 1, n, max(p0, 1e-4)))) if n else 0.0
            s_low = 0.0 if bool(hol[day].any()) else float(s_of(count_cdf(n, max(exp_c[rest].sum(), 0.5), dispersion)))
            members = pd.Series(False, index=df.index)
            if s_dec >= NETWORK_RESIDUAL:
                members |= rest & df[f"ch_{c}_declined"].ge(1)
            if s_low >= NETWORK_RESIDUAL:
                members |= rest & (exp_c >= 1) & (df[f"ch_{c}_n"] <= 0.3 * exp_c)
            if not members.any():
                continue
            ev = min(max(s_dec, s_low), float(df.loc[hit, "sig_network"].max()))
            total = int(hit.sum() + members.sum())
            up = members & (df["sig_network"] < ev)
            df.loc[up, "sig_network"] = ev
            df.loc[up, "network_channel"] = c
            df.loc[up, "network_member"] = "reached"
            df.loc[hit | members, "network_merchants"] = np.maximum(df.loc[hit | members, "network_merchants"], total)
            df.loc[hit, "network_member"] = df.loc[hit, "network_member"].replace("", "hit")


def compute_signals(df: pd.DataFrame, dispersion: float = 1.0) -> pd.DataFrame:
    df = df.sort_values(["merchant_id", "date"]).reset_index(drop=True)
    g = df.groupby("merchant_id")
    zero = df["tx_count"].eq(0)

    mu = df["expected_count"].clip(lower=0.5)
    net = np.exp(df["net_log_count_ratio"].fillna(0))
    if OPTIONS["category_holiday"] and "cat_day_factor" in df:
        net = df["cat_day_factor"].fillna(net)
    df["day_factor_used"] = net
    hol = df["is_holiday"].eq(1)
    mu_adj = np.where(hol, mu * net, mu)
    low_1d = np.where(hol, s_of(count_cdf(df["tx_count"], mu_adj, dispersion)), df["surprise_low_count"])
    high_1d = np.where(hol, s_of(count_sf_ge(df["tx_count"], mu_adj, dispersion)), df["surprise_high_count"])
    mu_s = pd.Series(mu_adj, index=df.index)
    roll3 = lambda s: s.groupby(df["merchant_id"]).transform(lambda x: x.rolling(3, min_periods=1).sum())

    nz = ~zero
    k3 = roll3(df["tx_count"].where(nz, 0))
    mu3 = roll3(mu_s.where(nz, 0)).clip(lower=0.5)
    low_3d = np.where(nz & (low_1d >= 1), s_of(count_cdf(k3, mu3, dispersion)), 0.0)
    low_cont = np.where(nz & (df["tx_count"] <= CONTINUATION_MAX_RATIO * mu_s), s_of(count_cdf(k3, mu3, dispersion)), 0.0)
    if OPTIONS["scan_drop"]:
        best = np.zeros(len(df))
        for w in SCAN_WINDOWS:
            roll_w = lambda s: s.groupby(df["merchant_id"]).transform(lambda x: x.rolling(w, min_periods=w).sum())
            kw, muw = roll_w(df["tx_count"].where(nz, 0)), roll_w(mu_s.where(nz, 0)).clip(lower=0.5)
            best = np.maximum(best, np.nan_to_num(s_of(count_cdf(kw, muw, dispersion))) - np.log10(len(SCAN_WINDOWS)))
        low_3d = np.maximum(low_3d, np.where(nz & (low_1d >= 1), best, 0.0))

    ch_low, worst_low = df["surprise_channel_low_max"].to_numpy(), df["worst_channel_low"].to_numpy()
    if hol.any():
        lows = [np.where(mu_adj * df[f"ref_ch_{c}_share"].fillna(0) >= 1,
                         s_of(count_cdf(df[f"ch_{c}_n"], np.clip(mu_adj * df[f"ref_ch_{c}_share"].fillna(0), 0.5, None),
                                        dispersion)), 0.0) for c in CHANNELS]
        ch_low = np.where(hol, np.max(lows, axis=0), ch_low)
        worst_low = np.where(hol, np.array(CHANNELS)[np.argmax(lows, axis=0)], worst_low)
        for c, v in zip(CHANNELS, lows):
            df[f"surprise_ch_{c}_low"] = np.where(hol, v, df[f"surprise_ch_{c}_low"])
    df["worst_channel_low"] = worst_low

    run = (zero != zero.groupby(df["merchant_id"]).shift()).cumsum()
    mu_zero = mu_s.where(zero, 0).groupby([df["merchant_id"], run]).transform(
        lambda x: x.rolling(3, min_periods=1).sum())
    df["sig_interruption"] = np.where(zero, mu_zero * np.log10(np.e), 0.0)

    gap = df["max_gap_hours"].fillna(24).clip(upper=24)
    p_gap_hol = np.clip((1 + mu_adj * (24 - gap) / 24) * np.exp(-mu_adj * gap / 24), EPS, 1)
    base_gap, hol_gap = df["surprise_gap"], s_of(p_gap_hol)
    if OPTIONS["hour_profiles"] and "gap_mass_cat" in df:
        # silence weighted by the learned 24-hour profiles; unusual only if BOTH the shop type's profile and the
        # merchant's own profile find it unusual (smaller evidence kept)
        base_gap = df["surprise_gap_profile"]
        hol_gap = np.minimum(*[s_of(np.clip((1 + mu_adj * (1 - df[c])) * np.exp(-mu_adj * df[c]), EPS, 1))
                               for c in ("gap_mass_cat", "gap_mass_own")])
    df["surprise_gap"] = np.where(hol, hol_gap, base_gap)
    p_gap = np.clip(10 ** -df["surprise_gap"].fillna(0), EPS, 1)
    chi = roll3(pd.Series(np.where(nz, -2 * np.log(p_gap), 0.0), index=df.index))
    n_days = roll3(nz.astype(int)).clip(lower=1)
    fisher = s_of(stats.chi2.sf(chi, 2 * n_days))
    partial = np.where(df["surprise_gap"] >= 1, np.maximum(df["surprise_gap"], fisher), df["surprise_gap"])

    df["sig_drop"] = np.where(zero, 0.0, np.maximum(low_1d, low_3d))
    df["sig_surge"] = np.maximum(high_1d, np.where(hol, 0, df["surprise_high_count_3d"]))
    df["sig_partial"] = np.where(zero, 0.0, partial)
    df["sig_declined"] = df["surprise_declined"]
    df["sig_cancelled"] = df["surprise_cancelled"]
    df["sig_refunded"] = df["surprise_refunded"]
    df["sig_hours"] = np.where(zero | ~pd.Series(OPTIONS["hour_profiles"], index=df.index),
                               0.0, df.get("surprise_hours", pd.Series(0.0, index=df.index)).fillna(0))
    amount = df["surprise_amount_high"]
    if OPTIONS["amount_magnitude"] and "surprise_amount_mag" in df:
        amount = np.maximum(amount, df["surprise_amount_mag"].fillna(0))
    df["sig_amount_high"] = amount
    df["ctx_amount_low"] = df["surprise_amount_low"]
    df["sig_channel_declined"] = df["surprise_channel_declined_max"]
    df["sig_channel_drop"] = np.where(zero, 0.0, ch_low)

    df["sig_network"] = 0.0
    df["network_channel"] = ""
    df["network_merchants"] = 0
    grp = df["network_group"] if "network_group" in df else df["merchant_id"]
    world = df["network_world"] if "network_world" in df else None
    for c in CHANNELS:
        users = df[f"ref_ch_{c}_share"].fillna(0) > 0.05
        hit = users & ((df[f"surprise_ch_{c}_declined"] >= CHANNEL_HIT) | (df[f"surprise_ch_{c}_low"] >= CHANNEL_HIT))
        if hol.any():
            hit &= ~hol | (df[f"surprise_ch_{c}_declined"] >= CHANNEL_HIT)
        if world is None:
            k = grp.where(hit).groupby(df["date"]).transform("nunique")
            n = grp.where(users).groupby(df["date"]).transform("nunique").clip(lower=1)
        else:
            k, n = _world_counts(df, grp, world, hit, users)
        p_hit = 10 ** -CHANNEL_HIT
        s_net = pd.Series(s_of(stats.binom.sf(k - 1, n, p_hit)), index=df.index)
        better = hit & (k >= NETWORK_MIN_MERCHANTS) & (s_net > df["sig_network"])
        df.loc[better, "sig_network"] = s_net[better]
        df.loc[better, "network_channel"] = c
        df.loc[better, "network_merchants"] = k[better]
    df["network_member"] = ""
    if OPTIONS["network_pooled"]:
        pooled_network(df, hol, world)
    if OPTIONS["network_extension"]:
        extend_network_incidents(df, hol, world, dispersion)

    sig_cols = list(SIGNALS)
    df[sig_cols] = df[sig_cols].fillna(0).clip(lower=0)

    prior_tx = g["tx_count"].transform(lambda s: s.shift(1).fillna(0).cumsum())
    first_day = pd.to_datetime(df["date"]).min()
    burn_in = pd.to_datetime(df["date"]) < first_day + pd.Timedelta(days=BURN_IN_DAYS)
    no_ref = df["reference_source"].eq("no_history") | prior_tx.eq(0) | burn_in
    df.loc[no_ref, sig_cols] = 0.0
    df["guard"] = np.where(no_ref, "no_reference", "")
    warm = df["history_days"] < WARMUP_DAYS
    df.loc[warm, VOLUME_SIGNALS] = 0.0
    df.loc[warm & ~no_ref, "guard"] = "new_merchant_warmup"
    young = df["history_days"] < 14
    df.loc[young & ~warm & ~no_ref, "guard"] = "new_merchant_stricter"
    df.loc[young, sig_cols] = (df.loc[young, sig_cols] - WARMUP_EXTRA).clip(lower=0)
    df.loc[hol & df["guard"].eq(""), "guard"] = "holiday_network_relative"
    # evidence used only to CONTINUE an open drop (never to open one): the last 3 active days together, while today
    # is still clearly below its usual level; same guards as the other volume signals
    cont = pd.Series(np.where(zero, 0.0, np.nan_to_num(low_cont)), index=df.index)
    cont[no_ref | warm] = 0.0
    cont[young] = (cont[young] - WARMUP_EXTRA).clip(lower=0)
    df["sig_drop_cont"] = np.maximum(df["sig_drop"], cont) if OPTIONS["drop_continuation"] else df["sig_drop"]
    return df


def families(df: pd.DataFrame) -> dict:
    """Signal families + 'still deviating in the same direction' test for each family."""
    up = df["tx_count"] > df["expected_count"]
    down = df["tx_count"] < df["expected_count"]
    dec_up = df["declined_rate"].fillna(0) > df["ref_declined_rate"]
    amt_up = df["amount_median"].fillna(0) > df["ref_amount_q50_tx"].fillna(np.inf)
    no = pd.Series(False, index=df.index)
    return {
        "low_activity": (["sig_interruption", "sig_drop", "sig_partial", "sig_channel_drop"], down.to_numpy()),
        "high_activity": (["sig_surge"], up.to_numpy()),
        "declines": (["sig_declined", "sig_channel_declined"], dec_up.to_numpy()),
        "network": (["sig_network"], no.to_numpy()),
        "amount_high": (["sig_amount_high"], amt_up.to_numpy()),
        "cancel_refund": (["sig_cancelled", "sig_refunded"], no.to_numpy()),
        "hours": (["sig_hours"], no.to_numpy()),
    }


def hysteresis(ev: np.ndarray, same_dir: np.ndarray, t_high: float, t_low: float,
               causal: bool = True, ev_cont: np.ndarray | None = None) -> np.ndarray:
    """causal=True (default, no look-ahead): a day is flagged using ONLY today and the past -
      it OPENS an episode if today >= t_high, or CONTINUES the episode open yesterday
      if today >= t_low. A later day can never change an earlier decision.
    causal=False (retrospective, kept for comparison only): runs of days >= t_low that
      contain a day >= t_high anywhere, with one-day bridging - uses future days.
    """
    n = len(ev)
    cont = ev if ev_cont is None else ev_cont
    if causal:
        on = np.zeros(n, dtype=bool)
        for i in range(n):
            on[i] = ev[i] >= t_high or (i > 0 and on[i - 1] and cont[i] >= t_low)
        return on
    cand = ev >= t_low
    for i in range(1, n - 1):
        if not cand[i] and cand[i - 1] and cand[i + 1] and same_dir[i]:
            cand[i] = True
    on = np.zeros(n, dtype=bool)
    i = 0
    while i < n:
        if cand[i]:
            j = i
            while j + 1 < n and cand[j + 1]:
                j += 1
            if ev[i:j + 1].max() >= t_high:
                on[i:j + 1] = True
            i = j + 1
        else:
            i += 1
    return on

def detect(df: pd.DataFrame, t_high: float = T_HIGH, t_low: float = T_LOW, causal: bool = True,
           dispersion: float = 1.0) -> pd.DataFrame:
    df = df.rename(columns={c: f"{c}_true" for c in ["is_anomaly", "anomaly_type", "episode_id"] if c in df})
    df = compute_signals(df, dispersion)
    sig = df[list(SIGNALS)].to_numpy()
    df["evidence"] = sig.max(axis=1)
    df["top_signal"] = np.array(list(SIGNALS))[sig.argmax(axis=1)]

    flagged = np.zeros(len(df), dtype=bool)
    fam_ev = np.zeros(len(df))
    fam_top = np.array([""] * len(df), dtype=object)
    levels = t_high if isinstance(t_high, dict) else {}
    t_high = levels.get("default", T_HIGH) if levels else t_high
    for fam, (cols, same_dir) in families(df).items():
        th_f = levels.get(fam, t_high)
        ev_all = df[cols].max(axis=1).to_numpy()
        if fam == "network":
            # a weak network signal may continue an incident only on the SAME channel as the day before
            prev = df.groupby("merchant_id")["network_channel"].shift().fillna("")
            ev_all = np.where((ev_all < th_f) & (df["network_channel"] != prev).to_numpy(), 0.0, ev_all)
        top_all = np.array(cols)[df[cols].to_numpy().argmax(axis=1)]
        cont_all = None
        if fam == "low_activity" and "sig_drop_cont" in df:
            cont_all = df[[c if c != "sig_drop" else "sig_drop_cont" for c in cols]].max(axis=1).to_numpy()
        for m, idx in df.groupby("merchant_id").indices.items():
            ev, sd = ev_all[idx], same_dir[idx]
            on = hysteresis(ev, sd, th_f, t_low, causal, None if cont_all is None else cont_all[idx])
            rec = ev_all[idx] if cont_all is None else np.maximum(ev_all[idx], np.where(on, cont_all[idx], 0.0))
            top = top_all[idx] if cont_all is None else np.where(rec > ev_all[idx], "sig_drop", top_all[idx])
            better = on & (rec > fam_ev[idx])
            fam_ev[idx[better]] = rec[better]
            fam_top[idx[better]] = top[better]
            flagged[idx[on]] = True
    df["is_anomaly"] = flagged.astype(int)
    use_fam = flagged & (fam_ev > 0)
    df.loc[use_fam, "top_signal"] = fam_top[use_fam]
    df.loc[use_fam, "evidence"] = fam_ev[use_fam]

    s_eff = np.where(df["is_anomaly"].eq(1), np.maximum(df["evidence"], t_high), np.minimum(df["evidence"], t_high - 1e-6))
    df["anomaly_score"] = np.round(1 / (1 + np.exp(-(s_eff - t_high) / SCORE_SCALE)), 4)
    return finalize(df)


def finalize(df: pd.DataFrame) -> pd.DataFrame:
    """From is_anomaly + anomaly_score (+ signals): episodes, types, impact, criticality,
    explanations. Shared by every model, so any model's alerts get the same explanation.
    """
    flagged = df["is_anomaly"].eq(1).to_numpy()
    df["episode_id"] = ""
    ep_no = 0
    for m, idx in df.groupby("merchant_id").indices.items():
        prev = False
        for i in idx:
            if flagged[i]:
                if not prev:
                    ep_no += 1
                df.at[i, "episode_id"] = f"{m}-E{ep_no:03d}"
            prev = flagged[i]
    df["anomaly_type"] = np.where(flagged, df["top_signal"].map(SIGNALS), "NORMAL")
    df["episode_type"] = ""
    ep = df[df["is_anomaly"].eq(1)]
    if len(ep):
        tot = ep.groupby("episode_id")[list(SIGNALS)].sum()
        df.loc[ep.index, "episode_type"] = ep["episode_id"].map(tot.idxmax(axis=1).map(SIGNALS))
    df = add_impact(df)
    df = add_explanations(df)
    return df


def impact_for(df: pd.DataFrame, t: pd.Series) -> np.ndarray:
    """Money involved (DZD) on each row if it were an anomaly of type t: missing payments x usual ticket,
    extra declined payments x usual ticket, or the gap between observed and usual value (surges, amounts)."""
    ticket = df["ref_amount_median"].fillna(df["ref_amount_median"].median())
    missing_tx = (df["expected_count"] - df["tx_count"]).clip(lower=0)
    extra_declined = (df["n_declined"] - df["ref_declined_rate"] * df["tx_count"]).clip(lower=0)
    expected_value = df["expected_count"] * ticket
    value_gap = (df["amount_accepted_sum"].fillna(0) - expected_value).abs()
    return np.select(
        [t.isin(["INTERRUPTION", "DROP_VOLUME", "PARTIAL_OUTAGE", "CHANNEL_DROP"]),
         t.isin(["SPIKE_DECLINED", "CHANNEL_DECLINED"]),
         t.eq("CHANNEL_OUTAGE"),
         t.isin(["ATYPICAL_SURGE", "SPIKE_AMOUNT", "AMOUNT_DROP", "CANCELLATION_SPIKE", "REFUND_SPIKE"])],
        [missing_tx * ticket, extra_declined * ticket,
         np.maximum(missing_tx, extra_declined) * ticket, value_gap], default=0.0)


def add_impact(df: pd.DataFrame) -> pd.DataFrame:
    impact = impact_for(df, df["anomaly_type"])
    df["impact_dzd"] = np.where(df["is_anomaly"].eq(1), np.round(impact, 0), 0.0)
    df["revenue_at_risk"] = df["anomaly_type"].isin(LOSS_TYPES)
    return add_severity(df)


ORDER = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
FAMILY_OF_TYPE = {"INTERRUPTION": "low", "DROP_VOLUME": "low", "PARTIAL_OUTAGE": "low", "CHANNEL_DROP": "low",
                  "ATYPICAL_SURGE": "high", "SPIKE_AMOUNT": "amount", "SPIKE_DECLINED": "declines",
                  "CHANNEL_DECLINED": "declines", "CHANNEL_OUTAGE": "network", "CANCELLATION_SPIKE": "cancel_refund",
                  "REFUND_SPIKE": "cancel_refund", "UNUSUAL_HOURS": "hours"}


def anomaly_subtype(df: pd.DataFrame) -> np.ndarray:
    """Leaves of the taxonomy: each type is split by how it shows in the data."""
    t = df["anomaly_type"]
    col = lambda c, d=0.0: df[c] if c in df else pd.Series(d, index=df.index)
    rules = [
        (t.eq("INTERRUPTION") & col("zero_streak").ge(2), "MULTI_DAY_STOP"),
        (t.eq("INTERRUPTION"), "FULL_DAY_STOP"),
        (t.eq("DROP_VOLUME") & (col("surprise_low_count_3d") > col("surprise_low_count") + 0.5), "SUSTAINED_DROP"),
        (t.eq("DROP_VOLUME"), "SUDDEN_DROP"),
        (t.eq("PARTIAL_OUTAGE") & col("last_hour", 23).le(18), "STOPPED_EARLY"),
        (t.eq("PARTIAL_OUTAGE"), "LONG_SILENCE"),
        (t.eq("ATYPICAL_SURGE") & col("cancelled_rate_excess").gt(0.1), "SURGE_WITH_CANCELLATIONS"),
        (t.eq("ATYPICAL_SURGE"), "VOLUME_SURGE"),
        (t.eq("SPIKE_AMOUNT") & col("amount_log_ratio").ge(np.log(1.8)), "ALL_PAYMENTS_HIGHER"),
        (t.eq("SPIKE_AMOUNT"), "SOME_LARGE_PAYMENTS"),
        (t.isin(["SPIKE_DECLINED", "CHANNEL_DECLINED"]) & (col("sig_channel_declined") >= col("sig_declined")), "DECLINES_ONE_CHANNEL"),
        (t.eq("SPIKE_DECLINED"), "DECLINES_ALL_CHANNELS"),
        (t.eq("CHANNEL_OUTAGE") & col("network_member", "").eq("reached"), "NETWORK_INCIDENT_REACHED"),
        (t.eq("CHANNEL_OUTAGE"), "NETWORK_INCIDENT_HIT"),
        (t.eq("CHANNEL_DROP"), "ONE_CHANNEL_SILENT"),
    ]
    sub = np.select([c.fillna(False).to_numpy(dtype=bool) for c, _ in rules], [s for _, s in rules], default="")
    sub = np.where(sub == "", t.to_numpy(dtype=object), sub)
    return np.where(df["is_anomaly"].eq(1), sub, "")


SEVERITY_LEVELS = (30, 50, 75)   # MEDIUM / HIGH / CRITICAL from, on the business part (type already inside)
# One 0-100 scale for every merchant-day: 0-24 NONE (normal; how close it came to the line), 25 = the anomaly line
# (the only boundary the labels can teach: it is the detection decision), 25-100 = LOW .. CRITICAL (business part,
# cut-offs chosen, not learned). On this scale: LOW from 25, MEDIUM from 47.5, HIGH from 62.5, CRITICAL from 81.25.
NONE_LINE = 25


def to_scale(business):
    """Business severity of an anomaly (0-100) -> the shared scale (25-100)."""
    return np.round(NONE_LINE + (100 - NONE_LINE) * np.asarray(business, dtype=float) / 100, 0)


def problem_size(f: pd.DataFrame, t: pd.Series) -> pd.Series:
    """Size of the problem on a 0-1 scale if the row were an anomaly of type t (share of payments lost, extra
    decline rate, surge or amount ratio, ...)."""
    col = lambda c, d=0.0: f[c].fillna(d) if c in f else pd.Series(d, index=f.index)
    exp = col("expected_count", 1.0).clip(lower=0.5)
    tx = col("tx_count")
    lost = ((exp - tx) / exp).clip(0, 1)
    declines = (col("declined_rate") - col("ref_declined_rate")).clip(0, 1)
    size_by_type = {
        "INTERRUPTION": pd.Series(1.0, index=f.index), "DROP_VOLUME": lost, "PARTIAL_OUTAGE": lost,
        "CHANNEL_DROP": lost.clip(lower=0.3), "SPIKE_DECLINED": declines, "CHANNEL_DECLINED": declines,
        "CHANNEL_OUTAGE": declines.clip(lower=lost),
        "ATYPICAL_SURGE": (np.log((tx + 1) / (exp + 1)) / np.log(5)).clip(0, 1),
        "SPIKE_AMOUNT": (col("amount_log_ratio") / np.log(5)).clip(0, 1),
        "CANCELLATION_SPIKE": (2 * col("cancelled_rate_excess")).clip(0, 1),
        "REFUND_SPIKE": (2 * col("refunded_rate_excess")).clip(0, 1),
        "UNUSUAL_HOURS": pd.Series(0.5, index=f.index)}
    size = pd.Series(0.0, index=f.index)
    for typ, s in size_by_type.items():
        size = size.where(t.ne(typ), s)
    return size


def severity_parts(df: pd.DataFrame, f: pd.DataFrame, day_no: pd.Series, rec: pd.Series) -> dict:
    """Each reason for severity on a 0-1 scale (f = flagged rows of df)."""
    t = f["anomaly_type"]
    col = lambda c, d=0.0: f[c].fillna(d) if c in f else pd.Series(d, index=f.index)
    size = problem_size(f, t) * t.map(TYPE_IMPORTANCE).fillna(0.5)

    lo, hi = np.log10(IMPACT_FLOOR_DZD), np.log10(IMPACT_FULL_DZD)
    money = ((np.log10(1 + col("impact_dzd")) - lo) / (hi - lo)).clip(0, 1)
    usual_value = (df["ref_amount_median"] * df["expected_count"]).fillna(0)
    ratio = usual_value / usual_value.groupby(df["date"]).transform("median").replace(0, np.nan)
    importance = (ratio.reindex(f.index).fillna(1) / 3).clip(0, 1)
    breadth = np.zeros(len(f))   # breadth belongs to the incident, not to each member (see add_severity)
    last_day = f.groupby("episode_id")["_d"].transform("max")
    ongoing = ((f["_d"] == last_day) & (last_day == pd.to_datetime(df["date"]).max())).astype(float)

    intensity = 1 - np.exp(-(col("evidence") - T_LOW).clip(lower=0) / EVIDENCE_SCALE)
    confidence = 0.5 + 0.5 * intensity
    confidence = confidence * np.where(col("is_holiday").eq(1) | col("history_days", 99).lt(14), CONTEXT_DISCOUNT, 1)
    if "stat_flag" in f:
        confidence = confidence * np.where(f["stat_flag"].eq(0), ML_ONLY_DISCOUNT, 1)
    return {"size": size, "duration": 1 - 0.5 ** (day_no - 1), "breadth": pd.Series(breadth, index=f.index),
            "money": money, "importance": importance, "recurrence": ((rec - 1) / 2).clip(0, 1),
            "ongoing": ongoing, "confidence": confidence}


def add_severity(df: pd.DataFrame) -> pd.DataFrame:
    """severity_score (0-100), recurrence, incident_id and criticality for flagged days (see SEVERITY_WEIGHTS)."""
    flagged = df["is_anomaly"].eq(1)
    df["anomaly_subtype"] = anomaly_subtype(df)
    # normal days: 0-24 = how close the day came to the anomaly line (from the learned detection score)
    df["severity_score"] = np.floor((2 * df["anomaly_score"].fillna(0)).clip(0, 1) * (NONE_LINE - 1))
    df["recurrence"] = ""
    df["incident_id"] = ""
    df["criticality"] = ""
    if not flagged.any():
        return df
    f = df[flagged].copy()
    f["_d"] = pd.to_datetime(f["date"])
    f = f.sort_values(["merchant_id", "_d"])
    day_no = f.groupby("episode_id").cumcount() + 1
    fam = f["anomaly_type"].map(FAMILY_OF_TYPE).fillna("other")
    ep = f.assign(_fam=fam).groupby("episode_id").agg(m=("merchant_id", "first"), start=("_d", "min"),
                                                      fam=("_fam", lambda s: s.mode().iloc[0]))
    counts = {}
    for e, r in ep.iterrows():
        same = ep[(ep["m"] == r["m"]) & (ep["fam"] == r["fam"]) & (ep["start"] <= r["start"])
                  & (ep["start"] >= r["start"] - pd.Timedelta(days=RECURRENCE_WINDOW_DAYS))]
        counts[e] = len(same)
    rec = f["episode_id"].map(counts).fillna(1).astype(int)
    parts = severity_parts(df, f, day_no, rec)
    w = SEVERITY_WEIGHTS
    keep = np.ones(len(f))
    for k, a in w.items():
        keep = keep * (1 - a * parts[k])
    score = 100 * parts["confidence"] * (1 - keep)
    for k in w:
        f[f"sev_{k}"] = np.round(parts[k], 2)
    f["sev_confidence"] = np.round(parts["confidence"], 2)
    lvl = [ORDER[sum(s >= c for c in SEVERITY_LEVELS)] for s in score]
    f["sev_business"] = score
    f["severity_score"] = to_scale(score)
    f["recurrence"] = np.select([rec >= 3, rec == 2], ["RECURRING", "REPEATED_WARNING"], "ISOLATED")
    f["_lvl"] = pd.Series(lvl, index=f.index).map(ORDER.index)

    ep_lvl = f.groupby("episode_id")["_lvl"].transform("max")
    if "stat_flag" in f:
        ml_only = f.groupby("episode_id")["stat_flag"].transform("max").eq(0)
        ep_lvl = np.where(ml_only, np.minimum(ep_lvl, ORDER.index("MEDIUM")), ep_lvl)
    f["criticality"] = pd.Series(ep_lvl, index=f.index).map(lambda i: ORDER[int(i)])

    # one incident per shared cause: every merchant hit by the same channel failure the same day; the incident
    # gets its own level (HIGH from 5 merchants, CRITICAL from 10), each merchant keeps its own
    net = f["anomaly_type"].eq("CHANNEL_OUTAGE") & f["network_channel"].fillna("").ne("")
    f["incident_id"] = np.where(net, "INC-" + f["date"].astype(str) + "-" + f["network_channel"].astype(str).str.upper(),
                                f["episode_id"])
    f["incident_criticality"] = f["criticality"]
    f["incident_severity"] = f["severity_score"]
    for inc, g in f[net].groupby("incident_id"):
        n = int(g["network_merchants"].max())
        breadth = min(max((n - 1) / 9, 0), 1)
        sev = round(100 * (1 - (1 - g["sev_business"].max() / 100) * (1 - SEVERITY_WEIGHTS["breadth"] * breadth)))
        floor = 3 if n >= NETWORK_CRITICAL_MERCHANTS else 2 if n >= NETWORK_HIGH_MERCHANTS else 0
        lvl = max(sum(sev >= c for c in SEVERITY_LEVELS), floor)
        f.loc[g.index, "incident_criticality"] = ORDER[lvl]
        f.loc[g.index, "incident_severity"] = to_scale(sev)
    df["incident_criticality"] = ""
    df["incident_severity"] = 0.0
    for c in ["anomaly_subtype", "severity_score", "recurrence", "incident_id", "criticality", "incident_criticality",
              "incident_severity"] + [c for c in f.columns if c.startswith("sev_")]:
        df.loc[f.index, c] = f[c]
    return df


def fmt_dzd(x: float) -> str:
    return f"{x:,.0f} DZD".replace(",", " ")


def odds(s: float) -> str:
    if s >= 4:
        return "less than once in 10,000 normal days"
    return f"about once in {int(round(10 ** s, -1 if s > 2 else 0)):,} normal days"


def factor_text(r: pd.Series, s: str) -> str:
    exp = r["expected_count"]
    if s == "sig_interruption":
        return f"no transactions at all (usually about {exp:.0f})"
    if s == "sig_drop":
        txt = f"{int(r['tx_count'])} transactions instead of about {exp:.0f} ({(r['tx_count'] / exp - 1) * 100:+.0f}%)"
        if max(r["surprise_low_count_3d"], r.get("sig_drop_cont", 0)) > r["surprise_low_count"] + 0.5:
            txt += "; activity has stayed low over the last 3 days"
        return txt
    if s == "sig_surge":
        return f"{int(r['tx_count'])} transactions instead of about {exp:.0f} (x{r['tx_count'] / max(exp, 0.5):.1f})"
    if s == "sig_declined":
        return (f"{int(r['n_declined'])} of {int(r['tx_count'])} payments declined "
                f"({r['declined_rate'] * 100:.0f}% vs {r['ref_declined_rate'] * 100:.0f}% usually)")
    if s == "sig_cancelled":
        return f"{r['cancelled_rate'] * 100:.0f}% of payments cancelled (usually {r['ref_cancelled_rate'] * 100:.0f}%)"
    if s == "sig_refunded":
        return f"{r['refunded_rate'] * 100:.0f}% of payments refunded (usually {r['ref_refunded_rate'] * 100:.0f}%)"
    if s == "sig_amount_high":
        times = np.exp(r["amount_log_ratio"]) if pd.notna(r.get("amount_log_ratio", np.nan)) else np.nan
        times_txt = f" (about x{times:.1f})" if pd.notna(times) and times >= 1.3 else ""
        return (f"typical payment {fmt_dzd(r['amount_median'])} vs {fmt_dzd(r['ref_amount_q50_tx'])} usually{times_txt}; "
                f"{r['share_above_ref_q75'] * 100:.0f}% of payments above the usual high range (normally 25%)")
    if s == "sig_partial":
        return (f"no transactions for {r['max_gap_hours']:.0f} hours (last payment at {int(r['last_hour']):02d}:00); "
                f"the longest pause is usually about {r['ref_max_gap_hours']:.0f} hours")
    if s == "sig_channel_declined":
        c = r["worst_channel_declined"]
        return f"declines concentrated on {CHANNEL_NAMES.get(c, c)} ({int(r[f'ch_{c}_declined'])} of {int(r[f'ch_{c}_n'])})"
    if s == "sig_channel_drop":
        c = r["worst_channel_low"]
        exp_c = exp * r[f"ref_ch_{c}_share"]
        return f"{CHANNEL_NAMES.get(c, c)} payments: {int(r[f'ch_{c}_n'])} instead of about {exp_c:.0f}"
    if s == "sig_hours":
        return (f"payments spread over the day unlike both its type of shop and its own usual hours "
                f"(shops of this type are busiest around {int(r.get('hour_profile_peak', 12)):02d}:00)")
    if s == "sig_network":
        c = r["network_channel"]
        txt = f"{CHANNEL_NAMES.get(c, c)} problems at {int(r['network_merchants'])} merchants on the same day"
        if c in CHANNEL_NAMES and r.get(f"ch_{c}_n", 0) > 0:
            txt += f"; here {int(r[f'ch_{c}_declined'])} of {int(r[f'ch_{c}_n'])} {CHANNEL_NAMES[c]} payments were declined"
        return txt
    return ""


def add_explanations(df: pd.DataFrame) -> pd.DataFrame:
    expl, facts, ref = [], [], []
    day_names = pd.to_datetime(df["date"]).dt.strftime("%A %d %b")
    for i, r in df.iterrows():
        if r["is_anomaly"] != 1:
            expl.append(""); facts.append(""); ref.append("")
            continue
        sigs = sorted(((r[s], s) for s in SIGNALS if r[s] >= T_LOW), reverse=True)[:3] or [(r["evidence"], r["top_signal"])]
        parts = [factor_text(r, s) for _, s in sigs]
        parts = [p for p in parts if p]
        reference = ("its own previous 28 days, adjusted for the day of the week"
                     if r["reference_source"] == "own_history"
                     else "similar merchants in the same category (not enough history yet)")
        text = (f"{TYPE_LABEL[r['anomaly_type']]} at {r['merchant_id']} on {day_names[i]}: {parts[0]}. ")
        if len(parts) > 1:
            text += "Also: " + "; ".join(parts[1:]) + ". "
        if r["is_holiday"] == 1:
            text += (f"{r['holiday_name']} is a public holiday; this was judged against what similar merchants did that day. "
                     if r["holiday_name"] != "an unlisted network-wide quiet day" else
                     "The whole network was much quieter than usual (no public holiday listed); this was judged against "
                     "what similar merchants did that day. ")
        if r.get("network_member", "") == "reached" and r["top_signal"] == "sig_network":
            text += (f"A failure this wide would happen by chance {odds(r['evidence'])} (the other merchants' payments on "
                     f"this channel that day were compared with their usual decline rates).")
        else:
            text += f"A day like this would happen by chance {odds(r['evidence'])} for this merchant (compared with {reference})."
        if str(r.get("trap_checks", "") or ""):
            text += f" Checked: {r['trap_checks']}."
        expl.append(text)
        facts.append(" | ".join(parts))
        ref.append(reference)
    df["contributing_factors"] = facts
    df["reference_used"] = ref
    df["explanation"] = expl
    text = (df["explanation"] + " " + df["contributing_factors"]).str.lower()
    bad = text.str.contains("|".join(FORBIDDEN_TERMS), regex=True)
    if bad.any():
        raise ValueError(f"forbidden wording in {int(bad.sum())} explanations")
    return df


OUTPUT_COLS = ["merchant_id", "date", "merchant_category", "anomaly_score", "is_anomaly", "anomaly_type",
               "episode_id", "episode_type", "criticality", "impact_dzd", "evidence", "top_signal", "guard",
               "tx_count", "expected_count", "n_declined", "declined_rate", "ref_declined_rate",
               "amount_median", "ref_amount_q50_tx", "max_gap_hours", "network_channel", "network_merchants",
               "reference_source", "contributing_factors", "explanation"] + list(SIGNALS)


class StatisticalModel:
    """Layer 1a - statistical engine. No training: each day is compared with the merchant's own
    normal (median of the previous 28 days, weekday-adjusted) through exact Poisson / binomial
    tail probabilities, and episodes are opened / continued with per-family hysteresis.
    """

    def __init__(self, t_high: float = 3.5, t_low: float = T_LOW, dispersion: float = 1.0):
        self.t_high, self.t_low, self.dispersion = t_high, t_low, dispersion

    def fit(self, daily: pd.DataFrame | None = None) -> "StatisticalModel":
        return self

    def predict(self, daily: pd.DataFrame) -> pd.DataFrame:
        d = daily.copy()
        if "network_group" not in d:
            d["network_group"] = network_group_for(d["merchant_id"])
        return detect(d, t_high=self.t_high, t_low=self.t_low, dispersion=getattr(self, "dispersion", 1.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", required=True)
    ap.add_argument("--out", required=True, help="full predictions with explanations")
    ap.add_argument("--template", help="Data/y_pred_template.csv: rows to submit")
    ap.add_argument("--submission", help="where to write y_pred_anomalies.csv")
    a = ap.parse_args()

    feats = pd.read_csv(a.features)
    pred = detect(feats)
    extra = [c for c in ["is_anomaly_true", "anomaly_type_true", "episode_id_true", "is_synthetic"] if c in pred]
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    pred[[c for c in OUTPUT_COLS if c in pred] + extra].to_csv(out, index=False)
    eps = pred[pred["is_anomaly"].eq(1)].groupby("episode_id").agg(
        merchant_id=("merchant_id", "first"), start=("date", "min"), end=("date", "max"),
        days=("date", "size"), type=("episode_type", "first"), criticality=("criticality", "first"),
        peak_score=("anomaly_score", "max"), impact_dzd=("impact_dzd", "sum")).reset_index()
    eps.to_csv(out.with_name(out.stem + "_episodes.csv"), index=False)
    print(f"{len(pred):,} merchant-days | {int(pred['is_anomaly'].sum())} anomalous days | {len(eps)} episodes -> {out}")

    if a.template and a.submission:
        tpl = pd.read_csv(a.template)[["merchant_id", "date"]]
        sub = tpl.merge(pred[["merchant_id", "date", "is_anomaly", "anomaly_score"]], on=["merchant_id", "date"], how="left")
        missing = sub["is_anomaly"].isna().sum()
        sub["is_anomaly"] = sub["is_anomaly"].fillna(0).astype(int)
        sub["anomaly_score"] = sub["anomaly_score"].fillna(0.0)
        sub.to_csv(a.submission, index=False)
        print(f"submission: {len(sub)} rows ({missing} rows had no features -> 0) -> {a.submission}")


if __name__ == "__main__":
    main()
