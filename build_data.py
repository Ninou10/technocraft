"""
One command: raw official files -> cleaned data -> split-aware augmentation -> features ->
model comparison (60/20/20, no leakage) -> official submission with the CV-selected model.

    python build_data.py

  1  clean      train + official test (same rules)            -> artifacts/X_*_clean.csv
  2  split      chronological 60/20/20 windows                 (pipeline/splits.py)
  3  inject     anomalies generated INSIDE each window         -> augmented/
  4  validate   cleaning + injection rules                     (stops on any failure)
  5  features   real / augmented / official (causal: past days only)
  6  experiment 7 models: fit on train, tune on cv, report on test -> reports/model_comparison.md
  7  submit     CV-selected model on Data/X_test_transactions.csv   -> y_pred_anomalies.csv

Deterministic: same inputs + same seed -> same outputs.
"""
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from pipeline.splits import split_windows, windows_arg  # noqa: E402

SEED = "42"
WINDOWS = windows_arg(split_windows(pd.read_csv(ROOT / "Data/y_train_labels.csv")["date"]))

STEPS = [
    ("1/7 clean train", ["pipeline/clean.py", "--input", "Data/X_train_transactions.csv", "--output", "artifacts/X_train_clean.csv"]),
    ("1/7 clean official test", ["pipeline/clean.py", "--input", "Data/X_test_transactions.csv", "--output", "artifacts/X_test_clean.csv"]),
    ("2/7 split", ["pipeline/splits.py"]),
    ("3/7 inject anomalies per window", ["augmentation/inject_anomalies.py", "--tx", "artifacts/X_train_clean.csv",
                                        "--labels", "Data/y_train_labels.csv", "--out", "augmented",
                                        "--per-type", "6", "--systemic-events", "2", "--seed", SEED,
                                        "--windows", WINDOWS]),
    ("4/7 validate rules", ["pipeline/validate_data.py"]),
    ("5/7 features (real labelled period)", ["pipeline/features.py", "--tx", "artifacts/X_train_clean.csv",
                                             "--grid", "Data/y_train_labels.csv", "--labels", "Data/y_train_labels.csv",
                                             "--out", "artifacts/features_train.csv"]),
    ("5/7 features (augmented)", ["pipeline/features.py", "--tx", "augmented/X_train_augmented.csv",
                                  "--grid", "augmented/y_train_augmented.csv",
                                  "--labels", "augmented/y_train_augmented.csv",
                                  "--out", "artifacts/features_train_augmented.csv"]),
    ("5/7 features (official test, train as history)", ["pipeline/features.py", "--tx", "artifacts/X_train_clean.csv",
                                                        "artifacts/X_test_clean.csv", "--grid", "Data/y_pred_template.csv",
                                                        "--out", "artifacts/features_test.csv"]),
    ("6/7 experiment: 60/20/20 model comparison", ["pipeline/experiment.py"]),
    ("7/7 official submission (CV-selected model)", ["pipeline/predict.py", "--features", "artifacts/features_test.csv",
                                                     "--out", "artifacts/predictions_test.csv",
                                                     "--template", "Data/y_pred_template.csv",
                                                     "--submission", "y_pred_anomalies.csv"]),
]

if __name__ == "__main__":
    for name, cmd in STEPS:
        print(f"\n===== {name} =====", flush=True)
        r = subprocess.run([sys.executable] + cmd, cwd=ROOT)
        if r.returncode != 0:
            sys.exit(f"\nStopped: step '{name}' failed.")
    print("\nAll built: artifacts/, augmented/, reports/model_comparison.md, submissions/, y_pred_anomalies.csv")
