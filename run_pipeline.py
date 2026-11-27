"""
End-to-end prediction on the official test set (what the IT team re-runs):

    python run_pipeline.py --test Data/X_test_transactions.csv --template Data/y_pred_template.csv

  1. clean train and test transactions with the same rules
  2. build merchant-day features for the template rows, using train as history
  3. detect anomalies, explain them
  4. write y_pred_anomalies.csv (merchant_id, date, is_anomaly, anomaly_score)
     + artifacts/predictions_test.csv (full detail for the dashboard)

Everything is computed from the CSV files; nothing is edited by hand.
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(name, args):
    print(f"\n===== {name} =====", flush=True)
    r = subprocess.run([sys.executable] + args, cwd=ROOT)
    if r.returncode:
        sys.exit(f"Stopped: '{name}' failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", default="Data/X_train_transactions.csv")
    ap.add_argument("--test", default="Data/X_test_transactions.csv")
    ap.add_argument("--template", default="Data/y_pred_template.csv")
    ap.add_argument("--submission", default="y_pred_anomalies.csv")
    ap.add_argument("--workdir", default="artifacts")
    a = ap.parse_args()
    w = Path(a.workdir)

    run("1/4 clean train", ["pipeline/clean.py", "--input", a.train, "--output", str(w / "X_train_clean.csv")])
    run("1/4 clean test", ["pipeline/clean.py", "--input", a.test, "--output", str(w / "X_test_clean.csv")])
    # features for history + test days: the detector needs the history days too (multi-day
    # windows, "has this merchant ever been active" guard); only the submission is cut to the template
    run("2/4 features", ["pipeline/features.py", "--tx", str(w / "X_train_clean.csv"), str(w / "X_test_clean.csv"),
                         "--grid", a.template, "--out", str(w / "features_test.csv")])
    # the model chosen on CV by pipeline/experiment.py (models/selected_model.json)
    run("3/4 predict + 4/4 submission", ["pipeline/predict.py", "--features", str(w / "features_test.csv"),
                                         "--out", str(w / "predictions_test.csv"),
                                         "--template", a.template, "--submission", a.submission])
    print(f"\nDone: {a.submission}")


if __name__ == "__main__":
    main()
