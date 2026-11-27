"""
Model comparison with a leakage-free chronological 60 / 20 / 20 split.

    python pipeline/experiment.py

  TRAIN (60%, Sep 01 - Oct 02)  fit every model
  CV    (20%, Oct 03 - Oct 13)  tune each model's alert threshold + choose the winner
  TEST  (20%, Oct 14 - Oct 24)  held out: reported once, never used for any choice

Rules that prevent leakage
  * split by date blocks, never random rows (features use past days)
  * every feature is causal (only days before the row's date; see features.py)
  * injected anomalies are generated separately inside each window (SYN-TR / SYN-CV / SYN-TE)
  * thresholds and model choice use CV only; test labels are read only for the final report
  * real labels in train / cv contain no anomaly -> supervised models learn from injected
    anomalies; the 7 real episodes (all in TEST) are a completely unseen evaluation set
  * final models for the official test are refit on all labelled days, thresholds stay the CV ones

Models: statistical engine (ours), Isolation Forest, Logistic Regression, Random Forest,
HistGradientBoosting, LightGBM, and an average of the statistical engine + LightGBM.

Outputs: reports/model_comparison.md, reports/model_comparison.json,
         submissions/y_pred_<model>.csv (official test), models/*.joblib, models/selected_model.json
"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.detect import SIGNALS, T_HIGH, detect, network_group_for  # noqa: E402
from pipeline.evaluate import metrics  # noqa: E402
from pipeline.splits import assign_split, split_windows  # noqa: E402

warnings.filterwarnings("ignore")
REAL = ROOT / "artifacts" / "features_train.csv"
AUG = ROOT / "artifacts" / "features_train_augmented.csv"
OFFICIAL = ROOT / "artifacts" / "features_test.csv"
TEMPLATE = ROOT / "Data/y_pred_template.csv"
REPORTS, SUBS, MODELS = ROOT / "reports", ROOT / "submissions", ROOT / "models"

# merchant-normalised features only: no merchant id, no date -> nothing to memorise
ML_FEATURES = list(SIGNALS) + [
    "log_count_ratio", "count_ratio_3d", "declined_rate_excess", "cancelled_rate_excess",
    "refunded_rate_excess", "share_above_ref_q75", "surprise_amount_low", "gap_excess_hours",
    "active_hours_ratio", "new_card_share_excess", "surprise_channel_low_max",
    "surprise_channel_declined_max", "is_weekend", "is_holiday"]
T_HIGH_GRID = [3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0]
SPLIT_TAG = {"TR": "train", "CV": "cv", "TE": "test"}


def supervised_models() -> dict:
    return {
        "Logistic Regression": make_pipeline(StandardScaler(), LogisticRegression(
            class_weight="balanced", max_iter=3000, C=0.5)),
        "Random Forest": RandomForestClassifier(
            n_estimators=400, min_samples_leaf=3, class_weight="balanced_subsample", random_state=42, n_jobs=-1),
        "HistGradientBoosting": HistGradientBoostingClassifier(
            max_depth=3, learning_rate=0.05, max_iter=300, l2_regularization=1.0,
            class_weight="balanced", random_state=42),
        "LightGBM": LGBMClassifier(
            n_estimators=300, learning_rate=0.05, num_leaves=15, min_child_samples=20, subsample=0.8,
            subsample_freq=1, colsample_bytree=0.8, class_weight="balanced", random_state=42, verbose=-1),
    }


# --------------------------------------------------------------------------- #
# data
# --------------------------------------------------------------------------- #
def labelled_rows(real_pred: pd.DataFrame, aug_pred: pd.DataFrame, windows: dict) -> pd.DataFrame:
    """Real merchants (from the real-only table) + virtual merchants of each window, each
    restricted to its own window's dates."""
    r = real_pred.copy()
    r["split"] = assign_split(r["date"], windows)
    r["source"] = "real"
    s = aug_pred[aug_pred["merchant_id"].str.startswith("SYN-")].copy()
    s["split"] = s["merchant_id"].str[4:6].map(SPLIT_TAG)
    s = s[assign_split(s["date"], windows) == s["split"]]
    s["source"] = "injected"
    keep = ["merchant_id", "date", "split", "source", "is_anomaly_true", "anomaly_score", "is_anomaly"] + ML_FEATURES
    out = pd.concat([r[keep], s[keep]], ignore_index=True)
    out["is_anomaly_true"] = out["is_anomaly_true"].fillna(0).astype(int)
    return out


def ep_f1(m: dict) -> float:
    p, r = m["episode_precision"], m["episode_recall"]
    return round(2 * p * r / (p + r), 3) if p + r else 0.0


def evaluate(df: pd.DataFrame) -> dict:
    m = metrics(df)
    m["accuracy"] = round((m["TP"] + m["TN"]) / max(m["days"], 1), 4)
    m["episode_f1"] = ep_f1(m)
    return m


def tune_threshold(cv: pd.DataFrame, score: np.ndarray) -> float:
    """Threshold maximising CV episode-F1 (ties -> the higher, more cautious threshold)."""
    cands = np.unique(np.round(np.quantile(score, np.linspace(0.50, 0.999, 200)), 6))
    best, best_t = (-1, -1), float(cands[-1])
    for t in cands:
        d = cv.assign(anomaly_score=score, is_anomaly=(score >= t).astype(int))
        m = evaluate(d)
        key = (m["episode_f1"], m["f1"])
        if key >= best:
            best, best_t = key, float(t)
    return best_t


# --------------------------------------------------------------------------- #
def main():
    for p in (REPORTS, SUBS, MODELS):
        p.mkdir(exist_ok=True)
    real = pd.read_csv(REAL)
    aug = pd.read_csv(AUG)
    aug["network_group"] = network_group_for(aug["merchant_id"])
    windows = split_windows(real["date"])
    print("windows:", windows)

    # ---------------- statistical engine: tune T_HIGH on CV ----------------
    stat_rows, cv_scores = {}, []
    for th in T_HIGH_GRID:
        rows = labelled_rows(detect(real, t_high=th), detect(aug, t_high=th), windows)
        stat_rows[th] = rows
        m = evaluate(rows[rows["split"] == "cv"])
        cv_scores.append({"T_HIGH": th, "cv_episode_f1": m["episode_f1"], "cv_f1": m["f1"],
                          "cv_episode_precision": m["episode_precision"], "cv_episode_recall": m["episode_recall"]})
    cv_scores = pd.DataFrame(cv_scores)
    best_th = float(cv_scores.sort_values(["cv_episode_f1", "cv_f1", "T_HIGH"]).iloc[-1]["T_HIGH"])
    base = stat_rows[T_HIGH]          # features are identical for every T_HIGH
    tr, cv, te = (base[base["split"] == s].copy() for s in ("train", "cv", "test"))
    X = lambda d: d[ML_FEATURES].fillna(0).to_numpy()
    print(f"statistical engine: T_HIGH tuned on CV = {best_th}")
    print(f"rows  train {len(tr)} ({int(tr.is_anomaly_true.sum())} anomaly days) | "
          f"cv {len(cv)} ({int(cv.is_anomaly_true.sum())}) | test {len(te)} ({int(te.is_anomaly_true.sum())})")

    results, scored = {}, {}
    stat = stat_rows[best_th]
    scored["Statistical engine (ours)"] = {s: stat[stat["split"] == s][["anomaly_score", "is_anomaly"]].reset_index(drop=True)
                                           for s in ("cv", "test")}
    results["Statistical engine (ours)"] = {"threshold": f"T_HIGH={best_th}", "kind": "unsupervised, no training labels"}

    # ---------------- Isolation Forest (unsupervised) ----------------
    iso = IsolationForest(n_estimators=400, random_state=42).fit(X(tr))
    lo, hi = np.percentile(-iso.score_samples(X(tr)), [0, 100])
    iso_score = lambda d: np.clip((-iso.score_samples(X(d)) - lo) / (hi - lo + 1e-9), 0, 1)
    t = tune_threshold(cv, iso_score(cv))
    scored["Isolation Forest"] = {s: pd.DataFrame({"anomaly_score": iso_score(d), "is_anomaly": (iso_score(d) >= t).astype(int)})
                                  for s, d in (("cv", cv), ("test", te))}
    results["Isolation Forest"] = {"threshold": round(t, 4), "kind": "unsupervised ML"}

    # ---------------- supervised models: fit on TRAIN only ----------------
    fitted = {}
    for name, model in supervised_models().items():
        model.fit(X(tr), tr["is_anomaly_true"])
        fitted[name] = model
        t = tune_threshold(cv, model.predict_proba(X(cv))[:, 1])
        scored[name] = {s: pd.DataFrame({"anomaly_score": model.predict_proba(X(d))[:, 1]})
                        .assign(is_anomaly=lambda x, t=t: (x["anomaly_score"] >= t).astype(int))
                        for s, d in (("cv", cv), ("test", te))}
        results[name] = {"threshold": round(t, 4), "kind": "supervised ML (trained on injected anomalies)"}

    # ---------------- hybrid: statistical engine + LightGBM ----------------
    hyb = {s: (scored["Statistical engine (ours)"][s]["anomaly_score"].to_numpy()
               + scored["LightGBM"][s]["anomaly_score"].to_numpy()) / 2 for s in ("cv", "test")}
    t = tune_threshold(cv, hyb["cv"])
    scored["Hybrid (statistical + LightGBM)"] = {s: pd.DataFrame({"anomaly_score": hyb[s], "is_anomaly": (hyb[s] >= t).astype(int)})
                                                 for s in ("cv", "test")}
    results["Hybrid (statistical + LightGBM)"] = {"threshold": round(t, 4), "kind": "average of both scores"}

    # ---------------- metrics ----------------
    table = []
    for name, sc in scored.items():
        for split, d in (("cv", cv), ("test", te)):
            dd = d.reset_index(drop=True).copy()
            dd["anomaly_score"], dd["is_anomaly"] = sc[split]["anomaly_score"].to_numpy(), sc[split]["is_anomaly"].to_numpy()
            parts = {"all": dd, "real": dd[dd["source"] == "real"], "injected": dd[dd["source"] == "injected"]} \
                if split == "test" else {"all": dd}
            for part, x in parts.items():
                m = evaluate(x)
                table.append({"model": name, "split": split, "rows": part, **{k: m[k] for k in [
                    "accuracy", "precision", "recall", "f1", "false_positive_rate", "pr_auc",
                    "episode_precision", "episode_recall", "episode_f1", "TP", "FP", "FN", "true_episodes", "predicted_episodes"]}})
    table = pd.DataFrame(table)
    cv_rank = table[(table["split"] == "cv")].sort_values(["episode_f1", "f1"], ascending=False)
    winner = cv_rank.iloc[0]["model"]
    print("\nCV ranking (decides the winner):")
    print(cv_rank[["model", "episode_f1", "f1", "episode_precision", "episode_recall"]].to_string(index=False))
    print(f"\nWINNER (chosen on CV, before looking at test): {winner}")

    # ---------------- official test: refit on ALL labelled days, CV thresholds ----------------
    off = pd.read_csv(OFFICIAL)
    tpl = pd.read_csv(TEMPLATE)[["merchant_id", "date"]]
    off_stat = detect(off, t_high=best_th)
    off_rows = tpl.merge(off_stat, on=["merchant_id", "date"], how="left")
    all_lab = pd.concat([tr, cv, te], ignore_index=True)
    Xoff = off_rows[ML_FEATURES].fillna(0).to_numpy()
    subs = {"Statistical engine (ours)": (off_rows["anomaly_score"].to_numpy(), off_rows["is_anomaly"].to_numpy())}
    iso_f = IsolationForest(n_estimators=400, random_state=42).fit(X(all_lab))
    lo, hi = np.percentile(-iso_f.score_samples(X(all_lab)), [0, 100])   # the refit model's own range
    s_iso = np.clip((-iso_f.score_samples(Xoff) - lo) / (hi - lo + 1e-9), 0, 1)
    subs["Isolation Forest"] = (s_iso, (s_iso >= results["Isolation Forest"]["threshold"]).astype(int))
    final_models = {"Isolation Forest": iso_f}
    for name, model in supervised_models().items():
        model.fit(X(all_lab), all_lab["is_anomaly_true"])
        final_models[name] = model
        s = model.predict_proba(Xoff)[:, 1]
        subs[name] = (s, (s >= results[name]["threshold"]).astype(int))
    s_h = (subs["Statistical engine (ours)"][0] + subs["LightGBM"][0]) / 2
    subs["Hybrid (statistical + LightGBM)"] = (s_h, (s_h >= results["Hybrid (statistical + LightGBM)"]["threshold"]).astype(int))

    official = []
    win_flags = subs[winner][1].astype(bool)
    for name, (s, f) in subs.items():
        slug = name.split(" (")[0].lower().replace(" ", "_")
        out = tpl.assign(is_anomaly=f.astype(int), anomaly_score=np.round(s, 4))
        out.to_csv(SUBS / f"y_pred_{slug}.csv", index=False)
        ff = f.astype(bool)
        eps = metrics(out.assign(is_anomaly_true=out["is_anomaly"]))["predicted_episodes"]
        official.append({"model": name, "flagged_rows": int(ff.sum()), "flagged_%": round(100 * ff.mean(), 1),
                         "episodes": eps,
                         "agreement_with_winner_%": round(100 * (ff == win_flags).mean(), 1),
                         "nov01_holiday_flags": int(ff[off_rows["date"].eq("2026-11-01")].sum()),
                         "nov05_ecom_incident_flags": int(ff[off_rows["date"].eq("2026-11-05")].sum()),
                         "file": f"submissions/y_pred_{slug}.csv"})
    official = pd.DataFrame(official)

    # ---------------- save models + selection ----------------
    for name, mdl in final_models.items():
        joblib.dump({"name": name, "estimator": mdl, "features": ML_FEATURES, "threshold": results[name]["threshold"],
                     "iso_range": (lo, hi) if name == "Isolation Forest" else None},
                    MODELS / f"{name.lower().replace(' ', '_')}.joblib")
    selected = {"name": winner, "t_high": best_th,
                "threshold": results[winner]["threshold"] if winner != "Statistical engine (ours)" else None,
                "chosen_by": "CV episode-F1 (ties: CV day-F1)", "windows": windows}
    (MODELS / "selected_model.json").write_text(json.dumps(selected, indent=2))

    # ---------------- report ----------------
    def md(df):
        cols = list(df.columns)
        return "\n".join(["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] +
                         ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False)])

    keycols = ["model", "accuracy", "precision", "recall", "f1", "pr_auc", "episode_precision", "episode_recall", "episode_f1", "FP", "FN"]
    rep = f"""# Model comparison - chronological 60 / 20 / 20 split (no leakage)

| split | dates | used for |
|---|---|---|
| train | {windows['train'][0]} -> {windows['train'][1]} | fitting the models |
| cv | {windows['cv'][0]} -> {windows['cv'][1]} | tuning each model's threshold, choosing the winner |
| test | {windows['test'][0]} -> {windows['test'][1]} | final report only (contains all 7 real labelled episodes) |

Rows: train {len(tr)} ({int(tr.is_anomaly_true.sum())} anomaly days, all injected) - cv {len(cv)} ({int(cv.is_anomaly_true.sum())}, all injected) - test {len(te)} ({int(te.is_anomaly_true.sum())}: {int(te[te.source=='real'].is_anomaly_true.sum())} real + {int(te[te.source=='injected'].is_anomaly_true.sum())} injected).

Accuracy is shown because it was asked for, but with ~2-6% anomalous days a model that never alerts
already scores ~95%: precision, recall, F1 and **episode precision** (the official cap is 0.40) matter.

## 1. CV results (used to choose)
{md(cv_rank[keycols])}

Statistical engine threshold search on CV:
{md(cv_scores)}

**Winner chosen on CV: {winner}**

## 2. TEST results - REAL labelled anomalies (the 7 real episodes, never seen by any choice)
{md(table[(table.split=='test') & (table.rows=='real')].sort_values('episode_f1', ascending=False)[keycols])}

## 3. TEST results - injected anomalies (types absent from y_train)
{md(table[(table.split=='test') & (table.rows=='injected')].sort_values('episode_f1', ascending=False)[keycols])}

## 4. Official Data/X_test_transactions.csv (no labels: accuracy cannot be measured)
Each model refit on all labelled days with its CV threshold. What can be compared: how much each
model flags, whether it respects the Nov 1 holiday, whether it sees the Nov 5 E-commerce incident
(63/148 E-commerce payments declined network-wide, confirmed by the client to count per merchant).
{md(official)}

## 5. Blind spots (what this validation cannot capture)
- **Public holidays**: none in the labelled period, so `is_holiday` is always 0 for the trained models;
  they never learned that a holiday lowers everyone's activity. The statistical engine handles it by
  design (volume judged relative to the whole network that day). Nov 1 is in the official test.
- **New merchants**: all 35 labelled merchants exist from day 1. Warm-up / category-peer references
  are only tested in simulation (MER-6060 starts on Nov 3 in the official test).
- **Real multi-merchant incidents**: none labelled; only injected outages were measured.
- **Gradual drift**: a slow decline over weeks moves the 28-day reference with it and may never alarm.
- **Small real sample**: 7 real episodes, all between Oct 17 and Oct 24 (one episode = ~14 points).
- **Supervised models learn only injected anomalies**: train / cv contain no real anomaly, so their
  view of an anomaly is shaped by our injection rules.
"""
    (REPORTS / "model_comparison.md").write_text(rep, encoding="utf-8")
    json.dump({"windows": windows, "winner": winner, "t_high": best_th, "thresholds": results,
               "table": table.to_dict("records"), "official": official.to_dict("records")},
              open(REPORTS / "model_comparison.json", "w"), indent=2, default=str)
    print(rep)


if __name__ == "__main__":
    main()
