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
from data.cleaning import clean
from data.daily_features import build_daily
from models.ensemble import OUTPUT_COLUMNS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", default=str(ROOT / "data" / "raw" / "X_train_transactions.csv"))
    ap.add_argument("--test", default=str(ROOT / "data" / "raw" / "X_test_transactions.csv"))
    ap.add_argument("--template", default=str(ROOT / "data" / "raw" / "y_pred_template.csv"))
    ap.add_argument("--model", default=str(ROOT / "models" / "saved" / "ensemble.joblib"))
    ap.add_argument("--out", default=str(ROOT / "outputs"))
    ap.add_argument("--submission", default=str(ROOT / "y_pred_anomalies.csv"))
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
    eps = pred[pred["is_anomaly"].eq(1)].groupby("episode_id").agg(
        merchant_id=("merchant_id", "first"), start=("date", "min"), end=("date", "max"), days=("date", "size"),
        type=("episode_type", "first"), criticality=("criticality", "first"),
        peak_score=("anomaly_score", "max"), impact_dzd=("impact_dzd", "sum")).reset_index()
    eps.to_csv(out / "episodes.csv", index=False)

    if has_template:
        tpl = pd.read_csv(a.template)[["merchant_id", "date"]]
        sub = tpl.merge(pred[["merchant_id", "date", "is_anomaly", "anomaly_score"]], on=["merchant_id", "date"], how="left")
        sub["is_anomaly"] = sub["is_anomaly"].fillna(0).astype(int)
        sub["anomaly_score"] = sub["anomaly_score"].fillna(0.0)
        sub.to_csv(a.submission, index=False)
        print(f"submission: {len(sub)} rows, {int(sub['is_anomaly'].sum())} flagged -> {a.submission}")
    print(f"{int(pred['is_anomaly'].sum())} anomalous merchant-days, {len(eps)} episodes -> {out}")


if __name__ == "__main__":
    main()
