"""Round 3d: soft days inside (A, continuation) and at the start (B, dating back) of episodes.

    python audit/soft_days.py

Each change alone, then both, scored with the saved model on CV, the real labelled test window and the injected
test window. Adoption rule in audit/PREREGISTRATION.md (round 3d).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import train  # noqa: E402
from models import statistical as S  # noqa: E402
from models.metrics import evaluate  # noqa: E402

KEYS = ["TP", "FP", "FN", "precision", "recall", "f1_k", "episode_precision", "episode_recall", "episode_f1_k",
        "false_episodes"]


def main():
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    ens = joblib.load(ROOT / "models" / "saved" / "ensemble.joblib")
    data = train.prepare(False)
    real, aug = train.daily_tables(data, info["dispersion"])
    out = {}
    for name, cont, back in [("baseline", False, 0), ("A continuation", True, 0), ("B dating back", False, 2),
                             ("A + B", True, 2)]:
        S.OPTIONS["drop_continuation"] = cont
        rows = train.labelled_rows(ens.statistical.predict(real), ens.statistical.predict(aug), data["windows"])
        dec = {**ens.decision, "backfill_days": back}
        res = {}
        for s, d in [("cv", rows[rows["split"] == "cv"]),
                     ("test_real", rows[(rows["split"] == "test") & (rows["source"] == "real")]),
                     ("test_injected", rows[(rows["split"] == "test") & (rows["source"] == "injected")])]:
            d = d.reset_index(drop=True)
            score = ens.score(d)
            f = ens.flags(d, score, decision=dec)
            res[s] = evaluate(d.assign(is_anomaly=f, anomaly_score=score), score=None)
        out[name] = {s: {k: res[s][k] for k in KEYS} for s in res}
        print(name, {s: (res[s]["TP"], res[s]["FP"], res[s]["FN"], res[s]["f1_k"], res[s]["episode_f1_k"]) for s in res},
              flush=True)
    S.OPTIONS["drop_continuation"] = True
    table = pd.DataFrame({f"{n}/{s}": out[n][s] for n in out for s in out[n]}).T
    print(table.to_string())
    (ROOT / "audit" / "round3d_soft_days.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
