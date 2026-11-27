"""Clean -> inject -> daily features -> CV selection -> train -> evaluate -> save.

    python train.py [--force]
"""
from __future__ import annotations

import argparse
import itertools
import json
import subprocess
import sys
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from data.cleaning import clean
from data.daily_features import build_daily
from data.injection import add_network_world
from data.splits import assign_split, split_windows, windows_arg
from models.autoencoder import AutoencoderModel
from models.ensemble import COMPONENTS, FEATURES, RankEnsemble
from models.logistic import LogisticModel
from models.metrics import evaluate, tune_threshold
from models.statistical import StatisticalModel

warnings.filterwarnings("ignore")
RAW, WORK, SAVED, OUT = ROOT / "data" / "raw", ROOT / "outputs" / "work", ROOT / "models" / "saved", ROOT / "outputs"
SEED = 42
SPLIT_TAG = {"TR": "train", "CV": "cv", "TE": "test"}
T_HIGH_GRID = [3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0]
LR_C_GRID = [0.01, 0.03, 0.1, 0.3, 1.0, 3.0]
AE_VARIANTS = [("standard", "mean"), ("signed_log", "mean"), ("signed_log", "normalized")]
TIE = 0.01
AE_TIE = 0.005
MIN_HISTORY_FOR_DISPERSION = 14


def prepare(force: bool = False) -> dict:
    """Steps 1-4 (Poisson daily tables). Returns the daily tables (real, augmented), labels and windows."""
    WORK.mkdir(parents=True, exist_ok=True)
    labels_path = RAW / "y_train_labels.csv"
    labels = pd.read_csv(labels_path)
    windows = split_windows(labels["date"])
    if force:
        for p in WORK.glob("daily_*phi*.csv"):
            p.unlink()

    clean_path = WORK / "X_train_clean.csv"
    if force or not clean_path.exists():
        print("1/4 cleaning ...", flush=True)
        df, rep = clean(pd.read_csv(RAW / "X_train_transactions.csv"))
        df.to_csv(clean_path, index=False)
        clean_path.with_suffix(".report.json").write_text(json.dumps(rep, indent=2, default=str))

    aug_dir = WORK / "augmented_v2"
    if force or not (aug_dir / "X_train_augmented.csv").exists():
        print("2/4 injecting anomalies (v2) ...", flush=True)
        subprocess.run([sys.executable, str(ROOT / "data" / "injection.py"), "--tx", str(clean_path),
                        "--labels", str(labels_path), "--out", str(aug_dir), "--per-type", "6",
                        "--systemic-events", "2", "--seed", str(SEED), "--windows", windows_arg(windows),
                        "--mode", "v2"], check=True, cwd=ROOT, stdout=subprocess.DEVNULL)

    real_path, aug_path = WORK / "daily_train.csv", WORK / "daily_train_augmented.csv"
    if force or not real_path.exists():
        print("3/4 daily aggregation (real) ...", flush=True)
        build_daily(pd.read_csv(clean_path), str(labels_path), labels).to_csv(real_path, index=False)
    if force or not aug_path.exists():
        print("4/4 daily aggregation (augmented) ...", flush=True)
        aug_lab_path = aug_dir / "y_train_augmented.csv"
        build_daily(pd.read_csv(aug_dir / "X_train_augmented.csv"), str(aug_lab_path),
                    pd.read_csv(aug_lab_path)).to_csv(aug_path, index=False)
    return {"real": pd.read_csv(real_path), "augmented": add_network_world(pd.read_csv(aug_path)),
            "labels": labels, "windows": windows}


def daily_tables(data: dict, phi: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily tables built with count dispersion phi (1 = the Poisson tables from prepare)."""
    if phi <= 1.0:
        return data["real"], data["augmented"]
    tag = f"{phi:.3f}".replace(".", "p")
    rp, ap = WORK / f"daily_train_phi{tag}.csv", WORK / f"daily_train_augmented_phi{tag}.csv"
    if not rp.exists():
        print(f"    daily aggregation (real, dispersion {phi}) ...", flush=True)
        build_daily(pd.read_csv(WORK / "X_train_clean.csv"), str(RAW / "y_train_labels.csv"), data["labels"],
                    dispersion=phi).to_csv(rp, index=False)
    if not ap.exists():
        print(f"    daily aggregation (augmented, dispersion {phi}) ...", flush=True)
        aug_dir = WORK / "augmented_v2"
        build_daily(pd.read_csv(aug_dir / "X_train_augmented.csv"), str(aug_dir / "y_train_augmented.csv"),
                    pd.read_csv(aug_dir / "y_train_augmented.csv"), dispersion=phi).to_csv(ap, index=False)
    return pd.read_csv(rp), add_network_world(pd.read_csv(ap))


def labelled_rows(det_real: pd.DataFrame, det_aug: pd.DataFrame, windows: dict) -> pd.DataFrame:
    """Real merchant-days + virtual (injected) merchant-days, each restricted to its own window."""
    r = det_real.copy()
    r["split"], r["source"] = assign_split(r["date"], windows), "real"
    s = det_aug[det_aug["merchant_id"].str.startswith("SYN-")].copy()
    s["split"] = s["merchant_id"].str[4:6].map(SPLIT_TAG)
    s = s[assign_split(s["date"], windows) == s["split"]]
    s["source"] = "injected"
    out = pd.concat([r, s], ignore_index=True)
    out["is_anomaly_true"] = out["is_anomaly_true"].fillna(0).astype(int)
    out["benign"] = out.get("episode_id_true", pd.Series("", index=out.index)).fillna("").astype(str) \
        .str.startswith("BENIGN").astype(int)
    return out


def estimate_dispersion(real: pd.DataFrame, windows: dict) -> float:
    """Pearson dispersion of daily counts vs the reference, TRAIN-window real normal active days
    with >= 14 days of history (R1).
    """
    lo, hi = windows["train"]
    d = real[real["date"].between(lo, hi) & real["is_anomaly"].fillna(0).eq(0) & real["tx_count"].gt(0)
             & real["history_days"].ge(MIN_HISTORY_FOR_DISPERSION)]
    mu = d["expected_count"].clip(lower=0.5)
    return round(max(float(((d["tx_count"] - mu) ** 2 / mu).mean()), 1.0), 3)


def tune_t_high(real: pd.DataFrame, aug: pd.DataFrame, windows: dict, phi: float) -> tuple[float, pd.DataFrame]:
    rows = []
    for th in T_HIGH_GRID:
        stat = StatisticalModel(t_high=th, dispersion=phi)
        lr = labelled_rows(stat.predict(real), stat.predict(aug), windows)
        m = evaluate(lr[lr["split"] == "cv"])
        rows.append({"T_HIGH": th, "cv_episode_f1": m["episode_f1"], "cv_f1": m["f1"]})
    table = pd.DataFrame(rows)
    return float(table.sort_values(["cv_episode_f1", "cv_f1", "T_HIGH"]).iloc[-1]["T_HIGH"]), table


def select_engine(data: dict) -> dict:
    """R1: Poisson vs negative binomial (phi estimated on train), each with its own CV-tuned T_HIGH."""
    phi_hat = estimate_dispersion(data["real"], data["windows"])
    cands = {}
    for phi in sorted({1.0, phi_hat}):
        real, aug = daily_tables(data, phi)
        th, table = tune_t_high(real, aug, data["windows"], phi)
        best = table[table["T_HIGH"] == th].iloc[0]
        cands[phi] = {"t_high": th, "cv_episode_f1": float(best["cv_episode_f1"]), "cv_f1": float(best["cv_f1"]),
                      "t_high_table": table.to_dict("records")}
    use_nb = phi_hat > 1.0 and cands[phi_hat]["cv_episode_f1"] >= cands[1.0]["cv_episode_f1"] - TIE
    phi = phi_hat if use_nb else 1.0
    return {"phi_hat": phi_hat, "candidates": {str(k): v for k, v in cands.items()}, "chosen_phi": phi,
            "chosen_model": "negative binomial" if use_nb else "Poisson", "t_high": cands[phi]["t_high"],
            "t_high_table": cands[phi]["t_high_table"]}


def select_lr_c(tr: pd.DataFrame, cv: pd.DataFrame) -> dict:
    """R2: logistic regression C with the highest CV PR-AUC."""
    res = {}
    for C in LR_C_GRID:
        s = LogisticModel(FEATURES, C=C).fit(tr, tr["is_anomaly_true"]).score(cv)
        res[C] = round(float(average_precision_score(cv["is_anomaly_true"], s)), 4)
    return {"cv_pr_auc": {str(k): v for k, v in res.items()}, "chosen": max(res, key=lambda c: (res[c], -c))}


def select_ae(tr: pd.DataFrame, cv: pd.DataFrame) -> dict:
    """R3: autoencoder variant with the highest CV PR-AUC; within 0.005 -> the simpler (earlier) one."""
    normal = tr[tr["is_anomaly_true"] == 0]
    res = {}
    for t, e in AE_VARIANTS:
        s = AutoencoderModel(FEATURES, transform=t, error=e).fit(normal).score(cv)
        res[(t, e)] = round(float(average_precision_score(cv["is_anomaly_true"], s)), 4)
    best = max(res.values())
    chosen = next(v for v in AE_VARIANTS if res[v] >= best - AE_TIE)
    return {"cv_pr_auc": {f"{t}/{e}": v for (t, e), v in res.items()}, "chosen": list(chosen)}


def select_fusion(ens: RankEnsemble, cv: pd.DataFrame) -> dict:
    """R4: rank-fusion candidates on CV; best CV episode-F1, ties (0.01) -> fewest free parameters."""
    r_cv = ens.ranks(cv)
    guard = lambda s, t: ens.flags(cv, s, t)

    def run(w):
        s = ens.combine(r_cv, w)
        t = tune_threshold(cv, s, flagger=guard)
        m = evaluate(cv.assign(anomaly_score=s, is_anomaly=ens.flags(cv, s, t)))
        return t, m

    cands = []
    short = {"statistical": "S", "logistic": "L", "autoencoder": "A"}
    for n in (1, 2, 3):
        for combo in itertools.combinations(COMPONENTS, n):
            w = {k: (1.0 if k in combo else 0.0) for k in COMPONENTS}
            t, m = run(w)
            cands.append({"name": "+".join(short[k] for k in combo), "complexity": n, "weights": w, "threshold": t,
                          "cv_episode_f1": m["episode_f1"], "cv_pr_auc": m["pr_auc"], "cv_f1": m["f1"]})
    best_w = None
    for w1 in np.arange(0, 1.01, 0.1):
        for w2 in np.arange(0, 1.01 - w1, 0.1):
            w = dict(zip(COMPONENTS, (round(w1, 1), round(w2, 1), round(1 - w1 - w2, 1))))
            t, m = run(w)
            key = (m["episode_f1"], m["pr_auc"])
            if best_w is None or key > best_w[0]:
                best_w = (key, w, t, m)
    _, w, t, m = best_w
    cands.append({"name": "W*", "complexity": 4, "weights": w, "threshold": t,
                  "cv_episode_f1": m["episode_f1"], "cv_pr_auc": m["pr_auc"], "cv_f1": m["f1"]})
    top = max(c["cv_episode_f1"] for c in cands)
    tied = [c for c in cands if c["cv_episode_f1"] >= top - TIE]
    chosen = min(tied, key=lambda c: (c["complexity"], -c["cv_pr_auc"]))
    return {"candidates": cands, "tied": [c["name"] for c in tied], "chosen": chosen}


def train_model(data: dict) -> tuple[RankEnsemble, dict, pd.DataFrame]:
    """Steps 5-8. Returns the fitted ensemble, the results and the scored evaluation rows.
    Also stores the labelled rows and daily tables used in data["rows"], data["daily_used"].
    """
    windows = data["windows"]
    sel = {"engine": select_engine(data)}
    phi, t_high = sel["engine"]["chosen_phi"], sel["engine"]["t_high"]
    real, aug = daily_tables(data, phi)
    stat = StatisticalModel(t_high=t_high, dispersion=phi)
    rows = labelled_rows(stat.predict(real), stat.predict(aug), windows)
    data["rows"], data["daily_used"] = rows, {"real": real, "augmented": aug, "dispersion": phi}
    tr, cv, te = (rows[rows["split"] == s].reset_index(drop=True) for s in ("train", "cv", "test"))

    sel["logistic_C"] = select_lr_c(tr, cv)
    sel["autoencoder"] = select_ae(tr, cv)
    ae_t, ae_e = sel["autoencoder"]["chosen"]
    ens = RankEnsemble(FEATURES, t_high=t_high, dispersion=phi, lr_C=sel["logistic_C"]["chosen"],
                       ae_transform=ae_t, ae_error=ae_e).fit(tr)
    sel["fusion"] = select_fusion(ens, cv)
    ens.weights, ens.threshold = sel["fusion"]["chosen"]["weights"], sel["fusion"]["chosen"]["threshold"]

    sets = {"cv": cv, "test_real": te[te["source"] == "real"].reset_index(drop=True),
            "test_injected": te[te["source"] == "injected"].reset_index(drop=True)}
    cv_ranks = ens.ranks(cv)
    comp_thr = {k: tune_threshold(cv, cv_ranks[k]) for k in ("logistic", "autoencoder")}

    results, comp_rows, scored = {}, [], []
    for name, d in sets.items():
        score = ens.score(d)
        dd = d.assign(stat_score=d["anomaly_score"], stat_flag=d["is_anomaly"],
                      anomaly_score=score, is_anomaly=ens.flags(d, score))
        results[name] = evaluate(dd)
        scored.append(dd.assign(set=name))
        r = ens.ranks(d)
        for k in COMPONENTS:
            flag = d["is_anomaly"].to_numpy() if k == "statistical" else (r[k] >= comp_thr[k]).astype(int)
            comp_rows.append({"set": name, "model": k, **evaluate(d.assign(anomaly_score=r[k], is_anomaly=flag))})
        comp_rows.append({"set": name, "model": "ENSEMBLE", **results[name]})
    scored = pd.concat(scored, ignore_index=True)

    inj = scored[(scored["set"] == "test_injected") & (scored["is_anomaly_true"] == 1)]
    by_type = inj.groupby("anomaly_type_true").agg(days=("is_anomaly", "size"), detected=("is_anomaly", "sum"))
    by_type["recall"] = (by_type["detected"] / by_type["days"]).round(2)
    benign = scored[(scored["set"] == "test_injected") & (scored["benign"] == 1)]

    info = {"windows": windows, "t_high": t_high, "dispersion": phi, "threshold": round(ens.threshold, 4),
            "weights": ens.weights, "logistic_C": ens.logistic.C, "autoencoder": {"transform": ae_t, "error": ae_e},
            "component_thresholds": {k: round(v, 4) for k, v in comp_thr.items()}, "features": FEATURES,
            "rows": {k: {"days": len(v), "anomaly_days": int(v["is_anomaly_true"].sum())} for k, v in sets.items()},
            "autoencoder_training": {"rows": int((tr["is_anomaly_true"] == 0).sum()), "anomalies": 0,
                                     "benign_hard_negatives": int(tr.loc[tr["is_anomaly_true"] == 0, "benign"].sum())},
            "metrics": results, "components": comp_rows,
            "recall_by_type": by_type.reset_index().rename(columns={"anomaly_type_true": "anomaly_type"}).to_dict("records"),
            "benign": {"days": len(benign), "flagged": int(benign["is_anomaly"].sum())},
            "t_high_table": sel["engine"]["t_high_table"], "selection": sel,
            "logistic_coefficients": ens.logistic.coefficients().round(3).to_dict()}
    return ens, info, scored


def plot_confusions(metrics: dict, path: Path | None = None):
    import matplotlib
    if path is not None:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    titles = {"cv": "CV (injected v2)", "test_real": "TEST - real anomalies", "test_injected": "TEST - injected (+ benign)"}
    fig, axes = plt.subplots(1, len(metrics), figsize=(5 * len(metrics), 4.3))
    for ax, (name, m) in zip(np.atleast_1d(axes), metrics.items()):
        cm = np.array([[m["TP"], m["FN"]], [m["FP"], m["TN"]]])
        ax.imshow(cm / cm.sum(axis=1, keepdims=True), cmap="Blues", vmin=0, vmax=1)
        for i in range(2):
            for j in range(2):
                frac = cm[i, j] / max(cm[i].sum(), 1)
                ax.text(j, i, f"{cm[i, j]}\n({frac:.0%})", ha="center", va="center",
                        color="white" if frac > 0.6 else "black", fontsize=12)
        ax.set_xticks([0, 1], ["anomaly", "normal"])
        ax.set_yticks([0, 1], ["anomaly", "normal"])
        ax.set_xlabel("predicted")
        ax.set_ylabel("actual")
        ax.set_title(f"{titles.get(name, name)}\nF1 {m['f1']} Â· episode F1 {m['episode_f1']}", fontsize=10)
    fig.suptitle("Ensemble - confusion matrices (merchant-days)")
    fig.tight_layout()
    if path is not None:
        fig.savefig(path, dpi=130)
        plt.close(fig)
    return fig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="rebuild cleaned / injected / daily files")
    a = ap.parse_args()
    data = prepare(a.force)
    print("selecting + training (CV only) ...", flush=True)
    ens, info, _ = train_model(data)
    SAVED.mkdir(parents=True, exist_ok=True)
    joblib.dump(ens, SAVED / "ensemble.joblib")
    (OUT / "results.json").write_text(json.dumps(info, indent=2, default=str))
    plot_confusions(info["metrics"], OUT / "confusion_matrices.png")
    s = info["selection"]
    print(f"R1 engine: {s['engine']['chosen_model']} (phi_hat {s['engine']['phi_hat']}) | "
          f"CV ep-F1 {[(k, v['t_high'], v['cv_episode_f1']) for k, v in s['engine']['candidates'].items()]}")
    print(f"R2 LR C: {s['logistic_C']['chosen']}  {s['logistic_C']['cv_pr_auc']}")
    print(f"R3 AE: {s['autoencoder']['chosen']}  {s['autoencoder']['cv_pr_auc']}")
    print("R4 fusion candidates (CV):")
    print(pd.DataFrame(s["fusion"]["candidates"])[["name", "weights", "cv_episode_f1", "cv_pr_auc", "cv_f1"]].to_string(index=False))
    print(f"   tied: {s['fusion']['tied']} -> chosen {s['fusion']['chosen']['name']} {s['fusion']['chosen']['weights']}")
    table = pd.DataFrame(info["metrics"]).T[["TP", "FP", "FN", "TN", "precision", "recall", "f1", "false_positive_rate",
                                             "pr_auc", "roc_auc", "episode_precision", "episode_recall", "episode_f1"]]
    print(f"T_HIGH {info['t_high']} | threshold {info['threshold']}")
    print(table.to_string())
    print(f"benign days flagged: {info['benign']}")
    print("saved: models/saved/ensemble.joblib, outputs/results.json, outputs/confusion_matrices.png")


if __name__ == "__main__":
    main()
