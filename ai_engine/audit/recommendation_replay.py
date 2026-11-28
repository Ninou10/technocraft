"""Replay of the recommendations (E3) on the real labelled anomalies: does the logic act right, and does its
recovery status agree with the labels? Fits nothing: every number of the recommendation logic is used as it is.

For each of the 7 real labelled episodes (y_train_labels.csv; all in the held-out window 14-24 Oct, scored by the
saved model, which was fit on 1 Sep - 2 Oct only), the engine's flags are replayed day by day as if the data arrived
one day at a time (the flags are causal: check 1 of tests/run_checks.py). Each day the platform's recommendation is
rebuilt from the data known that day, and compared with the labels:
  * first alert: day, owner, action, level, deadlines
  * premature all-clear: RECOVERING / RESOLVED while the labels still say anomalous
  * days from the labelled end to RESOLVED (the test file supplies the days after 24 Oct)

    python audit/recommendation_replay.py      -> audit/recommendation_replay.json + printed table
"""
import json
import sys
from pathlib import Path

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parent / "platform" / "backend")]

from data.cleaning import clean  # noqa: E402
from data.daily_features import build_daily  # noqa: E402
from models.statistical import TYPE_LABEL  # noqa: E402
from run import score_priority  # noqa: E402
from app import recommend as rec  # noqa: E402

DAY_FIELDS = ("date", "is_anomaly", "tx_count", "expected_count", "declined_rate", "ref_declined_rate", "is_holiday",
              "reference_source")
AFTER = 6   # days replayed after the labelled end


def label_episodes(labels: pd.DataFrame) -> pd.DataFrame:
    a = labels[labels["is_anomaly"] == 1].sort_values(["merchant_id", "date"]).copy()
    d = pd.to_datetime(a["date"])
    a["ep"] = (d.groupby(a["merchant_id"]).diff().dt.days.ne(1)).cumsum()
    return a.groupby("ep").agg(merchant_id=("merchant_id", "first"), start=("date", "min"), end=("date", "max"),
                               days=("date", "size"), type=("anomaly_type", "first")).reset_index(drop=True)


def score_all() -> pd.DataFrame:
    raw = ROOT / "data" / "raw"
    tx_train, _ = clean(pd.read_csv(raw / "X_train_transactions.csv"))
    tx_test, _ = clean(pd.read_csv(raw / "X_test_transactions.csv"))
    ens = joblib.load(ROOT / "models" / "saved" / "ensemble.joblib")
    daily = build_daily(pd.concat([tx_train, tx_test], ignore_index=True), None, dispersion=getattr(ens, "dispersion", 1.0))
    return score_priority(ens.predict(daily), ROOT / "models" / "saved" / "priority.joblib")


def item_as_of(g: pd.DataFrame, day: str) -> dict | None:
    """The merchant's queue item as the platform would show it on `day`: its latest episode up to that day."""
    seen = g[(g["date"] <= day) & (g["is_anomaly"] == 1)]
    if seen.empty:
        return None
    ep = seen["episode_id"].iloc[-1]
    e = seen[seen["episode_id"] == ep]
    peak = e.loc[e["severity_score"].idxmax()]
    return {"id": ep, "start_date": e["date"].min(), "end_date": e["date"].max(), "merchants": 1, "days": len(e),
            "anomaly_type": peak["anomaly_type"], "criticality": peak["criticality"],
            "severity": float(peak["severity_score"]), "impact_dzd": float(e["impact_dzd"].fillna(0).sum()),
            "root_cause": "", "merchant_ids": [g["merchant_id"].iloc[0]], "network_channel": ""}


def replay(pred: pd.DataFrame, ep: pd.Series) -> dict:
    g = pred[pred["merchant_id"] == ep["merchant_id"]].sort_values("date")
    days = pd.date_range(pd.Timestamp(ep["start"]) - pd.Timedelta(days=1),
                         pd.Timestamp(ep["end"]) + pd.Timedelta(days=AFTER)).strftime("%Y-%m-%d")
    rows, first, premature, resolved_on = [], None, [], None
    for day in days:
        item = item_as_of(g, day)
        if item is None:
            rows.append({"day": day, "status": "-"}); continue
        known = [{f: (None if pd.isna(r[f]) else r[f]) for f in DAY_FIELDS} for _, r in g[g["date"] <= day].iterrows()]
        r = rec.recommend(item, days_by_merchant={ep["merchant_id"]: known}, data_end=day,
                          type_label=TYPE_LABEL.get(item["anomaly_type"], item["anomaly_type"]))
        rows.append({"day": day, "status": r["status"], "level": r["level"], "action_id": r["action_id"]})
        if first is None and item["end_date"] >= ep["start"]:
            first = {"day": day, "lag_days": (pd.Timestamp(day) - pd.Timestamp(ep["start"])).days,
                     "engine_type": item["anomaly_type"], "level": r["level"], "owner": r["owner"],
                     "action_id": r["action_id"], "action": r["action"], "ack_minutes": r["ack_minutes"],
                     "act_minutes": r["act_minutes"], "verify_first": r["verify_first"]}
        if first is not None and day <= ep["end"] and r["status"] in ("RECOVERING", "RESOLVED"):
            premature.append(day)
        if first is not None and day > ep["end"] and r["status"] == "RESOLVED" and resolved_on is None:
            resolved_on = day
    return {"merchant_id": ep["merchant_id"], "label_type": ep["type"], "label_start": ep["start"],
            "label_end": ep["end"], "label_days": int(ep["days"]), "detected": first is not None, "first_alert": first,
            "premature_all_clear_days": premature,
            "resolved_on": resolved_on,
            "days_from_end_to_resolved": None if resolved_on is None else
            (pd.Timestamp(resolved_on) - pd.Timestamp(ep["end"])).days,
            "timeline": rows}


def main():
    labels = pd.read_csv(ROOT / "data" / "raw" / "y_train_labels.csv")
    eps = label_episodes(labels)
    pred = score_all()
    out = [replay(pred, e) for _, e in eps.iterrows()]
    det = [o for o in out if o["detected"]]
    summary = {
        "real_episodes": len(out), "detected": len(det),
        "premature_all_clear_episodes": sum(bool(o["premature_all_clear_days"]) for o in det),
        "resolved_within_replay": sum(o["resolved_on"] is not None for o in det),
        "days_end_to_resolved": [o["days_from_end_to_resolved"] for o in det],
        "first_alert_lag_days": [o["first_alert"]["lag_days"] for o in det],
        "note": "n = 7 real episodes: a check of the logic, not a measured rate. Nothing was fitted on them.",
    }
    (ROOT / "audit" / "recommendation_replay.json").write_text(json.dumps({"summary": summary, "episodes": out},
                                                                          indent=1, default=str), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    for o in out:
        f = o["first_alert"] or {}
        print(f"{o['merchant_id']} {o['label_type']:<15} {o['label_start']}..{o['label_end']} | first alert "
              f"{f.get('day', '-')} (+{f.get('lag_days', '-')}d) {f.get('level', '-'):<8} {f.get('owner', '-'):<18} "
              f"{f.get('action_id', '-')} | premature {len(o['premature_all_clear_days'])} | resolved "
              f"{o['resolved_on'] or '-'} (+{o['days_from_end_to_resolved']}d)")


if __name__ == "__main__":
    main()
