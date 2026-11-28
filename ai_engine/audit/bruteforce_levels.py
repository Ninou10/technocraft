"""Try-and-score: one alert level per anomaly family (statistical engine), chosen on CV, confirmed on the test window.

    python audit/bruteforce_levels.py

Rule (fixed before the run): start from the shared level 3.5; for each family in turn try {3.0, 3.5, 4.0, 4.5}
with the other families unchanged; keep a new value only if CV episode-F1 (false alarms x4) is strictly higher.
The final set is adopted only if the real labelled test window has no more false days than the shared level.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import train  # noqa: E402
from models.metrics import evaluate  # noqa: E402
from models.statistical import StatisticalModel, families  # noqa: E402

GRID = [3.0, 3.5, 4.0, 4.5]
KEYS = ["TP", "FP", "FN", "precision", "recall", "episode_precision", "episode_recall", "episode_f1", "episode_f1_k"]


def main():
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    data = train.prepare(False)
    real, aug = train.daily_tables(data, info["dispersion"])

    def run(levels):
        stat = StatisticalModel(t_high=levels, dispersion=info["dispersion"])
        rows = train.labelled_rows(stat.predict(real), stat.predict(aug), data["windows"])
        return {s: evaluate(d, score=None) for s, d in [
            ("cv", rows[rows["split"] == "cv"]),
            ("test_real", rows[(rows["split"] == "test") & (rows["source"] == "real")]),
            ("test_injected", rows[(rows["split"] == "test") & (rows["source"] == "injected")])]}

    fams = list(families(real.assign(tx_count=0, expected_count=0, declined_rate=0, ref_declined_rate=0,
                                     amount_median=0, ref_amount_q50_tx=0)).keys())
    levels = {"default": info["t_high"]}
    base = run(levels)
    best = base["cv"]["episode_f1_k"]
    log = []
    for fam in fams:
        for v in GRID:
            trial = {**levels, fam: v}
            r = run(trial)
            log.append({"family": fam, "level": v, **{f"cv_{k}": r["cv"][k] for k in ["episode_f1_k", "FP", "TP"]},
                        **{f"real_{k}": r["test_real"][k] for k in ["TP", "FP"]}})
            print(log[-1], flush=True)
            if r["cv"]["episode_f1_k"] > best:
                best, levels = r["cv"]["episode_f1_k"], trial
    final = run(levels)
    adopted = final["test_real"]["FP"] <= base["test_real"]["FP"]
    out = {"shared_level": info["t_high"], "chosen_levels": levels, "adopted": adopted,
           "shared": {s: {k: base[s][k] for k in KEYS} for s in base},
           "per_family": {s: {k: final[s][k] for k in KEYS} for s in final}, "trials": log}
    (ROOT / "audit" / "round3_bruteforce_levels.json").write_text(json.dumps(out, indent=2))
    print("\nchosen:", levels, "| adopted:", adopted)
    print(pd.DataFrame({f"{v}/{s}": out[v][s] for v in ("shared", "per_family") for s in out[v]}).T.to_string())


if __name__ == "__main__":
    main()
