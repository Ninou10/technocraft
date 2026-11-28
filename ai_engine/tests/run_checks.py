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
import train  # noqa: E402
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


def priority(data: dict, ens):
    """The priority score runs after detection and cannot change it; f has the required shape; rules hold."""
    import train_priority
    from models.priority import (ALWAYS_CRITICAL_TYPES, CONTACTLESS_CAP_DZD, FLOOR, KNOT_SCORES, NORMAL_CAP,
                                 PriorityScorer, ScoreMap, level_of, rank_items)
    path = ROOT / "models" / "saved" / "priority.joblib"
    if not path.exists():
        check("5 priority score learned (models/saved/priority.joblib)", False, "run: python train_priority.py")
        return
    scorer = joblib.load(path)
    real, _ = train.daily_tables(data, getattr(ens, "dispersion", 1.0))
    pred = ens.predict(real)
    scored = scorer.apply(pred)
    scrambled = PriorityScorer()
    scrambled.__dict__.update(scorer.__dict__)
    scrambled.models = {k: {**v, "w": v["w"][::-1] * 7, "b": -v["b"]} for k, v in scorer.models.items()}
    other = scrambled.apply(pred)
    same = all(scored[c].equals(pred[c]) and other[c].equals(pred[c]) for c in ("is_anomaly", "anomaly_score"))
    check("5a detection ignores the priority score (is_anomaly / anomaly_score identical with and without it, "
          "and with different weights)", same, f"({len(pred)} merchant-days, {int(pred['is_anomaly'].sum())} flagged)")

    ok, worst = True, ""
    for t, th in scorer.thresholds.items():
        f = ScoreMap(th)
        grid = np.linspace(th[0] - 3 * (th[3] - th[0]) - 1, th[3] + 3 * (th[3] - th[0]) + 1, 20001)
        v = f(grid)
        band = lambda k: v[(grid >= th[k]) & (grid <= th[k + 1])]  # noqa: E731
        bands = all(((band(k) >= KNOT_SCORES[k] - 1e-9) & (band(k) <= KNOT_SCORES[k + 1] + 1e-9)).all() for k in range(3))
        # strictly increasing wherever float64 can still tell values apart (far tails round to 0 / 100; scores cap at 99.9)
        inner = (v[:-1] > 1e-6) & (v[1:] < 100 - 1e-9)
        good = ((np.diff(v) >= 0).all() and (np.diff(v)[inner] > 0).all() and np.allclose(f(th), KNOT_SCORES)
                and bands and (v >= 0).all() and (v <= 100).all() and (f(np.array([th[3] + 1.0])) < 100).all())
        if not good:
            ok, worst = False, t
    check("5b f strictly increasing, f(t1..t4) = 20/40/60/80, each [t_k, t_k+1] inside its band, values in (0, 100)",
          ok, worst)

    fl = scored["is_anomaly"].eq(1)
    cap = scored.get("nfc_accepted_max", pd.Series(0.0, index=scored.index)).fillna(0) > CONTACTLESS_CAP_DZD
    from models.priority import OUTAGE_MEMBERS_ALWAYS_100
    outage = fl & scored["anomaly_type"].isin(ALWAYS_CRITICAL_TYPES)
    always = fl & (cap | (outage if OUTAGE_MEMBERS_ALWAYS_100 else False))
    s = scored["severity_score"]
    rules = ((s[fl] >= FLOOR).all() and (s[~fl] <= NORMAL_CAP).all() and (s[always] == 100).all()
             and (s[fl & ~always] < 100).all() and (scored["criticality"] == level_of(s)).all()
             and (scored.loc[outage, "incident_severity"] == 100).all())
    check("5c flagged days score max(20, f(x)), normal days < 20; always-critical = 100 and nothing else; "
          "network incidents = 100; level = score band", rules, f"({int(fl.sum())} flagged, {int(always.sum())} always-critical)")

    eps = scored[fl].groupby("episode_id").agg(severity=("severity_score", "max"), impact_dzd=("impact_dzd", "sum"),
                                               end=("date", "max")).reset_index()
    ranks = rank_items(eps, "episode_id", "severity", "impact_dzd", "end")
    ordered = eps.set_index("episode_id").loc[ranks.sort_values().index, "severity"].is_monotonic_decreasing
    check("5d priority queue pops episodes from the highest score down", ordered, f"({len(eps)} episodes)")

    from models.priority import FOOD_LIMIT_DZD, food_limit_score, rule_anomalies
    lim = FOOD_LIMIT_DZD
    knots = food_limit_score([lim + 0.01, 3 * lim, 9 * lim, 27 * lim])
    grid = food_limit_score(np.linspace(lim * 1.0001, 100 * lim, 5000))
    alerts = pd.DataFrame({"merchant_id": ["MER-1", "MER-2", "MER-3"], "date": ["2026-11-01"] * 3,
                           "rule": ["CONTACTLESS_CAP", "FOOD_AMOUNT_LIMIT", "DOUBLE_RECORD"], "n": [1, 1, 1],
                           "max_amount": [3000.0, 2 * lim, 5000.0], "over_amount": [3000.0, 2 * lim, 0.0],
                           "criticality": ["CRITICAL", "", "MEDIUM"], "detail": ["", "", ""]})
    ra = rule_anomalies(alerts).set_index("anomaly_type")
    ok = (np.allclose(knots, KNOT_SCORES, atol=0.05) and (np.diff(grid) >= 0).all() and grid.max() < 100
          and food_limit_score([lim])[0] == 0 and set(ra.index) == {"CONTACTLESS_OVER_LIMIT", "FOOD_AMOUNT_OVER_LIMIT"}
          and ra.loc["CONTACTLESS_OVER_LIMIT", "severity_score"] == 100
          and 20 < ra.loc["FOOD_AMOUNT_OVER_LIMIT", "severity_score"] < 40)
    check("5f rule anomalies: contactless cap = 100 (CRITICAL); food limit x1/x3/x9/x27 = 20/40/60/80, increasing, "
          "< 100; other business rules are not anomalies", ok, f"(food at x1/x3/x9/x27: {knots.tolist()})")

    from models.lifecycle import merchant_watch
    missing = scored.loc[fl & scored["catalog_id"].eq(""), "anomaly_type"].unique().tolist()
    watch = merchant_watch(pred)
    check("5g every flagged day has its ID in the team's list; the life cycle watch is info only (flags unchanged)",
          not missing and pred["is_anomaly"].equals(ens.predict(real)["is_anomaly"])
          and set(watch["lifecycle"]) <= {"CHURN_RISK", "NEW_MERCHANT_PROFILE"},
          f"(types without an ID: {missing}; {len(watch)} merchants on the watch list)")

    rows = train_priority.priority_rows(data, ens)
    wiped = rows.copy()
    wiped.loc[wiped["split"] == "test", "is_anomaly_true"] = 0
    a, b = PriorityScorer().fit(rows), PriorityScorer().fit(wiped)
    check("5e priority learning never reads TEST labels (test labels wiped -> identical weights and thresholds)",
          json.dumps(a.report, default=str) == json.dumps(b.report, default=str), "")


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
    priority(data, ens)
    n_ok = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{n_ok}/{len(RESULTS)} checks passed")
    sys.exit(0 if n_ok == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
