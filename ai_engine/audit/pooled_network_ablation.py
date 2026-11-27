"""N6 pooled network test: on / off, saved model, CV + real test window + injected test window.

    python audit/pooled_network_ablation.py

Adopted if CV episode-F1 (false alarms x4) is higher, the real labelled window has no new false day and the
injected test window is not worse (rule written in audit/PREREGISTRATION.md, round 3f).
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

KEYS = ["TP", "FP", "FN", "f1_k", "episode_precision", "episode_recall", "episode_f1_k", "false_episodes"]


def main():
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    ens = joblib.load(ROOT / "models" / "saved" / "ensemble.joblib")
    data = train.prepare(False)
    real, aug = train.daily_tables(data, info["dispersion"])
    out = {}
    for on in (False, True):
        S.OPTIONS["network_pooled"] = on
        rows = train.labelled_rows(ens.statistical.predict(real), ens.statistical.predict(aug), data["windows"])
        res = {}
        for s, d in [("cv", rows[rows["split"] == "cv"]),
                     ("test_real", rows[(rows["split"] == "test") & (rows["source"] == "real")]),
                     ("test_injected", rows[(rows["split"] == "test") & (rows["source"] == "injected")])]:
            d = d.reset_index(drop=True)
            score = ens.score(d)
            res[s] = {k: evaluate(d.assign(is_anomaly=ens.flags(d, score), anomaly_score=score), score=None)[k] for k in KEYS}
        inj = rows[rows["source"].eq("injected") & rows["split"].isin(["cv", "test"]) & rows["anomaly_type_true"].eq("CHANNEL_OUTAGE")]
        res["outage_recall_cv_test"] = round(float(inj["is_anomaly"].mean()), 2)
        out["on" if on else "off"] = res
        print("pooled", "ON " if on else "OFF", json.dumps(res), flush=True)
    S.OPTIONS["network_pooled"] = True
    a, b = out["off"], out["on"]
    adopted = (b["cv"]["episode_f1_k"] > a["cv"]["episode_f1_k"] and b["test_real"]["FP"] <= a["test_real"]["FP"]
               and b["test_injected"]["f1_k"] >= a["test_injected"]["f1_k"])
    print("adopted:", adopted)
    (ROOT / "audit" / "round3f_pooled_network.json").write_text(json.dumps({**out, "adopted": adopted}, indent=2))


if __name__ == "__main__":
    main()
