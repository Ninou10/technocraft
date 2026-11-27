"""
Predict with the model selected on CV (models/selected_model.json, written by experiment.py).

    python pipeline/predict.py --features artifacts/features_test.csv --out artifacts/predictions_test.csv \
        --template Data/y_pred_template.csv --submission y_pred_anomalies.csv

Whatever the model, the statistical signals provide the explanation of each alert.
Without a selection file, the statistical engine with its default threshold is used.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.detect import OUTPUT_COLS, T_HIGH, detect, finalize  # noqa: E402

STAT = "Statistical engine (ours)"


def load_bundle(name: str) -> dict:
    return joblib.load(ROOT / "models" / f"{name.lower().replace(' ', '_')}.joblib")


def ml_score(df: pd.DataFrame, bundle: dict) -> np.ndarray:
    X = df[bundle["features"]].fillna(0).to_numpy()
    est = bundle["estimator"]
    if bundle.get("iso_range"):
        lo, hi = bundle["iso_range"]
        return np.clip((-est.score_samples(X) - lo) / (hi - lo + 1e-9), 0, 1)
    return est.predict_proba(X)[:, 1]


def predict(feats: pd.DataFrame, selected: dict) -> pd.DataFrame:
    name = selected["name"]
    pred = detect(feats, t_high=selected.get("t_high", T_HIGH))
    if name == STAT:
        return pred
    if name.startswith("Hybrid"):
        score = (pred["anomaly_score"].to_numpy() + ml_score(pred, load_bundle("LightGBM"))) / 2
    else:
        score = ml_score(pred, load_bundle(name))
    pred["anomaly_score"] = np.round(score, 4)
    pred["is_anomaly"] = (score >= selected["threshold"]).astype(int)
    return finalize(pred)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--template")
    ap.add_argument("--submission")
    a = ap.parse_args()

    sel_file = ROOT / "models" / "selected_model.json"
    selected = json.loads(sel_file.read_text()) if sel_file.exists() else {"name": STAT, "t_high": T_HIGH}
    print(f"model: {selected['name']} (selected on CV)")
    pred = predict(pd.read_csv(a.features), selected)

    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    pred[[c for c in OUTPUT_COLS if c in pred]].to_csv(out, index=False)
    eps = pred[pred["is_anomaly"].eq(1)].groupby("episode_id").agg(
        merchant_id=("merchant_id", "first"), start=("date", "min"), end=("date", "max"),
        days=("date", "size"), type=("episode_type", "first"), criticality=("criticality", "first"),
        peak_score=("anomaly_score", "max"), impact_dzd=("impact_dzd", "sum")).reset_index()
    eps.to_csv(out.with_name(out.stem + "_episodes.csv"), index=False)
    print(f"{len(pred):,} merchant-days | {int(pred['is_anomaly'].sum())} anomalous days | {len(eps)} episodes -> {out}")

    if a.template and a.submission:
        tpl = pd.read_csv(a.template)[["merchant_id", "date"]]
        sub = tpl.merge(pred[["merchant_id", "date", "is_anomaly", "anomaly_score"]], on=["merchant_id", "date"], how="left")
        missing = int(sub["is_anomaly"].isna().sum())
        sub["is_anomaly"] = sub["is_anomaly"].fillna(0).astype(int)
        sub["anomaly_score"] = sub["anomaly_score"].fillna(0.0)
        sub.to_csv(a.submission, index=False)
        print(f"submission: {len(sub)} rows ({missing} rows had no features -> 0) -> {a.submission}")


if __name__ == "__main__":
    main()
