"""Calibration of the pooled network statistic (N6) on the real network, TRAIN window only (normal days).

    python audit/pooled_network_calibration.py

For every date, channel and mode (fewer payments / more declines), the k most affected merchants are combined
(k = 3..8). POOL_THRESHOLD in models/statistical.py is set above the largest value of the TRAIN window (no real
network incident there), so that a normal day cannot reach it. CV, test-window and official-test values are printed
for information only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import train  # noqa: E402
from data.cleaning import clean  # noqa: E402
from data.daily_features import build_daily  # noqa: E402
from models import statistical as S  # noqa: E402


def pool_table(det: pd.DataFrame) -> pd.DataFrame:
    hol = det["is_holiday"].eq(1)
    rows = []
    for c in S.CHANNELS:
        users = (det[f"ref_ch_{c}_share"].fillna(0) > 0.05) & det["reference_source"].ne("no_history")
        for mode in ("low", "declined"):
            z = S.channel_z(det, hol, c, mode)
            for d, idx in det[users].groupby("date").groups.items():
                t, k = S._pool_stat(z[idx].to_numpy())
                rows.append({"date": d, "channel": c, "mode": mode, "stat": round(float(t), 2), "k": k,
                             "members": int((z[idx] >= S.POOL_MEMBER_Z).sum())})
    return pd.DataFrame(rows)


def main():
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    S.OPTIONS["network_pooled"] = False
    data = train.prepare(False)
    real, _ = train.daily_tables(data, info["dispersion"])
    w = data["windows"]
    det = S.StatisticalModel(t_high=3.5, dispersion=info["dispersion"]).predict(real)
    det = det[det["date"] >= "2026-09-08"]          # after the 7-day burn-in
    tab = pool_table(det)
    tr = tab[tab["date"] <= w["train"][1]]
    print("TRAIN window (normal days only):", tr["stat"].describe()[["count", "mean", "max"]].round(2).to_dict())
    print(tr.sort_values("stat", ascending=False).head(5).to_string(index=False))
    for name, (lo, hi) in [("CV", w["cv"]), ("test window", w["test"])]:
        x = tab[tab["date"].between(lo, hi)]
        print(f"{name}: max {x['stat'].max():.2f}")
    raw = pd.read_csv(ROOT / "data" / "raw" / "X_train_transactions.csv")
    new = pd.read_csv(ROOT / "data" / "raw" / "X_test_transactions.csv")
    tx = pd.concat([clean(raw)[0], clean(new)[0]], ignore_index=True)
    off = S.StatisticalModel(t_high=3.5, dispersion=info["dispersion"]).predict(
        build_daily(tx, str(ROOT / "data" / "raw" / "y_pred_template.csv"), dispersion=info["dispersion"]))
    ot = pool_table(off[off["date"] >= "2026-10-25"])
    print("official test, top pooled values (information only):")
    print(ot.sort_values("stat", ascending=False).head(6).to_string(index=False))
    S.OPTIONS["network_pooled"] = True


if __name__ == "__main__":
    main()
