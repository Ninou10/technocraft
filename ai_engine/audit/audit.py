"""Empirical audit of the trained pipeline -> audit/audit_results.json.

    python audit/audit.py
"""
from __future__ import annotations

import itertools
import json
import sys
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data.daily_features import build_daily
from models.ensemble import COMPONENTS, FEATURES
from models.metrics import evaluate, tune_threshold
from models.statistical import StatisticalModel
from train import WORK, daily_tables, labelled_rows, prepare

warnings.filterwarnings("ignore")
OUT = Path(__file__).resolve().parent
R: dict = {}


def full_metrics(d: pd.DataFrame) -> dict:
    m = evaluate(d)
    y = d["is_anomaly_true"].astype(int)
    m["roc_auc"] = round(float(roc_auc_score(y, d["anomaly_score"])), 3) if 0 < y.sum() < len(y) else None
    return m


def main():
    data = prepare()
    ens = joblib.load(ROOT / "models" / "saved" / "ensemble.joblib")
    info = json.loads((ROOT / "outputs" / "results.json").read_text())
    phi = getattr(ens, "dispersion", 1.0)
    real_d, aug_d = daily_tables(data, phi)
    data = {**data, "real": real_d, "augmented": aug_d}
    stat = ens.statistical
    rows = labelled_rows(stat.predict(data["real"]), stat.predict(data["augmented"]), data["windows"])
    tr, cv, te = (rows[rows["split"] == s].reset_index(drop=True) for s in ("train", "cv", "test"))
    sets = {"cv": cv, "test_real": te[te["source"] == "real"].reset_index(drop=True),
            "test_injected": te[te["source"] == "injected"].reset_index(drop=True)}
    R["setup"] = {"t_high": info["t_high"], "threshold": info["threshold"], "windows": info["windows"]}

    Xn = tr.loc[tr["is_anomaly_true"] == 0, FEATURES].fillna(0)
    const = [f for f in FEATURES if tr[f].fillna(0).nunique() <= 1]
    rho = tr[FEATURES].fillna(0).corr(method="spearman")
    pairs = [(a, b, round(float(rho.loc[a, b]), 3)) for a, b in itertools.combinations(FEATURES, 2)
             if abs(rho.loc[a, b]) >= 0.8]
    uni = {}
    for f in FEATURES:
        x = cv[f].fillna(0).to_numpy()
        if np.unique(x).size > 1:
            uni[f] = round(float(max(average_precision_score(cv["is_anomaly_true"], x),
                                     average_precision_score(cv["is_anomaly_true"], -x))), 3)
    skew = Xn.skew().round(2).to_dict()
    cvn = cv[cv["is_anomaly_true"] == 0]
    err = ens.autoencoder.feature_errors(cvn)
    share = pd.Series(err.mean(0) / err.mean(0).sum(), index=FEATURES).sort_values(ascending=False)
    R["features"] = {"constant": const, "high_corr_pairs": pairs, "univariate_cv_pr_auc": dict(sorted(uni.items(), key=lambda x: -x[1])),
                     "skew_train_normal": skew, "ae_error_share_cv_normal": share.round(3).to_dict(),
                     "cv_base_rate": round(float(cv["is_anomaly_true"].mean()), 3)}

    tx = pd.read_csv(WORK / "X_train_clean.csv")
    lab = pd.read_csv(ROOT / "data" / "raw" / "y_train_labels.csv")
    cut = "2026-10-10"
    grid = WORK / "_audit_grid.csv"
    lab[lab["date"] < cut].to_csv(grid, index=False)
    trunc = build_daily(tx[tx["date"] < cut], str(grid), lab, dispersion=phi)
    full = build_daily(tx, str(ROOT / "data" / "raw" / "y_train_labels.csv"), lab, dispersion=phi)
    da, db = stat.predict(full), stat.predict(trunc)
    cols = FEATURES + ["expected_count", "ref_declined_rate", "net_share_merchants_low"]
    a = da[da["date"] < cut].set_index(["merchant_id", "date"]).sort_index()[cols]
    b = db.set_index(["merchant_id", "date"]).sort_index().reindex(a.index)[cols]
    diff = (a.fillna(0) - b.fillna(0)).abs().max()
    k = ["merchant_id", "date"]
    dm = da[da["date"] < cut][k + ["is_anomaly", "anomaly_score"]].merge(db[k + ["is_anomaly", "anomaly_score"]], on=k, suffixes=("_full", "_trunc"))
    R["leakage_perturbation"] = {"cutoff": cut, "rows_compared": len(a),
                                 "max_abs_feature_change": round(float(diff.max()), 9),
                                 "features_that_changed": diff[diff > 1e-9].round(6).to_dict(),
                                 "stat_flags_changed": int((dm["is_anomaly_full"] != dm["is_anomaly_trunc"]).sum()),
                                 "stat_score_max_change": round(float((dm["anomaly_score_full"] - dm["anomaly_score_trunc"]).abs().max()), 9)}
    grid.unlink(missing_ok=True)

    real_an = rows[(rows["source"] == "real") & (rows["is_anomaly_true"] == 1)]
    inj_an = rows[(rows["source"] == "injected") & (rows["is_anomaly_true"] == 1)]
    key = ["sig_drop", "sig_surge", "sig_declined", "sig_amount_high", "sig_interruption", "log_count_ratio",
           "declined_rate_excess", "new_card_share_excess", "share_above_ref_q75", "cancelled_rate_excess"]
    real_vs_inj = {}
    for t in sorted(real_an["anomaly_type_true"].dropna().unique()):
        r_, i_ = real_an[real_an["anomaly_type_true"] == t], inj_an[inj_an["anomaly_type_true"] == t]
        real_vs_inj[t] = {"real_days": len(r_), "injected_days": len(i_),
                          **{f: {"real": round(float(r_[f].median()), 2), "injected": round(float(i_[f].median()), 2)} for f in key}}
    types = real_an["anomaly_type_true"].unique()
    pool = pd.concat([real_an.assign(z=0), inj_an[inj_an["anomaly_type_true"].isin(types)].assign(z=1)])
    Xp = pool[FEATURES].fillna(0).to_numpy()
    clf = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=5000, C=0.5))
    p = cross_val_predict(clf, Xp, pool["z"], cv=StratifiedKFold(5, shuffle=True, random_state=0), method="predict_proba")[:, 1]
    auc_all = roc_auc_score(pool["z"], p)
    per_type = {}
    for t in types:
        m = pool["anomaly_type_true"] == t
        if pool.loc[m, "z"].nunique() == 2:
            per_type[t] = round(float(roc_auc_score(pool.loc[m, "z"], p[m.to_numpy()])), 3)
    clf.fit(Xp, pool["z"])
    giveaway = pd.Series(clf[-1].coef_[0], index=FEATURES).sort_values(key=np.abs, ascending=False).head(6).round(2).to_dict()
    imb = {s: {"days": int(len(g)), "anomaly_rate": round(float(g["is_anomaly_true"].mean()), 3)}
           for s, g in rows.groupby("split")}
    inj_m = rows[rows["source"] == "injected"]["merchant_id"].str.replace(r"-\d+$", "", regex=True).str[7:]
    R["injection"] = {"real_vs_injected_medians": real_vs_inj, "artifact_detector_auc": round(float(auc_all), 3),
                      "artifact_auc_per_type": per_type, "artifact_top_features": giveaway, "class_balance": imb,
                      "real_anomaly_dates": [real_an["date"].min(), real_an["date"].max()]}

    rn = data["real"].copy()
    rn = rn.merge(lab[["merchant_id", "date", "is_anomaly"]].rename(columns={"is_anomaly": "y"}), on=k, how="left")
    rn = rn[(rn["y"] == 0) & (rn["tx_count"] > 0)]
    disp = (rn["tx_count"] / rn["expected_count"].clip(lower=0.5))
    vm = rn.groupby("merchant_id").apply(lambda g: g["tx_count"].var() / max(g["tx_count"].mean(), 1e-9))
    resid = (rn["tx_count"] - rn["expected_count"]) ** 2 / rn["expected_count"].clip(lower=0.5)
    nn = cv[(cv["is_anomaly_true"] == 0)]
    R["statistical"] = {"var_over_mean_raw_counts_median": round(float(vm.median()), 2),
                        "pearson_dispersion_vs_reference": round(float(resid.mean()), 2),
                        "theoretical_daily_false_rate_at_T_HIGH": f"1e-{info['t_high']} per signal-day",
                        "observed_fpr_cv_normal_days": round(float(nn["is_anomaly"].mean()), 4),
                        "observed_fpr_real_normal_days_all": round(float(stat.predict(data["real"]).merge(
                            lab[k + ["is_anomaly"]].rename(columns={"is_anomaly": "y"}), on=k).query("y == 0")["is_anomaly"].mean()), 4)}

    trn = tr[tr["is_anomaly_true"] == 0]
    e_tr, e_cvn = ens.autoencoder.score(trn), ens.autoencoder.score(cvn)
    e_cva = ens.autoencoder.score(cv[cv["is_anomaly_true"] == 1])
    R["autoencoder"] = {"train_rows_used": int(len(trn)), "anomalies_in_training": 0,
                        "benign_hard_negatives_in_training": int(trn["benign"].sum()),
                        "architecture": f"{len(FEATURES)}-{len(FEATURES)}-{round(len(FEATURES)/3)}-{len(FEATURES)}-{len(FEATURES)} (tanh)",
                        "median_error_train_normal": round(float(np.median(e_tr)), 4),
                        "median_error_cv_normal": round(float(np.median(e_cvn)), 4),
                        "median_error_cv_anomaly": round(float(np.median(e_cva)), 4),
                        "anomaly_over_normal_error_ratio": round(float(np.median(e_cva) / np.median(e_cvn)), 1),
                        "cv_anomalies_below_normal_p95": round(float((e_cva < np.percentile(e_cvn, 95)).mean()), 3),
                        "top3_error_share": round(float(share.head(3).sum()), 3)}

    coef = ens.logistic.coefficients()
    flagged_real = sets["test_real"]
    Z = ens.logistic.model[0].transform(flagged_real[FEATURES].fillna(0).to_numpy(float))
    contrib = pd.DataFrame(Z * ens.logistic.model[-1].coef_[0], columns=FEATURES)
    pos = flagged_real["is_anomaly_true"].to_numpy() == 1
    R["logistic"] = {"coefficients": coef.round(3).to_dict(),
                     "mean_shap_real_anomalies_top": contrib[pos].mean().sort_values(ascending=False).head(6).round(2).to_dict(),
                     "train_positive_rate": round(float(tr["is_anomaly_true"].mean()), 3),
                     "class_weight": "balanced", "C": ens.logistic.C}

    ranks = {s: ens.ranks(d) for s, d in sets.items()}
    raw = {s: ens.components(d) for s, d in sets.items()}
    names = {"statistical": "S", "autoencoder": "A", "logistic": "L"}
    rows_out = []

    def add(label, sc, flags_fn, kind):
        t = tune_threshold(sets["cv"], sc["cv"], flagger=flags_fn(sets["cv"])) if flags_fn else None
        rec = {"model": label, "kind": kind}
        for s, d in sets.items():
            f = flags_fn(d)(sc[s], t) if flags_fn else sc[s]
            m = full_metrics(d.assign(anomaly_score=sc[s] if flags_fn else sc[s], is_anomaly=f if flags_fn else sc[s]))
            rec.update({f"{s}_{c}": m[c] for c in ("precision", "recall", "f1", "false_positive_rate", "pr_auc", "roc_auc",
                                                    "episode_precision", "episode_recall", "episode_f1", "FP", "FN")})
        rows_out.append(rec)

    guard = lambda d: (lambda s, t: ens.flags(d, s, t))
    plain = lambda d: (lambda s, t: (s >= t).astype(int))
    rec = {"model": "S (own flags)", "kind": "single"}
    for s, d in sets.items():
        m = full_metrics(d)
        rec.update({f"{s}_{c}": m[c] for c in ("precision", "recall", "f1", "false_positive_rate", "pr_auc", "roc_auc",
                                                "episode_precision", "episode_recall", "episode_f1", "FP", "FN")})
    rows_out.append(rec)
    for n in (1, 2, 3):
        for combo in itertools.combinations(COMPONENTS, n):
            sc = {s: np.mean([ranks[s][c] for c in combo], axis=0) for s in sets}
            add("+".join(names[c] for c in combo) + " (rank avg)", sc, guard, "single" if n == 1 else "rank average")
    best = None
    for w1 in np.arange(0, 1.01, 0.1):
        for w2 in np.arange(0, 1.01 - w1, 0.1):
            w = (round(w1, 1), round(w2, 1), round(1 - w1 - w2, 1))
            s_cv = sum(wi * ranks["cv"][c] for wi, c in zip(w, COMPONENTS))
            t = tune_threshold(sets["cv"], s_cv, flagger=guard(sets["cv"]))
            m = evaluate(sets["cv"].assign(anomaly_score=s_cv, is_anomaly=ens.flags(sets["cv"], s_cv, t)))
            key_ = (m["episode_f1"], m["pr_auc"])
            if best is None or key_ > best[0]:
                best = (key_, w)
    w = best[1]
    add(f"weighted ranks w(S,L,A)={w}", {s: sum(wi * ranks[s][c] for wi, c in zip(w, COMPONENTS)) for s in sets}, guard, "weighted (CV)")
    trc = ens.components(tr)
    mm = {c: (np.percentile(trc[c], 1), np.percentile(trc[c], 99)) for c in COMPONENTS}
    add("S+L+A (min-max raw avg)", {s: np.mean([np.clip((raw[s][c] - mm[c][0]) / (mm[c][1] - mm[c][0] + 1e-12), 0, 1.5)
                                                for c in COMPONENTS], axis=0) for s in sets}, guard, "raw score average")
    thr = {c: tune_threshold(sets["cv"], ranks["cv"][c]) for c in ("logistic", "autoencoder")}
    votes = {s: (d["is_anomaly"].to_numpy() + (ranks[s]["logistic"] >= thr["logistic"]).astype(int)
                 + (ranks[s]["autoencoder"] >= thr["autoencoder"]).astype(int)) for s, d in sets.items()}
    rec = {"model": "majority vote 2-of-3", "kind": "vote"}
    for s, d in sets.items():
        m = full_metrics(d.assign(anomaly_score=votes[s] / 3, is_anomaly=(votes[s] >= 2).astype(int)))
        rec.update({f"{s}_{c}": m[c] for c in ("precision", "recall", "f1", "false_positive_rate", "pr_auc", "roc_auc",
                                                "episode_precision", "episode_recall", "episode_f1", "FP", "FN")})
    rows_out.append(rec)
    fusion = pd.DataFrame(rows_out)

    cvd = sets["cv"]
    rk = pd.DataFrame(ranks["cv"])
    corr_normal = rk[cvd["is_anomaly_true"].to_numpy() == 0].corr(method="spearman").round(2)
    corr_anom = rk[cvd["is_anomaly_true"].to_numpy() == 1].corr(method="spearman").round(2)
    fl = pd.DataFrame({"statistical": cvd["is_anomaly"].to_numpy(),
                       "logistic": (ranks["cv"]["logistic"] >= thr["logistic"]).astype(int),
                       "autoencoder": (ranks["cv"]["autoencoder"] >= thr["autoencoder"]).astype(int)})
    y = cvd["is_anomaly_true"].to_numpy()
    miss = fl[y == 1] == 0
    fa = fl[y == 0] == 1
    agree = fl.sum(axis=1)
    dis = {"anomaly_days_missed_by_all_3": int((miss.all(axis=1)).sum()),
           "anomaly_days_caught_by_exactly_1": int(((fl[y == 1].sum(axis=1)) == 1).sum()),
           "anomaly_days_total": int(y.sum()),
           "fn_overlap_jaccard": {f"{a_}-{b_}": round(float((miss[a_] & miss[b_]).sum() / max((miss[a_] | miss[b_]).sum(), 1)), 2)
                                  for a_, b_ in itertools.combinations(COMPONENTS, 2)},
           "false_alarms_by_component": {c: int(fa[c].sum()) for c in COMPONENTS},
           "false_alarms_shared_by_2plus": int((fl[y == 0].sum(axis=1) >= 2).sum()),
           "rows_with_disagreement_pct": round(float(((agree > 0) & (agree < 3)).mean() * 100), 1)}
    R["fusion"] = {"table": fusion.to_dict("records"), "cv_weights": w, "rank_corr_normal": corr_normal.to_dict(),
                   "rank_corr_anomaly": corr_anom.to_dict(), "disagreement_cv": dis}

    ti = sets["test_injected"]
    yt = ti["is_anomaly_true"].to_numpy() == 1
    tr_flags = {"S": ti["is_anomaly"].to_numpy(),
                "L": (ranks["test_injected"]["logistic"] >= thr["logistic"]).astype(int),
                "A": (ranks["test_injected"]["autoencoder"] >= thr["autoencoder"]).astype(int)}
    s_all = np.mean([ranks["test_injected"][c] for c in COMPONENTS], axis=0)
    tr_flags["ENS"] = ens.flags(ti, s_all)
    R["per_type_recall_test_injected"] = pd.DataFrame(
        {k_: pd.Series(v[yt]).groupby(ti.loc[yt, "anomaly_type_true"].to_numpy()).mean().round(2) for k_, v in tr_flags.items()}).to_dict()
    R["normal_days_fpr"] = {
        name: round(float(fl_[(~yt)].mean()), 4) for name, fl_ in tr_flags.items()}

    (OUT / "audit_results.json").write_text(json.dumps(R, indent=2, default=str))
    pd.set_option("display.width", 250)
    print(json.dumps({k_: v for k_, v in R.items() if k_ not in ("fusion",)}, indent=1, default=str)[:12000])
    show = ["model", "cv_episode_f1", "cv_pr_auc", "cv_roc_auc", "test_real_f1", "test_real_episode_precision", "test_real_FP",
            "test_real_FN", "test_real_roc_auc", "test_injected_episode_f1", "test_injected_pr_auc", "test_injected_false_positive_rate"]
    print(fusion[show].to_string(index=False))
    print("weights:", w, "\ndisagreement:", dis, "\nrank corr normal:\n", corr_normal, "\nrank corr anomaly:\n", corr_anom)


if __name__ == "__main__":
    main()
