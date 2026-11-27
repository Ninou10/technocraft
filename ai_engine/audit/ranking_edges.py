"""Ranking of the soft edges of episodes: ranking score (PR-AUC) with and without, saved model, no flag changes.

    python audit/ranking_edges.py

Kept if PR-AUC rises on CV and does not fall on the real labelled window or the injected test window.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
from sklearn.metrics import average_precision_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import train  # noqa: E402
from models.ensemble import final_score  # noqa: E402


def main():
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    ens = joblib.load(ROOT / "models" / "saved" / "ensemble.joblib")
    data = train.prepare(False)
    real, aug = train.daily_tables(data, info["dispersion"])
    rows = train.labelled_rows(ens.statistical.predict(real), ens.statistical.predict(aug), data["windows"])
    out = {}
    for s, d in [("cv", rows[rows["split"] == "cv"]),
                 ("test_real", rows[(rows["split"] == "test") & (rows["source"] == "real")]),
                 ("test_injected", rows[(rows["split"] == "test") & (rows["source"] == "injected")])]:
        d = d.reset_index(drop=True)
        sc = ens.score(d)
        f = ens.flags(d, sc)
        y = d["is_anomaly_true"].astype(int)
        out[s] = {"before": round(float(average_precision_score(y, final_score(sc, f))), 4),
                  "after": round(float(average_precision_score(y, final_score(sc, f, d))), 4)}
        print(s, out[s], flush=True)
    ok = (out["cv"]["after"] > out["cv"]["before"] and out["test_real"]["after"] >= out["test_real"]["before"]
          and out["test_injected"]["after"] >= out["test_injected"]["before"])
    print("adopted:", ok)
    (ROOT / "audit" / "round3g_ranking_edges.json").write_text(json.dumps({**out, "adopted": ok}, indent=2))


if __name__ == "__main__":
    main()
