"""False alarms on simulated newly onboarded merchants -> audit/new_merchant_check.json.

    python audit/new_merchant_check.py
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data.daily_features import build_daily

ONBOARD, END = "2026-10-03", "2026-10-16"


def main():
    ens = joblib.load(ROOT / "models" / "saved" / "ensemble.joblib")
    phi = getattr(ens, "dispersion", 1.0)
    tx = pd.read_csv(ROOT / "outputs" / "work" / "X_train_clean.csv")
    lab = pd.read_csv(ROOT / "data" / "raw" / "y_train_labels.csv")
    bad = set(lab.loc[(lab["is_anomaly"] == 1) & (lab["date"] <= END), "merchant_id"])
    cat = tx.groupby("merchant_id")["merchant_category"].first()
    chosen = [g.index[0] for _, g in cat[~cat.index.isin(bad)].groupby(cat[~cat.index.isin(bad)])]
    sim = tx[~(tx["merchant_id"].isin(chosen) & (tx["date"] < ONBOARD))]
    grid = lab[lab["date"] <= END]
    grid = grid[~(grid["merchant_id"].isin(chosen) & (grid["date"] < ONBOARD))]
    gp = ROOT / "outputs" / "work" / "_newmerchant_grid.csv"
    grid.to_csv(gp, index=False)
    daily = build_daily(sim[sim["date"] <= END], str(gp), lab, dispersion=phi)
    gp.unlink()
    out = ens.predict(daily)
    new = out[out["merchant_id"].isin(chosen) & out["date"].between(ONBOARD, END)]
    old_m = out[~out["merchant_id"].isin(chosen) & out["date"].between(ONBOARD, END)]
    res = {"simulated_merchants": chosen, "merchant_days": len(new),
           "ensemble_alerts_new_merchants": int(new["is_anomaly"].sum()),
           "statistical_alerts_new_merchants": int(new["stat_flag"].sum()),
           "ensemble_alert_rate_established_merchants_same_days": round(float(old_m["is_anomaly"].mean()), 4),
           "alerts_by_day_of_history": new.assign(day=new.groupby("merchant_id").cumcount() + 1)
               .groupby("day")["is_anomaly"].sum().to_dict(),
           "examples": new[new["is_anomaly"] == 1][["merchant_id", "date", "anomaly_score", "rank_logistic",
                                                    "rank_autoencoder", "stat_flag", "guard"]].head(10).to_dict("records")}
    (ROOT / "audit" / "new_merchant_check.json").write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
