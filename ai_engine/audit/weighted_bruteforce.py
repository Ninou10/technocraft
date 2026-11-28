"""Weighted try-and-score for the alert levels, with type importance as the fourth weight.

    python audit/weighted_bruteforce.py

Cost of one configuration of alert levels (lower is better):
  each missed true episode      importance(type) x 1
  each missed true anomaly day  importance(type) x M_DAY
  each false episode            K x 1
  each false day                K x F_DAY
Four weights: episode miss (1), day miss (M_DAY), false alarm (K, with F_DAY), type importance (table).

We do not know the exact weights, so they are not guessed: every plausible setting (scenario) is tried,
the best configuration of each scenario is found, and the configuration kept is the one whose cost stays
closest to the best in EVERY scenario (smallest worst-case regret). Chosen on CV, checked on the test window.
Type importance has three candidates: flat (all 1), the team table (B1) and one measured from the data
(DZD at stake per anomaly day of each type, log scale).
"""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import train  # noqa: E402
from models.metrics import episodes, overlap  # noqa: E402
from models.statistical import TYPE_IMPORTANCE, StatisticalModel  # noqa: E402

FAMILIES = ["low_activity", "high_activity", "declines", "network", "amount_high", "cancel_refund", "hours"]
EXTRA_TYPES = {"TREND_DECLINE": "DROP_VOLUME", "COMPOUND": "SPIKE_DECLINED"}
K_GRID, M_DAY_GRID, F_DAY = [2.0, 4.0, 8.0], [0.1, 0.3], 0.2
LOSS = {"INTERRUPTION", "DROP_VOLUME", "PARTIAL_OUTAGE", "TREND_DECLINE", "CHANNEL_DROP"}
DECL = {"SPIKE_DECLINED", "CHANNEL_DECLINED", "COMPOUND", "CHANNEL_OUTAGE"}


def importance_from_data(rows: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """DZD at stake per true anomaly day, by type (TRAIN + CV windows, real and injected)."""
    a = rows[rows["is_anomaly_true"].eq(1) & rows["split"].isin(["train", "cv"])].copy()
    ticket = a["ref_amount_median"].fillna(a["ref_amount_median"].median())
    lost = (a["expected_count"] - a["tx_count"]).clip(lower=0) * ticket
    extra_dec = (a["n_declined"] - a["ref_declined_rate"] * a["tx_count"]).clip(lower=0) * ticket
    gap = (a["amount_accepted_sum"].fillna(0) - a["expected_count"] * ticket).abs()
    t = a["anomaly_type_true"]
    a["stake"] = np.select([t.isin(LOSS), t.isin(DECL)], [lost, np.maximum(extra_dec, lost)], gap)
    tab = a.groupby("anomaly_type_true").agg(days=("stake", "size"), median_dzd=("stake", "median"),
                                              source=("source", lambda s: "/".join(sorted(set(s)))))
    top = np.log10(1 + tab["median_dzd"].max())
    tab["importance"] = (np.log10(1 + tab["median_dzd"]) / top).round(2)
    return tab["importance"].to_dict(), tab


def table(name: str, data_imp: dict) -> dict:
    if name == "flat":
        return {}
    if name == "b1":
        base = dict(TYPE_IMPORTANCE)
        base.update({k: TYPE_IMPORTANCE[v] for k, v in EXTRA_TYPES.items()})
        return base
    return data_imp


def outcome(d: pd.DataFrame) -> dict:
    """Missed episodes / days by true type, false episodes and false days."""
    te, pe = episodes(d, "is_anomaly_true"), episodes(d, "is_anomaly")
    flag = {(m, x) for m, x, f in zip(d["merchant_id"], d["date"], d["is_anomaly"]) if f == 1}
    typ = dict(zip(zip(d["merchant_id"], d["date"]), d["anomaly_type_true"].fillna("")))
    missed_ep, missed_day = {}, {}
    for m, days in zip(te["merchant_id"], te["days"]):
        t = pd.Series([typ[(m, x)] for x in days]).mode().iloc[0]
        caught = [(m, x) in flag for x in days]
        if not any(caught):
            missed_ep[t] = missed_ep.get(t, 0) + 1
        missed_day[t] = missed_day.get(t, 0) + caught.count(False)
    false_ep = int((~overlap(pe, te)).sum()) if len(pe) else 0
    false_day = int(((d["is_anomaly"] == 1) & (d["is_anomaly_true"] == 0)).sum())
    return {"missed_ep": missed_ep, "missed_day": missed_day, "false_ep": false_ep, "false_day": false_day,
            "true_ep": len(te)}


def cost(o: dict, imp: dict, k: float, m_day: float) -> float:
    w = lambda t: imp.get(t, 1.0) if imp else 1.0
    return (sum(w(t) * n for t, n in o["missed_ep"].items()) + m_day * sum(w(t) * n for t, n in o["missed_day"].items())
            + k * (o["false_ep"] + F_DAY * o["false_day"]))


def main():
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    data = train.prepare(False)
    real, aug = train.daily_tables(data, info["dispersion"])
    t0 = info["t_high"]
    configs = {"shared 3.0": {"default": 3.0}, "shared 3.5": {"default": t0}, "shared 4.0": {"default": 4.0}}
    for fam in FAMILIES:
        for v in [3.0, 4.0, 4.5]:
            configs[f"{fam} {v}"] = {"default": t0, fam: v}
    configs["network 3.0 + amount_high 3.0"] = {"default": t0, "network": 3.0, "amount_high": 3.0}

    results, data_imp, imp_tab = {}, None, None
    for name, levels in configs.items():
        stat = StatisticalModel(t_high=levels, dispersion=info["dispersion"])
        rows = train.labelled_rows(stat.predict(real), stat.predict(aug), data["windows"])
        if data_imp is None:
            data_imp, imp_tab = importance_from_data(rows)
        results[name] = {s: outcome(d) for s, d in [
            ("cv", rows[rows["split"] == "cv"]),
            ("test_real", rows[(rows["split"] == "test") & (rows["source"] == "real")]),
            ("test_injected", rows[(rows["split"] == "test") & (rows["source"] == "injected")])]}
        print(f"evaluated {name}", flush=True)

    scenarios = list(itertools.product(["flat", "b1", "data"], K_GRID, M_DAY_GRID))
    regret = {}
    for c in configs:
        worst = 0.0
        for imp_name, k, m in scenarios:
            imp = table(imp_name, data_imp)
            costs = {cc: cost(results[cc]["cv"], imp, k, m) for cc in configs}
            best = min(costs.values())
            worst = max(worst, (costs[c] - best) / max(best, 1e-9))
        regret[c] = worst
    ranked = sorted(regret, key=lambda c: (round(regret[c], 4), c != "shared 3.5"))
    chosen = ranked[0]
    base = results["shared 3.5"]
    adopted = results[chosen]["test_real"]["false_day"] <= base["test_real"]["false_day"]
    print("\n== type importance measured from the data (DZD at stake per anomaly day)")
    print(imp_tab.to_string())
    print("\n== worst-case regret on CV over", len(scenarios), "weight settings (0 = best in every setting)")
    for c in ranked[:8]:
        r = results[c]
        print(f"  {c:32s} regret {regret[c]:.3f} | CV missed episodes {sum(r['cv']['missed_ep'].values())}, "
              f"false episodes {r['cv']['false_ep']} | real test false days {r['test_real']['false_day']}, "
              f"missed days {sum(r['test_real']['missed_day'].values())}")
    print(f"\nchosen: {chosen} {configs[chosen]} | adopted (real test not worse): {adopted}")
    out = {"configs": configs, "regret": regret, "chosen": chosen, "levels": configs[chosen], "adopted": adopted,
           "data_importance": data_imp, "scenarios": [list(s) for s in scenarios],
           "outcomes": {c: results[c] for c in configs}}
    (ROOT / "audit" / "round3_weighted_bruteforce.json").write_text(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
