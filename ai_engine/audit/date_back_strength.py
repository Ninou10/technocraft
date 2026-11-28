"""Round 3d-B2: strength of the dating-back step chosen on CV only, then one check on the real labelled window.

    python audit/date_back_strength.py

Grid: days back {1, 2} x evidence of the earlier day {1.0, 1.5, 2.0}. Choice: best CV day F1 (false alarms x4),
ties -> CV episode-F1 x4, then the stricter setting. Adopted only if CV day F1 x4 beats no dating back, CV
episode-F1 x4 is not lower, and the real labelled window has no new false day (rule of round 3d, unchanged).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import train  # noqa: E402
from models import statistical as S  # noqa: E402
from models.metrics import evaluate  # noqa: E402


def main():
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    ens = joblib.load(ROOT / "models" / "saved" / "ensemble.joblib")
    S.OPTIONS["drop_continuation"] = False
    data = train.prepare(False)
    real, aug = train.daily_tables(data, info["dispersion"])
    rows = train.labelled_rows(ens.statistical.predict(real), ens.statistical.predict(aug), data["windows"])
    sets = {"cv": rows[rows["split"] == "cv"].reset_index(drop=True),
            "test_real": rows[(rows["split"] == "test") & (rows["source"] == "real")].reset_index(drop=True),
            "test_injected": rows[(rows["split"] == "test") & (rows["source"] == "injected")].reset_index(drop=True)}
    scores = {k: ens.score(d) for k, d in sets.items()}

    def run(days, ev, name):
        dec = {**ens.decision, "backfill_days": days, "backfill_min_ev": ev}
        return {k: evaluate(d.assign(is_anomaly=ens.flags(d, scores[k], decision=dec), anomaly_score=scores[k]),
                            score=None) for k, d in sets.items() if k == name or name == "all"}

    base = run(0, 1.0, "all")
    grid = []
    for days in (1, 2):
        for ev in (1.0, 1.5, 2.0):
            m = run(days, ev, "cv")["cv"]
            grid.append((m["f1_k"], m["episode_f1_k"], ev, -days, days))
            print(f"days {days}, earlier day >= {ev}: CV caught {m['TP']} false {m['FP']} F1x4 {m['f1_k']} "
                  f"episodeF1x4 {m['episode_f1_k']}", flush=True)
    best = max(grid)
    days, ev = best[4], best[2]
    final = run(days, ev, "all")
    ok = (final["cv"]["f1_k"] > base["cv"]["f1_k"] and final["cv"]["episode_f1_k"] >= base["cv"]["episode_f1_k"]
          and final["test_real"]["FP"] <= base["test_real"]["FP"])
    for k in final:
        print(f"{k:14s} before {base[k]['TP']}/{base[k]['FP']}/{base[k]['FN']} -> after {final[k]['TP']}/{final[k]['FP']}/"
              f"{final[k]['FN']} | F1x4 {base[k]['f1_k']} -> {final[k]['f1_k']}")
    print(f"chosen on CV: {days} day(s) back, earlier day evidence >= {ev} | adopted: {ok}")
    (ROOT / "audit" / "round3d_date_back.json").write_text(json.dumps(
        {"chosen": {"backfill_days": days, "backfill_min_ev": ev}, "adopted": ok,
         "before": {k: base[k] for k in base}, "after": {k: final[k] for k in final}}, indent=2, default=str))


if __name__ == "__main__":
    main()
