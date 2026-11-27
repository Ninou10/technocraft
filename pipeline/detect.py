"""
SATIM anomaly detection engine.

Input : merchant-day feature table (pipeline/features.py)
Output: one row per merchant-day with
        anomaly_score (0-1), is_anomaly, anomaly_type, criticality, episode_id,
        observed vs reference values, contributing factors, plain-language explanation.

How it decides (no learning from the 7 labelled episodes -> labels stay a fair test):
  1. Every signal is a probability: "how likely is a day like this if the merchant
     behaves as usual?". Evidence S = -log10(probability)  (S=4 -> 1 chance in 10,000).
  2. Day evidence = strongest signal. Its signal gives the anomaly type.
  3. Hysteresis episodes: a run of consecutive days with S >= T_LOW that contains at
     least one day with S >= T_HIGH. T_HIGH = 4 because the test period has
     ~700 merchant-days x ~10 signals = ~7,000 checks -> < 1 false alarm expected.
  4. Guards for situations y_train never shows: public holidays (judged relative to
     the whole network), new merchants (warm-up), merchants with no activity yet.
  5. Criticality from business impact (DZD at risk), duration and network scope.

    python pipeline/detect.py --features artifacts/features_train.csv --out artifacts/predictions_train.csv
    python pipeline/detect.py --features artifacts/features_test.csv  --out artifacts/predictions_test.csv \
                              --template Data/y_pred_template.csv --submission y_pred_anomalies.csv
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

# --------------------------------------------------------------------------- #
# Parameters (each one is a Decision Log entry; criticality bands come from B1)
# --------------------------------------------------------------------------- #
T_HIGH = 4.0            # opens an episode: 1-in-10,000 day
T_LOW = 2.0             # keeps an open episode going: 1-in-100 day
SCORE_SCALE = 1.5       # slope of the 0-1 score around T_HIGH
BURN_IN_DAYS = 7        # first week of the whole dataset: no reference yet, nothing is judged
WARMUP_DAYS = 7         # new merchant: no volume-based alerts in its first week
WARMUP_EXTRA = 1.5      # ... and a stricter threshold until it has 14 days of history
NETWORK_MIN_MERCHANTS = 3   # same channel failing at >= 3 merchants -> network incident
CHANNEL_HIT = 2.0       # a merchant "fails" on a channel at S >= 2 (1-in-100)
EPS = 1e-12

# B1 Impact Matrix defaults (the business pack owns these numbers):
# base severity = what a miss costs SATIM for this kind of problem
BASE_SEVERITY = {
    "CHANNEL_OUTAGE": "HIGH",       # several merchants cannot take payments on a channel
    "INTERRUPTION": "HIGH",         # merchant cannot be paid at all
    "SPIKE_DECLINED": "HIGH",       # customers are being refused at the till
    "DROP_VOLUME": "MEDIUM",        # lost activity, cause unknown
    "PARTIAL_OUTAGE": "MEDIUM",
    "CHANNEL_DECLINED": "MEDIUM",
    "ATYPICAL_SURGE": "MEDIUM",     # capacity / data-quality check needed, no lost payments
    "SPIKE_AMOUNT": "MEDIUM",
    "CHANNEL_DROP": "LOW",
    "CANCELLATION_SPIKE": "LOW",
    "REFUND_SPIKE": "LOW",
    "AMOUNT_DROP": "LOW",
}
LOSS_TYPES = {"INTERRUPTION", "DROP_VOLUME", "PARTIAL_OUTAGE", "CHANNEL_DROP",
              "SPIKE_DECLINED", "CHANNEL_DECLINED", "CHANNEL_OUTAGE"}
LOSS_ESCALATION = 100_000  # DZD of payments lost over the episode -> one level up

CHANNEL_NAMES = {"ecom": "E-commerce (CIB / Edahabia)", "pos": "TPE / POS terminal",
                 "app": "Mobile App", "nfc": "Contactless / NFC"}
CHANNELS = list(CHANNEL_NAMES)

# signal -> anomaly type. Order = priority when two signals are equally strong.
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
}
VOLUME_SIGNALS = ["sig_interruption", "sig_drop", "sig_surge", "sig_partial", "sig_channel_drop"]

# B4 Explanation Standard: words that must never appear (spec 3.2 + jargon an operator
# cannot act on). Checked on every explanation the engine produces.
FORBIDDEN_TERMS = ["fraud", "fraude", "suspicious", "suspect", "criminal", "launder",
                   "poisson", "z-score", "surprise", "log10", "p-value"]

TYPE_LABEL = {
    "INTERRUPTION": "Activity interruption", "CHANNEL_OUTAGE": "Channel outage (several merchants)",
    "SPIKE_DECLINED": "Rise in declined payments", "DROP_VOLUME": "Drop in activity",
    "ATYPICAL_SURGE": "Unusual surge in activity", "SPIKE_AMOUNT": "Unusually high payment amounts",
    "PARTIAL_OUTAGE": "Activity stopped during the day", "CHANNEL_DECLINED": "Declines on one channel",
    "CHANNEL_DROP": "One channel stopped", "CANCELLATION_SPIKE": "Rise in cancellations",
    "REFUND_SPIKE": "Rise in refunds", "AMOUNT_DROP": "Unusually low payment amounts",
}


def network_group_for(merchant_ids: pd.Series) -> pd.Series:
    """Virtual merchants copied from one real merchant (SYN-TR-1741-012, SYN-1741-047 ...) are not
    independent: they count as that real merchant in the multi-merchant network check."""
    return merchant_ids.str.replace(r"^SYN-(?:[A-Z]{2}-)?(\d+)-\d+$", r"MER-\1", regex=True)


def s_of(p) -> np.ndarray:
    return -np.log10(np.clip(np.asarray(p, dtype=float), EPS, 1))


# --------------------------------------------------------------------------- #
# 1. signals
# --------------------------------------------------------------------------- #
def compute_signals(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["merchant_id", "date"]).reset_index(drop=True)
    g = df.groupby("merchant_id")
    zero = df["tx_count"].eq(0)

    # public holiday: judge volume relative to how the WHOLE network moved that day
    mu = df["expected_count"].clip(lower=0.5)
    net = np.exp(df["net_log_count_ratio"].fillna(0))
    hol = df["is_holiday"].eq(1)
    mu_adj = np.where(hol, mu * net, mu)
    low_1d = np.where(hol, s_of(stats.poisson.cdf(df["tx_count"], mu_adj)), df["surprise_low_count"])
    high_1d = np.where(hol, s_of(stats.poisson.sf(df["tx_count"] - 1, mu_adj)), df["surprise_high_count"])
    mu_s = pd.Series(mu_adj, index=df.index)
    roll3 = lambda s: s.groupby(df["merchant_id"]).transform(lambda x: x.rolling(3, min_periods=1).sum())

    # drop: 3-day window over days WITH activity only (empty days belong to the
    # interruption signal), counted only while today itself is low (>= 1-in-10)
    nz = ~zero
    k3 = roll3(df["tx_count"].where(nz, 0))
    mu3 = roll3(mu_s.where(nz, 0)).clip(lower=0.5)
    low_3d = np.where(nz & (low_1d >= 1), s_of(stats.poisson.cdf(k3, mu3)), 0.0)

    # interruption: P(no transaction on each of the last consecutive empty days, up to 3)
    run = (zero != zero.groupby(df["merchant_id"]).shift()).cumsum()
    mu_zero = mu_s.where(zero, 0).groupby([df["merchant_id"], run]).transform(
        lambda x: x.rolling(3, min_periods=1).sum())
    df["sig_interruption"] = np.where(zero, mu_zero * np.log10(np.e), 0.0)  # -log10(exp(-sum mu))

    # partial outage: Fisher combination of the silence probabilities of the last 3 active days
    # (on a holiday the silence is judged with the holiday-adjusted expected volume too)
    gap = df["max_gap_hours"].fillna(24).clip(upper=24)
    p_gap_hol = np.clip((1 + mu_adj * (24 - gap) / 24) * np.exp(-mu_adj * gap / 24), EPS, 1)
    df["surprise_gap"] = np.where(hol, s_of(p_gap_hol), df["surprise_gap"])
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
    df["sig_amount_high"] = df["surprise_amount_high"]
    # low amounts: supporting context only (not an alert): after an amount spike the
    # 28-day reference stays inflated, so normal days would wrongly look "too low"
    df["ctx_amount_low"] = df["surprise_amount_low"]
    df["sig_channel_declined"] = df["surprise_channel_declined_max"]
    df["sig_channel_drop"] = np.where(zero, 0.0, df["surprise_channel_low_max"])

    # network incident: the same channel failing at several merchants the same day
    df["sig_network"] = 0.0
    df["network_channel"] = ""
    df["network_merchants"] = 0
    # independent units for the network count (normally = merchant; copies of one
    # merchant used in augmentation share a group: they are not independent merchants)
    grp = df["network_group"] if "network_group" in df else df["merchant_id"]
    for c in CHANNELS:
        users = df[f"ref_ch_{c}_share"].fillna(0) > 0.05
        hit = users & ((df[f"surprise_ch_{c}_declined"] >= CHANNEL_HIT) | (df[f"surprise_ch_{c}_low"] >= CHANNEL_HIT))
        if hol.any():  # a quiet channel on a holiday is not an incident; declines still are
            hit &= ~hol | (df[f"surprise_ch_{c}_declined"] >= CHANNEL_HIT)
        k = grp.where(hit).groupby(df["date"]).transform("nunique")
        n = grp.where(users).groupby(df["date"]).transform("nunique").clip(lower=1)
        p_hit = 10 ** -CHANNEL_HIT
        s_net = pd.Series(s_of(stats.binom.sf(k - 1, n, p_hit)), index=df.index)
        better = hit & (k >= NETWORK_MIN_MERCHANTS) & (s_net > df["sig_network"])
        df.loc[better, "sig_network"] = s_net[better]
        df.loc[better, "network_channel"] = c
        df.loc[better, "network_merchants"] = k[better]

    sig_cols = list(SIGNALS)
    df[sig_cols] = df[sig_cols].fillna(0).clip(lower=0)

    # guards: no reference yet / new merchant warm-up
    prior_tx = g["tx_count"].transform(lambda s: s.shift(1).fillna(0).cumsum())
    # burn-in: the first BURN_IN_DAYS of the data have no reliable reference for anyone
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
    return df


# --------------------------------------------------------------------------- #
# 2. evidence, episodes, score, type
# --------------------------------------------------------------------------- #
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
    }


def hysteresis(ev: np.ndarray, same_dir: np.ndarray, t_high: float, t_low: float,
               causal: bool = True) -> np.ndarray:
    """causal=True (default, no look-ahead): a day is flagged using ONLY today and the past -
         it OPENS an episode if today >= t_high, or CONTINUES the episode open yesterday
         if today >= t_low. A later day can never change an earlier decision.
       causal=False (retrospective, kept for comparison only): runs of days >= t_low that
         contain a day >= t_high anywhere, with one-day bridging - uses future days."""
    n = len(ev)
    if causal:
        on = np.zeros(n, dtype=bool)
        for i in range(n):
            on[i] = ev[i] >= t_high or (i > 0 and on[i - 1] and ev[i] >= t_low)
        return on
    cand = ev >= t_low
    for i in range(1, n - 1):  # bridge a single same-direction day between two candidate days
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

def detect(df: pd.DataFrame, t_high: float = T_HIGH, t_low: float = T_LOW, causal: bool = True) -> pd.DataFrame:
    # keep ground truth (if present) aside: the detector never reads it
    df = df.rename(columns={c: f"{c}_true" for c in ["is_anomaly", "anomaly_type", "episode_id"] if c in df})
    df = compute_signals(df)
    sig = df[list(SIGNALS)].to_numpy()
    df["evidence"] = sig.max(axis=1)
    df["top_signal"] = np.array(list(SIGNALS))[sig.argmax(axis=1)]

    # hysteresis PER FAMILY: an episode only continues with the same kind of problem
    # (a busy day does not extend an outage), and one day that still deviates in the
    # same direction does not end it ("no recovery announced on one slightly better day")
    flagged = np.zeros(len(df), dtype=bool)
    fam_ev = np.zeros(len(df))
    fam_top = np.array([""] * len(df), dtype=object)
    for fam, (cols, same_dir) in families(df).items():
        ev_all = df[cols].max(axis=1).to_numpy()
        top_all = np.array(cols)[df[cols].to_numpy().argmax(axis=1)]
        for m, idx in df.groupby("merchant_id").indices.items():
            ev, sd = ev_all[idx], same_dir[idx]
            on = hysteresis(ev, sd, t_high, t_low, causal)
            hit = idx[on & (ev_all[idx] > fam_ev[idx])]
            fam_ev[hit] = ev_all[hit]
            fam_top[hit] = top_all[hit]
            flagged[idx[on]] = True
    df["is_anomaly"] = flagged.astype(int)
    # flagged day: evidence and type come from the family that flagged it
    use_fam = flagged & (fam_ev > 0)
    df.loc[use_fam, "top_signal"] = fam_top[use_fam]
    df.loc[use_fam, "evidence"] = fam_ev[use_fam]

    s_eff = np.where(df["is_anomaly"].eq(1), np.maximum(df["evidence"], t_high), np.minimum(df["evidence"], t_high - 1e-6))
    df["anomaly_score"] = np.round(1 / (1 + np.exp(-(s_eff - t_high) / SCORE_SCALE)), 4)
    return finalize(df)


def finalize(df: pd.DataFrame) -> pd.DataFrame:
    """From is_anomaly + anomaly_score (+ signals): episodes, types, impact, criticality,
    explanations. Shared by every model, so any model's alerts get the same explanation."""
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
    # one type per episode: the signal with the largest total evidence over the episode
    df["episode_type"] = ""
    ep = df[df["is_anomaly"].eq(1)]
    if len(ep):
        tot = ep.groupby("episode_id")[list(SIGNALS)].sum()
        df.loc[ep.index, "episode_type"] = ep["episode_id"].map(tot.idxmax(axis=1).map(SIGNALS))
    df = add_impact(df)
    df = add_explanations(df)
    return df


# --------------------------------------------------------------------------- #
# 3. business impact and criticality
# --------------------------------------------------------------------------- #
def add_impact(df: pd.DataFrame) -> pd.DataFrame:
    ticket = df["ref_amount_median"].fillna(df["ref_amount_median"].median())
    missing_tx = (df["expected_count"] - df["tx_count"]).clip(lower=0)
    extra_declined = (df["n_declined"] - df["ref_declined_rate"] * df["tx_count"]).clip(lower=0)
    expected_value = df["expected_count"] * ticket
    value_gap = (df["amount_accepted_sum"].fillna(0) - expected_value).abs()
    t = df["anomaly_type"]
    impact = np.select(
        [t.isin(["INTERRUPTION", "DROP_VOLUME", "PARTIAL_OUTAGE", "CHANNEL_DROP"]),
         t.isin(["SPIKE_DECLINED", "CHANNEL_DECLINED"]),
         t.eq("CHANNEL_OUTAGE"),
         t.isin(["ATYPICAL_SURGE", "SPIKE_AMOUNT", "AMOUNT_DROP", "CANCELLATION_SPIKE", "REFUND_SPIKE"])],
        [missing_tx * ticket, extra_declined * ticket,
         np.maximum(missing_tx, extra_declined) * ticket, value_gap], default=0.0)
    df["impact_dzd"] = np.where(df["is_anomaly"].eq(1), np.round(impact, 0), 0.0)
    df["revenue_at_risk"] = df["anomaly_type"].isin(LOSS_TYPES)

    # episode criticality (B1 Impact Matrix): base severity of the type, escalated when
    # payments are actually being lost (>= LOSS_ESCALATION DZD over the episode),
    # when it lasts >= 3 days, and always CRITICAL when several merchants are hit at once.
    order = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    df["criticality"] = ""
    for e, g in df[df["is_anomaly"].eq(1)].groupby("episode_id"):
        types = g["anomaly_type"].unique()
        level = max((BASE_SEVERITY.get(t, "LOW") for t in types), key=order.index)
        bump = 0
        if g.loc[g["revenue_at_risk"], "impact_dzd"].sum() >= LOSS_ESCALATION:
            bump += 1
        if len(g) >= 3:
            bump += 1
        level = order[min(3, order.index(level) + bump)]
        if g["sig_network"].max() >= T_HIGH:
            level = "CRITICAL"
        df.loc[g.index, "criticality"] = level
    return df


# --------------------------------------------------------------------------- #
# 4. plain-language explanations (B4 Explanation Standard)
#    rules: numbers from the data, the reference used, no jargon, never "fraud".
# --------------------------------------------------------------------------- #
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
        if r["surprise_low_count_3d"] > r["surprise_low_count"] + 0.5:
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
        return (f"typical payment {fmt_dzd(r['amount_median'])} vs {fmt_dzd(r['ref_amount_q50_tx'])} usually; "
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
    if s == "sig_network":
        c = r["network_channel"]
        return f"{CHANNEL_NAMES.get(c, c)} problems at {int(r['network_merchants'])} merchants on the same day"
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
            text += f"{r['holiday_name']} is a public holiday; this was judged against the whole network's activity that day. "
        text += f"A day like this would happen by chance {odds(r['evidence'])} for this merchant (compared with {reference})."
        expl.append(text)
        facts.append(" | ".join(parts))
        ref.append(reference)
    df["contributing_factors"] = facts
    df["reference_used"] = ref
    df["explanation"] = expl
    # B4 / spec 3.2: operational anomalies only - forbidden wording must never be produced
    text = (df["explanation"] + " " + df["contributing_factors"]).str.lower()
    bad = text.str.contains("|".join(FORBIDDEN_TERMS), regex=True)
    if bad.any():
        raise ValueError(f"forbidden wording in {int(bad.sum())} explanations")
    return df


# --------------------------------------------------------------------------- #
OUTPUT_COLS = ["merchant_id", "date", "merchant_category", "anomaly_score", "is_anomaly", "anomaly_type",
               "episode_id", "episode_type", "criticality", "impact_dzd", "evidence", "top_signal", "guard",
               "tx_count", "expected_count", "n_declined", "declined_rate", "ref_declined_rate",
               "amount_median", "ref_amount_q50_tx", "max_gap_hours", "network_channel", "network_merchants",
               "reference_source", "contributing_factors", "explanation"] + list(SIGNALS)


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
