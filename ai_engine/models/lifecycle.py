"""Merchant life cycle watch: N3 NEW_MERCHANT_PROFILE (start of life) and N11 CHURN_RISK (end of life).

Info only: computed per merchant on the scored merchant-days, never sets is_anomaly, never in the submission. These are
trends over weeks, not "today is abnormal": the dedicated day-level slow-decline detectors were rejected on CV twice
(D-22, D-35). The cut-offs below are business choices written down here, not fitted to any data (no labels exist).

    CHURN_RISK   the last 14 days vs the 28 days before them (payments per day), and whether the last 7 days are lower
                 than the 7 before (still falling):
                   STOPPED   no payment for >= 7 days although the merchant used to be active
                   AT_RISK   <= 50% of its earlier level and still falling
                   WATCH     <= 75% of its earlier level and still falling
                 with the value lost per day (DZD) at its usual ticket.
    NEW_MERCHANT_PROFILE  a merchant with < 14 days of history whose typical payment is >= 3x or <= 1/3 its category's,
                 or whose channel mix differs from its category's by >= 50% (half of its payments on other channels).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RECENT_DAYS, BASE_DAYS, HALF = 14, 28, 7
MIN_BASE_ACTIVE_DAYS = 14          # enough earlier history to speak of a "usual level"
MIN_BASE_RATE = 1.0                # payments per day before: a merchant that was really active
STOPPED_DAYS = 7
AT_RISK_RATIO, WATCH_RATIO = 0.50, 0.75
NEW_DAYS = 14
PROFILE_FAR_RATIO = 3.0
CHANNEL_FAR = 0.5
CHANNEL_KEYS = ("ecom", "pos", "app", "nfc")


def _churn(g: pd.DataFrame) -> dict:
    g = g.sort_values("date")
    tx = g["tx_count"].fillna(0).to_numpy(dtype=float)
    if len(tx) < RECENT_DAYS + MIN_BASE_ACTIVE_DAYS:
        return {}
    recent, base = tx[-RECENT_DAYS:], tx[-(RECENT_DAYS + BASE_DAYS):-RECENT_DAYS]
    base_rate = base.mean()
    if (base > 0).sum() < MIN_BASE_ACTIVE_DAYS or base_rate < MIN_BASE_RATE:
        return {}
    ratio = recent.mean() / base_rate
    falling = recent[-HALF:].mean() < recent[:HALF].mean()
    silent = int(np.argmax(tx[::-1] > 0)) if (tx > 0).any() else len(tx)
    ticket = g["ref_amount_median"].dropna()
    ticket = float(ticket.iloc[-1]) if len(ticket) else 0.0
    status = ("STOPPED" if silent >= STOPPED_DAYS else "AT_RISK" if ratio <= AT_RISK_RATIO and falling
              else "WATCH" if ratio <= WATCH_RATIO and falling else "")
    if not status:
        return {}
    lost = max(base_rate - recent.mean(), 0.0) * ticket
    text = (f"no payment for {silent} days (usually about {base_rate:.0f} a day)" if status == "STOPPED" else
            f"last {RECENT_DAYS} days at {ratio:.0%} of its earlier level ({recent.mean():.1f} vs {base_rate:.1f} "
            f"payments a day) and still falling")
    return {"lifecycle": "CHURN_RISK", "lifecycle_status": status, "lifecycle_detail": text + f"; about "
            f"{lost:,.0f} DZD of payments a day less".replace(",", " "), "churn_ratio": round(float(ratio), 3),
            "value_lost_per_day": round(lost, 0)}


def merchant_watch(pred: pd.DataFrame) -> pd.DataFrame:
    """One row per merchant on the watch list: lifecycle (CHURN_RISK / NEW_MERCHANT_PROFILE), status, detail."""
    cols = ["merchant_id", "lifecycle", "lifecycle_status", "lifecycle_detail", "churn_ratio", "value_lost_per_day"]
    rows = []
    first = pred[pred["tx_count"].fillna(0) > 0].groupby("merchant_id")["date"].min()
    last_date = pred["date"].max()
    young = set(first[pd.to_datetime(first) > pd.Timestamp(last_date) - pd.Timedelta(days=NEW_DAYS)].index)
    est = pred[~pred["merchant_id"].isin(young) & (pred["tx_count"].fillna(0) > 0)]
    cat_amount = est.groupby("merchant_category")["amount_median"].median()
    ch_cols = [f"ch_{c}_n" for c in CHANNEL_KEYS if f"ch_{c}_n" in pred]
    cat_mix = est.groupby("merchant_category")[ch_cols].sum()
    cat_mix = cat_mix.div(cat_mix.sum(axis=1).replace(0, np.nan), axis=0)
    for m, g in pred.groupby("merchant_id"):
        r = _churn(g)
        if not r and m in young and len(ch_cols):
            cat = g["merchant_category"].iloc[0]
            active = g[g["tx_count"].fillna(0) > 0]
            amount, ref = active["amount_median"].median(), cat_amount.get(cat, np.nan)
            mix = active[ch_cols].sum()
            mix = mix / mix.sum() if mix.sum() else mix
            dist = float(0.5 * (mix - cat_mix.loc[cat]).abs().sum()) if cat in cat_mix.index else 0.0
            ratio = amount / ref if ref and ref > 0 and amount == amount else 1.0
            if ratio >= PROFILE_FAR_RATIO or ratio <= 1 / PROFILE_FAR_RATIO or dist >= CHANNEL_FAR:
                parts = []
                if ratio >= PROFILE_FAR_RATIO or ratio <= 1 / PROFILE_FAR_RATIO:
                    parts.append(f"typical payment {amount:,.0f} DZD vs {ref:,.0f} DZD in {cat} (x{ratio:.1f})"
                                 .replace(",", " "))
                if dist >= CHANNEL_FAR:
                    parts.append(f"channel mix {dist:.0%} different from {cat}")
                r = {"lifecycle": "NEW_MERCHANT_PROFILE", "lifecycle_status": "NEW",
                     "lifecycle_detail": "new merchant: " + "; ".join(parts), "churn_ratio": np.nan,
                     "value_lost_per_day": 0.0}
        if r:
            rows.append({"merchant_id": m, **r})
    return pd.DataFrame(rows, columns=cols)
