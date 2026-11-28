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
from models.ensemble import COMPONENTS, FEATURES, FUSED, RankEnsemble, final_score
from models.logistic import LogisticModel
from models.metrics import FALSE_ALARM_WEIGHT, evaluate, tune_threshold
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
# Round 3 (audit/PREREGISTRATION.md): decision layer grid. cont_gap -1 = the learned layers never continue an
# episode; e_min 99 = they never open one (statistical engine alone).
CONT_GAPS = [-1.0, 0.0, 0.01, 0.02, 0.04]
E_MINS = [0.0, 1.5, 2.0, 2.5, 99.0]
OBJECTIVE_K = ("episode_f1_k", "f1_k")
# One alert level per anomaly family, chosen by audit/bruteforce_levels.py on CV (false alarms x4), confirmed on
# the test window (audit/round3_bruteforce_levels.json): network 3.0, every other family the shared T_HIGH.
FAMILY_LEVELS = {"network": 3.0}
PR_TIE = 0.005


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
    """R4 (round 3): fusion weights = the plain combination of percentile ranks with the highest CV PR-AUC
    (the score is used for ranking); within 0.005 -> fewer components. The 0.1-simplex grid is dropped
    (it tuned 2 free weights on about 40 CV episodes)."""
    r_cv = ens.ranks(cv)
    cands = []
    short = {"statistical": "S", "logistic": "L", "autoencoder": "A"}
    for n in (1, 2, 3):
        for combo in itertools.combinations(COMPONENTS, n):
            w = {k: (1.0 if k in combo else 0.0) for k in COMPONENTS}
            s = ens.combine(r_cv, w)
            cands.append({"name": "+".join(short[k] for k in combo), "complexity": n, "weights": w,
                          "cv_pr_auc": round(float(average_precision_score(cv["is_anomaly_true"], s)), 4)})
    top = max(c["cv_pr_auc"] for c in cands)
    tied = [c for c in cands if c["cv_pr_auc"] >= top - PR_TIE]
    chosen = min(tied, key=lambda c: (c["complexity"], -c["cv_pr_auc"]))
    return {"candidates": cands, "tied": [c["name"] for c in tied], "chosen": chosen}


def select_decision(ens: RankEnsemble, cv: pd.DataFrame) -> dict:
    """R5 (round 3): decision layer (models/ensemble.layered_flags + trap layer) chosen on CV with every false
    alarm weighted FALSE_ALARM_WEIGHT times (metrics.py): best episode-F1_k, then F1_k; ties -> the more
    cautious rule (higher e_min, then smaller cont_gap)."""
    s = ens.combine(ens.ranks(cv))
    rows = []
    for gap in CONT_GAPS:
        for e in E_MINS:
            dec = {"mode": "layered", "cont_gap": gap, "e_min": e}
            t = tune_threshold(cv, s, flagger=lambda sc, tt, dec=dec: ens.flags(cv, sc, tt, decision=dec),
                               objective=OBJECTIVE_K)
            f = ens.flags(cv, s, t, decision=dec)
            m = evaluate(cv.assign(anomaly_score=final_score(s, f), is_anomaly=f))
            rows.append({"cont_gap": gap, "e_min": e, "threshold": round(t, 6),
                         **{k: m[k] for k in ["episode_f1_k", "f1_k", "episode_f1", "f1", "episode_precision",
                                              "episode_recall", "precision", "recall", "FP", "false_episodes", "pr_auc"]}})
    table = pd.DataFrame(rows)
    best = table.sort_values(["episode_f1_k", "f1_k", "e_min", "cont_gap"], ascending=[False, False, False, True]).iloc[0]
    chosen = {"decision": {"mode": "layered", "cont_gap": float(best["cont_gap"]), "e_min": float(best["e_min"])},
              "threshold": float(best["threshold"])}
    return {"table": table.to_dict("records"), "chosen": chosen}


def train_model(data: dict) -> tuple[RankEnsemble, dict, pd.DataFrame]:
    """Steps 5-8. Returns the fitted ensemble, the results and the scored evaluation rows.
    Also stores the labelled rows and daily tables used in data["rows"], data["daily_used"].
    """
    windows = data["windows"]
    sel = {"engine": select_engine(data)}
    phi, t_high = sel["engine"]["chosen_phi"], sel["engine"]["t_high"]
    real, aug = daily_tables(data, phi)
    levels = {"default": t_high, **FAMILY_LEVELS}
    stat = StatisticalModel(t_high=levels, dispersion=phi)
    rows = labelled_rows(stat.predict(real), stat.predict(aug), windows)
    data["rows"], data["daily_used"] = rows, {"real": real, "augmented": aug, "dispersion": phi}
    tr, cv, te = (rows[rows["split"] == s].reset_index(drop=True) for s in ("train", "cv", "test"))

    sel["logistic_C"] = select_lr_c(tr, cv)
    sel["autoencoder"] = select_ae(tr, cv)
    ae_t, ae_e = sel["autoencoder"]["chosen"]
    ens = RankEnsemble(FEATURES, t_high=levels, dispersion=phi, lr_C=sel["logistic_C"]["chosen"],
                       ae_transform=ae_t, ae_error=ae_e).fit(tr)
    sel["fusion"] = select_fusion(ens, cv)
    ens.weights = sel["fusion"]["chosen"]["weights"]
    sel["decision"] = select_decision(ens, cv)
    ens.decision, ens.threshold = sel["decision"]["chosen"]["decision"], sel["decision"]["chosen"]["threshold"]
    s_cv = ens.combine(ens.ranks(cv))
    old_t = tune_threshold(cv, s_cv, flagger=lambda sc, t: ens.flags(cv, sc, t, decision=FUSED))

    sets = {"cv": cv, "test_real": te[te["source"] == "real"].reset_index(drop=True),
            "test_injected": te[te["source"] == "injected"].reset_index(drop=True)}
    cv_ranks = ens.ranks(cv)
    comp_thr = {k: tune_threshold(cv, cv_ranks[k]) for k in ("logistic", "autoencoder")}

    results, comp_rows, scored, vetoes = {}, [], [], {}
    for name, d in sets.items():
        score = ens.score(d)
        f, veto = ens.flags(d, score, with_reason=True)
        dd = d.assign(stat_score=d["anomaly_score"], stat_flag=d["is_anomaly"],
                      anomaly_score=ens.output_score(score, f, d), is_anomaly=f, trap_veto=veto)
        results[name] = evaluate(dd)
        vetoes[name] = pd.Series(veto[veto != ""], dtype=object).value_counts().to_dict()
        scored.append(dd.assign(set=name))
        r = ens.ranks(d)
        for k in COMPONENTS:
            flag = d["is_anomaly"].to_numpy() if k == "statistical" else (r[k] >= comp_thr[k]).astype(int)
            comp_rows.append({"set": name, "model": k, **evaluate(d.assign(anomaly_score=r[k], is_anomaly=flag))})
        comp_rows.append({"set": name, "model": "OLD_RULE (fused score >= threshold + holiday guard)",
                          **evaluate(d.assign(anomaly_score=score, is_anomaly=ens.flags(d, score, old_t, decision=FUSED)))})
        comp_rows.append({"set": name, "model": "ENSEMBLE", **results[name]})
    scored = pd.concat(scored, ignore_index=True)

    inj = scored[(scored["set"] == "test_injected") & (scored["is_anomaly_true"] == 1)]
    by_type = inj.groupby("anomaly_type_true").agg(days=("is_anomaly", "size"), detected=("is_anomaly", "sum"))
    by_type["recall"] = (by_type["detected"] / by_type["days"]).round(2)
    benign = scored[(scored["set"] == "test_injected") & (scored["benign"] == 1)]

    info = {"windows": windows, "t_high": t_high, "dispersion": phi, "threshold": round(ens.threshold, 4),
            "weights": ens.weights, "decision": ens.decision, "false_alarm_weight": FALSE_ALARM_WEIGHT,
            "old_rule_threshold": round(old_t, 4), "trap_vetoes": vetoes,
            "logistic_C": ens.logistic.C, "autoencoder": {"transform": ae_t, "error": ae_e},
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
        ax.set_title(f"{titles.get(name, name)}\nF1 {m['f1']} | episode F1 {m['episode_f1']}", fontsize=10)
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
    from train_priority import fit_and_save  # after detection is final: learns the priority score, reads no test label
    fit_and_save(data, ens)
    print("saved: models/saved/priority.joblib, outputs/priority.json (priority score, models/priority.py)")
    plot_confusions(info["metrics"], OUT / "confusion_matrices.png")
    s = info["selection"]
    print(f"R1 engine: {s['engine']['chosen_model']} (phi_hat {s['engine']['phi_hat']}) | "
          f"CV ep-F1 {[(k, v['t_high'], v['cv_episode_f1']) for k, v in s['engine']['candidates'].items()]}")
    print(f"R2 LR C: {s['logistic_C']['chosen']}  {s['logistic_C']['cv_pr_auc']}")
    print(f"R3 AE: {s['autoencoder']['chosen']}  {s['autoencoder']['cv_pr_auc']}")
    print("R4 fusion candidates (CV PR-AUC):")
    print(pd.DataFrame(s["fusion"]["candidates"])[["name", "weights", "cv_pr_auc"]].to_string(index=False))
    print(f"   tied: {s['fusion']['tied']} -> chosen {s['fusion']['chosen']['name']} {s['fusion']['chosen']['weights']}")
    print(f"R5 decision layer (CV, false alarms x{FALSE_ALARM_WEIGHT}):")
    print(pd.DataFrame(s["decision"]["table"]).sort_values("episode_f1_k", ascending=False).head(8).to_string(index=False))
    print(f"   chosen {info['decision']} threshold {info['threshold']} (old rule threshold {info['old_rule_threshold']})")
    table = pd.DataFrame(info["metrics"]).T[["TP", "FP", "FN", "TN", "precision", "recall", "f1", "false_positive_rate",
                                             "pr_auc", "roc_auc", "episode_precision", "episode_recall", "episode_f1",
                                             "episode_f1_k"]]
    print(f"T_HIGH {info['t_high']} | threshold {info['threshold']}")
    print(table.to_string())
    print("trap vetoes:", info["trap_vetoes"])
    print(f"benign days flagged: {info['benign']}")
    print("saved: models/saved/ensemble.joblib, outputs/results.json, outputs/confusion_matrices.png")


if __name__ == "__main__":
    main()
