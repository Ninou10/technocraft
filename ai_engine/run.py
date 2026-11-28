"""Score new transactions with the saved model.

    python run.py --test data/raw/X_test_transactions.csv --template data/raw/y_pred_template.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import json

from data.cleaning import clean
from data.daily_features import build_daily
from models.ensemble import OUTPUT_COLUMNS
from models.catalog import catalog_of, rule_catalog
from models.lifecycle import merchant_watch
from models.priority import level_of, rank_items, rule_anomalies
from models.rules import rule_alerts
from clustering import cluster_anomalies


def score_priority(pred: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Priority score (models/priority.py) on the detection output: flags unchanged. Without priority.joblib the
    previous hand-set severity is kept and a message says how to learn the score."""
    if not path.exists():
        print(f"    no {path.name}: severity from the previous hand-set rules (learn the score: python train_priority.py)")
        return pred
    return joblib.load(path).apply(pred)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", default=str(ROOT / "data" / "raw" / "X_train_transactions.csv"))
    ap.add_argument("--test", default=str(ROOT / "data" / "raw" / "X_test_transactions.csv"))
    ap.add_argument("--template", default=str(ROOT / "data" / "raw" / "y_pred_template.csv"))
    ap.add_argument("--model", default=str(ROOT / "models" / "saved" / "ensemble.joblib"))
    ap.add_argument("--priority", default=str(ROOT / "models" / "saved" / "priority.joblib"))
    ap.add_argument("--out", default=str(ROOT / "outputs"))
    ap.add_argument("--submission", default=str(ROOT / "y_pred_anomalies.csv"))
    ap.add_argument("--apply-contactless-rule", action="store_true",
                    help="also flag every merchant-day with an accepted Contactless / NFC payment above the cap "
                         "(team rule; on the labelled period it gives 189 false days for 12 true ones)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    print("1/4 cleaning ...", flush=True)
    tx_train, _ = clean(pd.read_csv(a.train))
    tx_new, rep = clean(pd.read_csv(a.test))
    print(f"    new transactions: {rep['rows_in']:,} in -> {rep['rows_out']:,} clean")

    try:
        ens = joblib.load(a.model)
    except Exception as e:
        sys.exit(f"Cannot load {a.model} ({type(e).__name__}: {e}).\n"
                 "Install the exact versions in requirements.txt, or retrain in this environment: python train.py --force")
    phi = getattr(ens, "dispersion", 1.0)
    print(f"2/4 daily aggregation (count dispersion {phi}) ...", flush=True)
    has_template = Path(a.template).exists()
    # history of the monitored merchants only, before the new period: other merchants' history would continue as
    # days with zero payments up to the end of the new file and distort category peers and network day factors
    monitored = set(tx_new["merchant_id"]) | (set(pd.read_csv(a.template)["merchant_id"]) if has_template else set())
    tx_hist = tx_train[(tx_train["date"] < tx_new["date"].min()) & tx_train["merchant_id"].isin(monitored)]
    daily = build_daily(pd.concat([tx_hist, tx_new], ignore_index=True), a.template if has_template else None,
                        dispersion=phi)

    print("3/4 models ...", flush=True)
    pred = ens.predict(daily)                      # detection: is_anomaly, anomaly_score (the submission)
    pred = score_priority(pred, Path(a.priority))  # AFTER detection: priority 0-100 + criticality, flags unchanged
    new_days = set(tx_new["date"].astype(str)) | (set(pd.read_csv(a.template)["date"].astype(str)) if has_template else set())
    watch = merchant_watch(pred)                   # N3 / N11 life cycle watch list (info only)
    pred = pred[pred["date"].astype(str).isin(new_days)].reset_index(drop=True)

    print("4/4 output ...", flush=True)
    pred[[c for c in OUTPUT_COLUMNS if c in pred]].to_csv(out / "predictions.csv", index=False)
    flagged = pred[pred["is_anomaly"].eq(1)]
    eps = flagged.groupby("episode_id").agg(
        merchant_id=("merchant_id", "first"), start=("date", "min"), end=("date", "max"), days=("date", "size"),
        type=("episode_type", "first"), subtype=("anomaly_subtype", lambda s: s.mode().iloc[0]),
        severity=("severity_score", "max"),
        recurrence=("recurrence", "last"), peak_score=("anomaly_score", "max"),
        impact_dzd=("impact_dzd", "sum")).reset_index()
    eps["criticality"] = level_of(eps["severity"])      # an episode's level = its most urgent day's
    eps["catalog_id"], eps["catalog_type"] = zip(*[catalog_of(t, s) for t, s in zip(eps["type"], eps["subtype"])])         if len(eps) else ([], [])
    eps["priority_rank"] = eps["episode_id"].map(rank_items(eps, "episode_id", "severity", "impact_dzd", "end"))
    eps.sort_values("priority_rank").to_csv(out / "episodes.csv", index=False)
    inc = flagged.groupby("incident_id").agg(
        start=("date", "min"), end=("date", "max"), merchants=("merchant_id", "nunique"), days=("date", "size"),
        type=("anomaly_type", lambda s: s.mode().iloc[0]), criticality=("incident_criticality", "first"),
        severity=("incident_severity", "max"), impact_dzd=("impact_dzd", "sum")).reset_index()
    alerts, findings = rule_alerts(tx_new, history=tx_train)
    alerts["catalog_id"], alerts["catalog_type"] = rule_catalog(alerts["rule"])
    alerts.to_csv(out / "rule_alerts.csv", index=False)
    watch.to_csv(out / "merchant_watch.csv", index=False)
    # rule anomalies (contactless cap, food limit) on days the detector did not flag: their own items in the queue
    ra = rule_anomalies(alerts, pred)
    if len(ra):
        inc = pd.concat([inc, pd.DataFrame({
            "incident_id": "RULE-" + ra["rule"].str.split("_").str[0] + "-" + ra["merchant_id"] + "-"
                           + ra["date"].astype(str).str.replace("-", ""),
            "start": ra["date"], "end": ra["date"], "merchants": 1, "days": 1, "type": ra["anomaly_type"],
            "criticality": ra["criticality"], "severity": ra["severity_score"], "impact_dzd": ra["over_amount"]})],
            ignore_index=True)
    inc["catalog_id"] = inc["type"].map(lambda t: catalog_of(t)[0])
    inc["rank"] = inc["incident_id"].map(rank_items(inc, "incident_id", "severity", "impact_dzd", "end", "merchants"))  # the queue
    inc.sort_values("rank").to_csv(out / "incidents.csv", index=False)
    (out / "network_findings.json").write_text(json.dumps(findings, indent=2))
    # AFTER detection: group the detected anomalies that share a pattern (clustering/); the submission is unchanged
    cl = cluster_anomalies(pred)
    (out / "clusters.json").write_text(json.dumps({"summary": cl["summary"], "clusters": cl["clusters"]}, indent=2, default=str))
    print(f"    {cl['summary']['clusters']} cluster(s) of anomalies with a shared pattern, "
          f"{cl['summary']['single']} merchant-specific anomalies")

    if has_template:
        tpl = pd.read_csv(a.template)[["merchant_id", "date"]]
        sub = tpl.merge(pred[["merchant_id", "date", "is_anomaly", "anomaly_score"]], on=["merchant_id", "date"], how="left")
        sub["is_anomaly"] = sub["is_anomaly"].fillna(0).astype(int)
        sub["anomaly_score"] = sub["anomaly_score"].fillna(0.0)
        if a.apply_contactless_rule:
            cap = alerts[alerts["rule"] == "CONTACTLESS_CAP"][["merchant_id", "date"]].assign(_cap=1)
            sub = sub.merge(cap, on=["merchant_id", "date"], how="left")
            hit = sub["_cap"].eq(1)
            sub.loc[hit, "is_anomaly"] = 1
            sub.loc[hit, "anomaly_score"] = sub.loc[hit, "anomaly_score"].clip(lower=0.5)
            sub = sub.drop(columns="_cap")
            print(f"contactless rule applied: {int(hit.sum())} merchant-days with an accepted payment above the cap")
        sub.to_csv(a.submission, index=False)
        print(f"submission: {len(sub)} rows, {int(sub['is_anomaly'].sum())} flagged -> {a.submission}")
    print(f"{int(pred['is_anomaly'].sum())} anomalous merchant-days, {len(eps)} episodes -> {out}")


if __name__ == "__main__":
    main()
