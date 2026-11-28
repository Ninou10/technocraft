"""Learn the priority score (models/priority.py) for the saved detection model, without touching detection.

    python train_priority.py      # -> models/saved/priority.joblib, outputs/priority.json

Uses the same cleaned / injected / daily tables and the same 60/20/20 windows as train.py. Weights are learned on the
train split, t1 on the CV split, t2-t4 from train + CV anomalies. Test rows are only used for the report.
models/saved/ensemble.joblib is read, never written.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import train  # noqa: E402
from models.priority import PriorityScorer, add_parameters  # noqa: E402
from models.statistical import StatisticalModel  # noqa: E402

LEVELS = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


def priority_rows(data: dict, ens) -> pd.DataFrame:
    """Labelled merchant-days (real + injected, each in its own window) with the detection output and parameters.
    Parameters are computed on the full daily tables first, so durations and recurrences see the whole history."""
    phi = getattr(ens, "dispersion", 1.0)
    real, aug = train.daily_tables(data, phi)
    stat = StatisticalModel(t_high=ens.t_high, dispersion=phi)
    return train.labelled_rows(add_parameters(stat.predict(real)), add_parameters(stat.predict(aug)), data["windows"])


def evaluate(scorer: PriorityScorer, ens, rows: pd.DataFrame) -> dict:
    """Report only: each split's days scored as the detector flags them; level mix and reasons."""
    out = {}
    for split in ("train", "cv", "test"):
        d = rows[rows["split"] == split].reset_index(drop=True)
        if d.empty:
            continue
        flags = ens.flags(d, ens.score(d))
        scored = scorer.apply(d.assign(is_anomaly=flags))
        fl = scored["is_anomaly"].eq(1)
        out[split] = {"days": len(d), "labelled_anomalies": int(d["is_anomaly_true"].fillna(0).sum()),
                      "flagged_days": int(fl.sum()),
                      "levels_of_flagged_days": scored.loc[fl, "criticality"].value_counts()
                      .reindex(LEVELS, fill_value=0).to_dict(),
                      "reasons": scored.loc[fl, "priority_reason"].value_counts().to_dict()}
    return out


def fit_and_save(data: dict, ens, saved: Path = train.SAVED, out_dir: Path = train.OUT) -> tuple[PriorityScorer, dict]:
    rows = priority_rows(data, ens)
    scorer = PriorityScorer().fit(rows)
    report = {**scorer.report, "evaluation": evaluate(scorer, ens, rows)}
    saved.mkdir(parents=True, exist_ok=True)
    joblib.dump(scorer, saved / "priority.joblib")
    (out_dir / "priority.json").write_text(json.dumps(report, indent=2, default=str))
    return scorer, report


def main():
    data = train.prepare(False)
    ens = joblib.load(train.SAVED / "ensemble.joblib")
    _, report = fit_and_save(data, ens)
    print("per-type thresholds t1 t2 t3 t4 (x scale) and model used:")
    for t, v in report["types"].items():
        print(f"  {t:20s} {v['base_level']:6s} {v['model']:20s} {v['thresholds']}{'  -> always 100' if v['always_100'] else ''}")
    print("weights:")
    for k, v in report["models"].items():
        print(f"  {k:20s} {v['weights']}")
        print(f"  {'':20s} t1 {v['t1']}  CV F1 {v['cv_f1_at_t1']}  (train/CV anomalies {v['train_anomalies']}/{v['cv_anomalies']})")
    for s, e in report["evaluation"].items():
        print(f"  {s:5s} levels of flagged days {e['levels_of_flagged_days']}  reasons {e['reasons']}")
    print("saved: models/saved/priority.joblib, outputs/priority.json")


if __name__ == "__main__":
    main()
