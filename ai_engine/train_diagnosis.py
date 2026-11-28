"""Train the diagnosis model (models/diagnosis.py) and measure it.

Labels = the mechanism of each injected episode (outputs/work/augmented_v2/injection_log.csv), on its days of the
augmented daily table; injected ordinary variations (BENIGN, labelled normal) give the "normal variation" cause.
Fit on the train + cv episodes, measured on the test episodes (never seen), then checked on the real labelled
anomaly days (never used for fitting). The saved model is the measured one.

    python train_diagnosis.py   -> models/saved/diagnosis.joblib, outputs/diagnosis_eval.json
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from models.diagnosis import CAUSE_OF, DiagnosisModel

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "outputs" / "work"
REAL_TYPE_CAUSE = {"DROP_VOLUME": "partial_loss", "INTERRUPTION": "merchant_offline", "SPIKE_DECLINED": "acceptance_problem",
                   "SPIKE_AMOUNT": "amount_shift", "ATYPICAL_SURGE": "abnormal_surge"}


def labelled_days() -> pd.DataFrame:
    log = pd.read_csv(WORK / "augmented_v2" / "injection_log.csv")
    aug = pd.read_csv(WORK / "daily_train_augmented_phi1p010.csv")
    rows = []
    for _, e in log.iterrows():
        days = aug[(aug["merchant_id"] == e["merchant_id"]) & aug["date"].between(e["start"], e["end"])].copy()
        if e["type"] != "BENIGN":
            days = days[days["is_anomaly"] == 1]
        if days.empty:
            continue
        days["cause"], days["split"], days["episode"] = CAUSE_OF[e["type"]], e["split"], e["episode_id"]
        rows.append(days)
    return pd.concat(rows, ignore_index=True)


def scores(model: DiagnosisModel, df: pd.DataFrame) -> dict:
    p = model.proba(df)
    order = np.argsort(-p, axis=1)
    cls = np.array(model.classes_)
    top1 = cls[order[:, 0]] == df["cause"].to_numpy()
    top2 = top1 | (cls[order[:, 1]] == df["cause"].to_numpy())
    per = {c: round(float(top1[df["cause"].to_numpy() == c].mean()), 3) for c in sorted(df["cause"].unique())}
    conf = p.max(axis=1)
    return {"days": int(len(df)), "top1": round(float(top1.mean()), 3), "top2": round(float(top2.mean()), 3),
            "recall_by_cause": per,
            "top1_when_confidence_over_0.6": round(float(top1[conf > 0.6].mean()), 3) if (conf > 0.6).any() else None,
            "share_confidence_over_0.6": round(float((conf > 0.6).mean()), 3)}


def main():
    data = labelled_days()
    fit_part = data[data["split"].isin(["train", "cv"])]
    test_part = data[data["split"] == "test"]
    model = DiagnosisModel().fit(fit_part, fit_part["cause"])

    real = pd.read_csv(WORK / "daily_train_phi1p010.csv")
    real = real[real["anomaly_type"].isin(REAL_TYPE_CAUSE)].copy()
    real["cause"] = real["anomaly_type"].map(REAL_TYPE_CAUSE)

    ev = {"fit_on": {"episodes": int(fit_part["episode"].nunique()), "days": int(len(fit_part))},
          "injected_test": scores(model, test_part), "real_labelled_days": scores(model, real),
          "causes": model.classes_,
          "note": "Injected test = episodes never seen in fitting, but made by our own injection script. Real labelled "
                  "days: only 5 types exist in the labels, the real cause behind them is not labelled (type -> cause)."}
    (ROOT / "outputs" / "diagnosis_eval.json").write_text(json.dumps(ev, indent=1), encoding="utf-8")
    joblib.dump(model, ROOT / "models" / "saved" / "diagnosis.joblib")
    print(json.dumps({k: ev[k] for k in ("fit_on", "injected_test", "real_labelled_days")}, indent=1))


if __name__ == "__main__":
    main()
