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
from models.rules import rule_alerts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", default=str(ROOT / "data" / "raw" / "X_train_transactions.csv"))
    ap.add_argument("--test", default=str(ROOT / "data" / "raw" / "X_test_transactions.csv"))
    ap.add_argument("--template", default=str(ROOT / "data" / "raw" / "y_pred_template.csv"))
    ap.add_argument("--model", default=str(ROOT / "models" / "saved" / "ensemble.joblib"))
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
    daily = build_daily(pd.concat([tx_train, tx_new], ignore_index=True), a.template if has_template else None,
                        dispersion=phi)

    print("3/4 models ...", flush=True)
    pred = ens.predict(daily)
    new_days = set(tx_new["date"].astype(str)) | (set(pd.read_csv(a.template)["date"].astype(str)) if has_template else set())
    pred = pred[pred["date"].astype(str).isin(new_days)].reset_index(drop=True)

    print("4/4 output ...", flush=True)
    pred[[c for c in OUTPUT_COLUMNS if c in pred]].to_csv(out / "predictions.csv", index=False)
    flagged = pred[pred["is_anomaly"].eq(1)]
    eps = flagged.groupby("episode_id").agg(
        merchant_id=("merchant_id", "first"), start=("date", "min"), end=("date", "max"), days=("date", "size"),
        type=("episode_type", "first"), subtype=("anomaly_subtype", lambda s: s.mode().iloc[0]),
        criticality=("criticality", "first"), severity=("severity_score", "max"),
        recurrence=("recurrence", "last"), peak_score=("anomaly_score", "max"),
        impact_dzd=("impact_dzd", "sum")).reset_index()
    eps.to_csv(out / "episodes.csv", index=False)
    inc = flagged.groupby("incident_id").agg(
        start=("date", "min"), end=("date", "max"), merchants=("merchant_id", "nunique"), days=("date", "size"),
        type=("anomaly_type", lambda s: s.mode().iloc[0]), criticality=("incident_criticality", "first"),
        severity=("incident_severity", "max"), impact_dzd=("impact_dzd", "sum")).reset_index()
    order ={"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    inc = inc.assign(_c=inc["criticality"].map(order)).sort_values(["_c", "merchants", "severity", "impact_dzd"],
                                                                    ascending=[True, False, False, False])
    inc["rank"] = range(1, len(inc) + 1)
    inc.drop(columns="_c").to_csv(out / "incidents.csv", index=False)
    alerts, findings = rule_alerts(tx_new, history=tx_train)
    alerts.to_csv(out / "rule_alerts.csv", index=False)
    (out / "network_findings.json").write_text(json.dumps(findings, indent=2))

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
