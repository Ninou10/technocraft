"""Trap layer: every candidate alert is checked against the situations that look like anomalies but are not
(or that change how an anomaly must be read) before it becomes final.

Each trap has a name, a test on the merchant-day, and an effect:
  veto  - the alert is withdrawn (the reason is kept in `trap_veto`),
  note  - the alert stands and the operator is told what was checked (`trap_checks`).
The same function runs during model selection (CV) and in production, so the measured results include it.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LOW_SIGNALS = {"sig_interruption", "sig_drop", "sig_partial", "sig_channel_drop"}
RECOVERY_DAYS = 2
RECOVERY_MAX_EVIDENCE = 6.0
COMPLETE_DAY_LAST_HOUR = 20
RECENT_INCIDENT_DAYS = 28

TRAPS = {
    "holiday": "public holiday or network-wide quiet day: only the holiday-adjusted statistical test may raise an alert",
    "new_merchant": "fewer than 14 days of history: only the statistical test (with category peers) may raise an alert",
    "recovery": "surge in the 2 days after an interruption or drop: catch-up activity, not a new problem",
    "incomplete_day": "last day of the file ends early: low activity that day is not judged",
    "network_incident": "the same channel failed at several merchants that day (shared cause)",
    "recent_incident": "the usual level of this merchant still includes a recent incident",
    "data_quality": "records merged or incomplete on this day",
    "ml_only": "raised by the learned layers with weak statistical evidence",
}
# Sub-layers (where each trap is handled):
#   T1 data       - cleaning.py: exact / hidden / near duplicates, sign errors, missing fields; here: incomplete_day, data_quality
#   T2 reference  - daily_features.py + statistical.py: holiday and quiet-day factors per category, new-merchant peers,
#                   network incident extension; here: holiday, new_merchant, recent_incident
#   T3 decision   - here: ml_only (decision rule in ensemble.py), recovery, network_incident
#   T4 output     - statistical.py: forbidden wording stops the pipeline; no card data column; rules.py alerts never
#                   enter the submission
SUBLAYERS = {"T1 data": ["incomplete_day", "data_quality"],
             "T2 reference": ["holiday", "new_merchant", "recent_incident"],
             "T3 decision": ["ml_only", "recovery", "network_incident"]}


def _order(det: pd.DataFrame) -> np.ndarray:
    return np.lexsort((det["date"].astype(str).to_numpy(), det["merchant_id"].astype(str).to_numpy()))


def vetoes(det: pd.DataFrame, flags: np.ndarray, stat_flags: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (final flags, veto reason per row). Vetoes only touch alerts the statistical engine did not raise,
    except `recovery` and `incomplete_day`, which apply to every alert."""
    f = np.asarray(flags).astype(int).copy()
    reason = np.array([""] * len(det), dtype=object)
    ml_only = (f == 1) & (np.asarray(stat_flags) == 0)

    hol = det["is_holiday"].fillna(0).to_numpy().astype(int) == 1
    m = ml_only & hol
    f[m], reason[m] = 0, "holiday"
    young = det["history_days"].fillna(0).to_numpy() < 14
    m = ml_only & young & (f == 1)
    f[m], reason[m] = 0, "new_merchant"

    if "last_hour" in det:
        last_date = det["date"].astype(str).max()
        on_last = det["date"].astype(str).to_numpy() == last_date
        net_last = det.loc[on_last, "last_hour"].max()
        if pd.notna(net_last) and net_last < COMPLETE_DAY_LAST_HOUR:
            m = (f == 1) & on_last & det["top_signal"].isin(LOW_SIGNALS).to_numpy()
            f[m], reason[m] = 0, "incomplete_day"

    o = _order(det)
    mer = det["merchant_id"].astype(str).to_numpy()[o]
    dates = pd.to_datetime(det["date"]).to_numpy()[o]
    top = det["top_signal"].astype(str).to_numpy()[o]
    ev = det["evidence"].fillna(0).to_numpy()[o]
    fo = f[o]
    last_low = {}
    for i in range(len(o)):
        if fo[i] != 1:
            continue
        if top[i] in LOW_SIGNALS:
            last_low[mer[i]] = dates[i]
        elif top[i] == "sig_surge" and mer[i] in last_low and ev[i] < RECOVERY_MAX_EVIDENCE:
            if (dates[i] - last_low[mer[i]]) / np.timedelta64(1, "D") <= RECOVERY_DAYS:
                fo[i] = 0
                reason[o[i]] = "recovery"
    f[o] = fo
    return f, reason


def notes(det: pd.DataFrame, flags: np.ndarray, stat_flags: np.ndarray) -> np.ndarray:
    """Plain-language list of the traps checked on each flagged day (empty for normal days)."""
    out = np.array([""] * len(det), dtype=object)
    f = np.asarray(flags).astype(int)
    if not f.any():
        return out
    o = _order(det)
    mer = det["merchant_id"].astype(str).to_numpy()[o]
    dates = pd.to_datetime(det["date"]).to_numpy()[o]
    fo = f[o]
    recent = np.array([""] * len(o), dtype=object)
    last_flag = {}
    for i in range(len(o)):
        prev = last_flag.get(mer[i])
        if fo[i] == 1:
            if prev is not None:
                gap = (dates[i] - prev) / np.timedelta64(1, "D")
                if 1 < gap <= RECENT_INCIDENT_DAYS:
                    recent[i] = pd.Timestamp(prev).strftime("%d %b")
            last_flag[mer[i]] = dates[i]
    recent_by_row = np.array([""] * len(det), dtype=object)
    recent_by_row[o] = recent

    for i in np.flatnonzero(f == 1):
        r = det.iloc[i]
        parts = []
        if r.get("is_holiday", 0) == 1:
            factor = r.get("day_factor_used", np.nan)
            share = f" ({factor * 100:.0f}% of a usual day for its category)" if pd.notna(factor) else ""
            parts.append(f"holiday checked: judged against its category that day{share}")
        if r.get("history_days", 99) < 14:
            parts.append("new merchant checked: compared with similar merchants")
        if r.get("network_member", "") in ("hit", "reached") and r.get("network_merchants", 0) > 0:
            parts.append(f"shared cause: the same channel failed at {int(r['network_merchants'])} merchants that day")
        if recent_by_row[i]:
            parts.append(f"usual level still includes the incident of {recent_by_row[i]}")
        dq = []
        if r.get("n_double", 0) > 0:
            dq.append(f"{int(r['n_double'])} payment(s) recorded twice counted once")
        if r.get("n_amount_missing", 0) > 0:
            dq.append(f"{int(r['n_amount_missing'])} payment(s) without a valid amount")
        if dq:
            parts.append("data checked: " + ", ".join(dq))
        if stat_flags[i] == 0:
            parts.append("raised by the learned layers; the statistical test alone is weaker")
        out[i] = "; ".join(parts)
    return out
