"""Leakage, test-label, injection and end-to-end checks.

    python tests/run_checks.py [--quick]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data.daily_features import build_daily
from models.ensemble import FEATURES
from models.statistical import FORBIDDEN_TERMS, StatisticalModel
from train import WORK, prepare

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {detail}", flush=True)


def leakage(data: dict, ens):
    phi = getattr(ens, "dispersion", 1.0)
    tx = pd.read_csv(WORK / "X_train_clean.csv")
    real = build_daily(tx, str(ROOT / "data" / "raw" / "y_train_labels.csv"), data["labels"], dispersion=phi)
    for cut in ("2026-10-10", "2026-10-20"):
        grid = WORK / "_check_grid.csv"
        data["labels"][data["labels"]["date"] < cut].to_csv(grid, index=False)
        trunc = build_daily(tx[tx["date"] < cut], str(grid), data["labels"], dispersion=phi)
        grid.unlink()
        stat = ens.statistical
        a, b = stat.predict(real), stat.predict(trunc)
        k = ["merchant_id", "date"]
        cols = list(ens.features) + ["anomaly_score", "is_anomaly"]
        a = a[a["date"] < cut].set_index(k).sort_index()[cols]
        b = b.set_index(k).sort_index().reindex(a.index)[cols]
        diff = float((a.fillna(0) - b.fillna(0)).abs().max().max())
        check(f"1 leakage: nothing before {cut} changes when the future is deleted", diff == 0.0,
              f"({len(a)} merchant-days, max change {diff})")


def test_labels_unused(data: dict, info: dict):
    import train
    lo, hi = data["windows"]["test"]

    def blind(d: pd.DataFrame) -> pd.DataFrame:
        d = d.copy()
        m = d["date"].between(lo, hi)
        d.loc[m, "is_anomaly"] = 0
        d.loc[m, "anomaly_type"] = np.nan
        return d

    blind_data = {**data, "real": blind(data["real"]), "augmented": blind(data["augmented"])}
    original = train.daily_tables
    train.daily_tables = lambda d, phi: tuple(blind(x) for x in original(d, phi))
    try:
        _, info_b, _ = train.train_model(blind_data)
    finally:
        train.daily_tables = original
    keys = ["t_high", "dispersion", "threshold", "weights", "decision", "logistic_C", "autoencoder"]
    same = {k: info_b[k] == info[k] for k in keys}
    check("2 selection never reads TEST labels (all test labels wiped -> identical choices)", all(same.values()),
          json.dumps(same))


def injection(data: dict):
    w = data["windows"]
    log = pd.read_csv(WORK / "augmented_v2" / "injection_log.csv")
    inside = log.apply(lambda r: w[r["split"]][0] <= r["start"] and r["end"] <= w[r["split"]][1], axis=1)
    check("3a every injected episode lies inside its own window", inside.all(), f"({len(log)} episodes)")
    tx = pd.read_csv(WORK / "augmented_v2" / "X_train_augmented.csv", usecols=["merchant_id", "card_token"])
    n_new = int(tx["card_token"].astype(str).str.startswith("syn").sum())
    check("3b v2 surges use existing customers (no brand-new card tokens)", n_new == 0, f"({n_new} 'syn' tokens)")


def end_to_end(info: dict):
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        raw = pd.read_csv(ROOT / "data" / "raw" / "X_train_transactions.csv")
        d = pd.to_datetime(raw["transaction_date"], errors="coerce").dt.strftime("%Y-%m-%d")
        lo = info["windows"]["test"][0]
        raw[d < lo].to_csv(t / "hist.csv", index=False)
        raw[d >= lo].to_csv(t / "new.csv", index=False)
        lab = pd.read_csv(ROOT / "data" / "raw" / "y_train_labels.csv")
        lab[lab["date"] >= lo][["merchant_id", "date"]].to_csv(t / "tpl.csv", index=False)
        subprocess.run([sys.executable, str(ROOT / "run.py"), "--train", str(t / "hist.csv"), "--test", str(t / "new.csv"),
                        "--template", str(t / "tpl.csv"), "--out", str(t / "out"), "--submission", str(t / "sub.csv")],
                       check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
        sub = pd.read_csv(t / "sub.csv").merge(lab, on=["merchant_id", "date"], suffixes=("", "_true"))
        tp = int(((sub["is_anomaly"] == 1) & (sub["is_anomaly_true"] == 1)).sum())
        fp = int(((sub["is_anomaly"] == 1) & (sub["is_anomaly_true"] == 0)).sum())
        m = info["metrics"]["test_real"]
        check("4a run.py on new data reproduces the evaluation (real test TP / FP)", (tp, fp) == (m["TP"], m["FP"]),
              f"(run.py {tp}/{fp} vs train.py {m['TP']}/{m['FP']})")
        pred = pd.read_csv(t / "out" / "predictions.csv")
        check("4b no card-number column in any output", not any("pan" in c.lower() or "card" in c.lower() for c in
                                                                 list(pred.columns) + list(sub.columns)), "")
        text = (pred["explanation"].fillna("") + " " + pred["contributing_factors"].fillna("")).str.lower()
        bad = [w for w in FORBIDDEN_TERMS if text.str.contains(w, regex=False).any()]
        check("4c no forbidden wording (fraud, suspicious, ...) in explanations", not bad, str(bad))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    data = prepare()
    ens = joblib.load(ROOT / "models" / "saved" / "ensemble.joblib")
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    leakage(data, ens)
    if not a.quick:
        test_labels_unused(data, info)
    injection(data)
    end_to_end(info)
    n_ok = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{n_ok}/{len(RESULTS)} checks passed")
    sys.exit(0 if n_ok == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
