"""
Validation of the detection engine (deliverable D2).

    python pipeline/evaluate.py

Writes reports/validation_report.md, reports/metrics.json, reports/pr_curve_real.csv

Evaluations
  1. Real labels (y_train): day-level P / R / F1 / FPR, PR-AUC, episode precision & recall.
     The engine never learns from these labels, but its design was reviewed against
     them -> treat as optimistic.
  2. Injected merchants (never used to design the engine): recall per anomaly type,
     including types that do NOT exist in y_train.
  3. Threshold sensitivity (is the result fragile?).
  4. Alternatives (tried / rejected):
       A. Isolation Forest (unsupervised, same signals)
       B. Gradient boosting trained ONLY on injected merchants, tested on real merchants
       C. Ablation: single-day rules (no multi-day windows, no episode logic)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.metrics import average_precision_score, precision_recall_curve

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.detect import SIGNALS, T_HIGH, T_LOW, compute_signals, detect, network_group_for  # noqa: E402

REAL = ROOT / "artifacts" / "features_train.csv"
AUG = ROOT / "artifacts" / "features_train_augmented.csv"
OUT = ROOT / "reports"

ML_FEATURES = list(SIGNALS) + ["log_count_ratio", "count_ratio_3d", "declined_rate_excess",
                               "cancelled_rate_excess", "share_above_ref_q75", "gap_excess_hours",
                               "net_share_merchants_low", "net_channel_incident_max"]


# --------------------------------------------------------------------------- #
def episodes(df: pd.DataFrame, col: str) -> pd.DataFrame:
    """Consecutive flagged days of one merchant = one episode."""
    d = df.sort_values(["merchant_id", "date"])
    flag = d[col].astype(int)
    new = (flag == 1) & ((flag.shift(fill_value=0) == 0) | (d["merchant_id"] != d["merchant_id"].shift()))
    d = d.assign(_ep=np.where(flag == 1, new.cumsum(), 0))
    return d[d["_ep"] > 0].groupby("_ep").agg(merchant_id=("merchant_id", "first"),
                                              days=("date", list)).reset_index(drop=True)


def overlap(a: pd.DataFrame, b: pd.DataFrame) -> np.ndarray:
    """for each episode in a: does it share at least one day with an episode of b (same merchant)?"""
    bset = {(m, d) for m, ds in zip(b["merchant_id"], b["days"]) for d in ds}
    return np.array([any((m, d) in bset for d in ds) for m, ds in zip(a["merchant_id"], a["days"])])


def metrics(df: pd.DataFrame, pred: str = "is_anomaly", score: str | None = "anomaly_score",
            truth: str = "is_anomaly_true") -> dict:
    y, p = df[truth].astype(int), df[pred].astype(int)
    tp, fp = int(((y == 1) & (p == 1)).sum()), int(((y == 0) & (p == 1)).sum())
    fn, tn = int(((y == 1) & (p == 0)).sum()), int(((y == 0) & (p == 0)).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    te, pe = episodes(df, truth), episodes(df, pred)
    ep_prec = float(overlap(pe, te).mean()) if len(pe) else 0.0
    ep_rec = float(overlap(te, pe).mean()) if len(te) else 0.0
    return {
        "days": len(df), "true_anomaly_days": int(y.sum()), "flagged_days": int(p.sum()),
        "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "precision": round(prec, 3), "recall": round(rec, 3),
        "f1": round(2 * prec * rec / (prec + rec), 3) if prec + rec else 0.0,
        "false_positive_rate": round(fp / (fp + tn), 4) if fp + tn else 0.0,
        "pr_auc": round(float(average_precision_score(y, df[score])), 3) if score and y.sum() else None,
        "true_episodes": len(te), "predicted_episodes": len(pe),
        "episode_precision": round(ep_prec, 3), "episode_recall": round(ep_rec, 3),
    }


def recall_by_type(df: pd.DataFrame, pred: str = "is_anomaly") -> pd.DataFrame:
    rows = []
    for t, g in df[df["is_anomaly_true"] == 1].groupby("anomaly_type_true"):
        te = episodes(g.assign(_t=1), "_t")
        pe = episodes(df[df["merchant_id"].isin(g["merchant_id"])], pred)
        rows.append({"type": t, "episodes": len(te), "episodes_found": int(overlap(te, pe).sum()),
                     "episode_recall": round(float(overlap(te, pe).mean()), 3),
                     "days": len(g), "day_recall": round(float(g[pred].mean()), 3)})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
def alt_isolation_forest(real_sig: pd.DataFrame) -> pd.DataFrame:
    X = real_sig[ML_FEATURES].fillna(0).to_numpy()
    iso = IsolationForest(n_estimators=300, contamination=0.02, random_state=42).fit(X)
    s = -iso.score_samples(X)
    out = real_sig[["merchant_id", "date", "is_anomaly_true"]].copy()
    out["anomaly_score"] = (s - s.min()) / (s.max() - s.min())
    out["is_anomaly"] = (iso.predict(X) == -1).astype(int)
    return out


def alt_supervised_on_injected(aug_sig: pd.DataFrame, real_sig: pd.DataFrame) -> pd.DataFrame:
    train = aug_sig[aug_sig["merchant_id"].str.startswith("SYN-")]
    clf = HistGradientBoostingClassifier(max_depth=3, max_iter=200, learning_rate=0.05,
                                         l2_regularization=1.0, random_state=42)
    clf.fit(train[ML_FEATURES].fillna(0), train["is_anomaly_true"].astype(int))
    out = real_sig[["merchant_id", "date", "is_anomaly_true"]].copy()
    out["anomaly_score"] = clf.predict_proba(real_sig[ML_FEATURES].fillna(0))[:, 1]
    out["is_anomaly"] = (out["anomaly_score"] >= 0.5).astype(int)
    return out


def alt_single_day(real_sig: pd.DataFrame) -> pd.DataFrame:
    s = real_sig.copy()
    s["sig_drop"] = np.where(s["tx_count"].eq(0), 0, s["surprise_low_count"])
    s["sig_surge"] = s["surprise_high_count"]
    ev = s[list(SIGNALS)].max(axis=1)
    out = s[["merchant_id", "date", "is_anomaly_true"]].copy()
    out["anomaly_score"] = 1 / (1 + np.exp(-(ev - T_HIGH) / 1.5))
    out["is_anomaly"] = (ev >= T_HIGH).astype(int)
    return out


# --------------------------------------------------------------------------- #
def md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join("" if pd.isna(v) else str(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join(lines)


def main():
    OUT.mkdir(exist_ok=True)
    real = pd.read_csv(REAL)
    aug = pd.read_csv(AUG)
    # copies of one real merchant (SYN-1741-012, SYN-1741-047, ...) are not independent
    # merchants: they count as one unit in the multi-merchant network check
    aug["network_group"] = network_group_for(aug["merchant_id"])

    # 1. real labels
    pred = detect(real)
    m_real = metrics(pred)
    by_type_real = recall_by_type(pred)
    p, r, t = precision_recall_curve(pred["is_anomaly_true"], pred["anomaly_score"])
    pd.DataFrame({"precision": p[:-1], "recall": r[:-1], "threshold": t}).to_csv(OUT / "pr_curve_real.csv", index=False)
    errors = pred[pred["is_anomaly"] != pred["is_anomaly_true"]][
        ["merchant_id", "date", "is_anomaly", "is_anomaly_true", "anomaly_type_true", "evidence", "top_signal"]].round(2)

    # 2. injected merchants only (never used to design the engine)
    pa = detect(aug)
    syn = pa[pa["merchant_id"].str.startswith("SYN-")]
    m_syn = metrics(syn)
    by_type_syn = recall_by_type(syn)

    # 3. threshold sensitivity on real labels
    sens = []
    for th in [3.0, 3.5, 4.0, 4.5, 5.0, 6.0]:
        mm = metrics(detect(real, t_high=th))
        mms = metrics(detect(aug, t_high=th).loc[lambda d: d["merchant_id"].str.startswith("SYN-")])
        sens.append({"T_HIGH": th, "real ep_precision": mm["episode_precision"], "real ep_recall": mm["episode_recall"],
                     "real day F1": mm["f1"], "real FP days": mm["FP"],
                     "injected ep_precision": mms["episode_precision"], "injected ep_recall": mms["episode_recall"]})
    sens = pd.DataFrame(sens)

    # 4. alternatives
    real_sig = compute_signals(real.rename(columns={"is_anomaly": "is_anomaly_true", "anomaly_type": "anomaly_type_true"}))
    aug_sig = compute_signals(aug.rename(columns={"is_anomaly": "is_anomaly_true", "anomaly_type": "anomaly_type_true"}))
    alts = {
        "Chosen: statistical engine (probability signals + episodes)": m_real,
        "A. Isolation Forest (unsupervised)": metrics(alt_isolation_forest(real_sig)),
        "B. Gradient boosting trained on injected merchants": metrics(alt_supervised_on_injected(aug_sig, real_sig)),
        "C. Single-day rules (no multi-day, no episodes)": metrics(alt_single_day(real_sig)),
    }
    comp = pd.DataFrame(alts).T[["precision", "recall", "f1", "false_positive_rate", "pr_auc",
                                 "episode_precision", "episode_recall", "FP", "FN"]]
    comp.index.name = "approach"

    json.dump({"real": m_real, "injected": m_syn, "alternatives": alts}, open(OUT / "metrics.json", "w"), indent=2)

    rep = f"""# Detection engine - validation report

Generated by `python pipeline/evaluate.py`. Thresholds: T_HIGH = {T_HIGH} (1-in-10,000 day), T_LOW = {T_LOW}.

## 1. Real training labels (y_train, 35 merchants x 54 days)

| metric | value |
|---|---|
""" + "\n".join(f"| {k} | {v} |" for k, v in m_real.items()) + f"""

The engine does not learn from these labels, but its episode rules were reviewed against
training errors, so these numbers are **optimistic**. Only 7 real episodes exist: one
missed or extra episode moves precision/recall by ~14 points.

### Recall by anomaly type (real)
{md_table(by_type_real)}

### Errors (real)
{md_table(errors) if len(errors) else "none"}

## 2. Injected merchants (never used to design the engine)

| metric | value |
|---|---|
""" + "\n".join(f"| {k} | {v} |" for k, v in m_syn.items()) + f"""

### Recall by anomaly type (injected, includes types absent from y_train)
{md_table(by_type_syn)}

## 3. Threshold sensitivity
{md_table(sens)}

## 4. Chosen approach vs tried alternatives (real labels)
{md_table(comp.reset_index())}

## 5. What this validation cannot capture (blind spots)
- **Public holidays**: no holiday in the training period. Nov 1 (Revolution Day) is in the test period;
  the engine judges holiday volume relative to the whole network, untested on real data.
- **New merchants**: all 35 training merchants exist from day 1. Warm-up and category-peer
  references for newly onboarded merchants are untested on real labels.
- **Multi-merchant incidents**: none labelled in y_train; only validated on injected outages.
- **Gradual drift**: a slow decline over weeks moves the 28-day reference with it and may never alarm.
- **Small sample**: 7 real episodes, all between Oct 17 and Oct 24.
"""
    (OUT / "validation_report.md").write_text(rep, encoding="utf-8")
    print(rep)


if __name__ == "__main__":
    main()
