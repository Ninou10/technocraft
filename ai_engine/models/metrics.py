"""Day-level and episode-level metrics, threshold tuning."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score


def episodes(df: pd.DataFrame, col: str) -> pd.DataFrame:
    """Consecutive flagged days of one merchant = one episode."""
    d = df.sort_values(["merchant_id", "date"])
    flag = d[col].astype(int)
    new = (flag == 1) & ((flag.shift(fill_value=0) == 0) | (d["merchant_id"] != d["merchant_id"].shift()))
    d = d.assign(_ep=np.where(flag == 1, new.cumsum(), 0))
    return d[d["_ep"] > 0].groupby("_ep").agg(merchant_id=("merchant_id", "first"),
                                              days=("date", list)).reset_index(drop=True)


def overlap(a: pd.DataFrame, b: pd.DataFrame) -> np.ndarray:
    """For each episode of a: does it share at least one day with an episode of b (same merchant)?"""
    bset = {(m, d) for m, ds in zip(b["merchant_id"], b["days"]) for d in ds}
    return np.array([any((m, d) in bset for d in ds) for m, ds in zip(a["merchant_id"], a["days"])])


# Weight of one false alarm in the prevalence-adjusted metrics (*_k). CV is 18.5% anomalous; the official test is
# expected near 5% (holiday, outage, several incidents) and the labelled period is 1.6%. At 5% one false day or
# episode weighs (0.95/0.05) / (0.815/0.185) = 4.3 times more than on CV. Fixed before the round-3 run.
FALSE_ALARM_WEIGHT = 4.0


def _f1(p: float, r: float) -> float:
    return round(2 * p * r / (p + r), 3) if p + r else 0.0


def evaluate(df: pd.DataFrame, pred: str = "is_anomaly", score: str | None = "anomaly_score",
             truth: str = "is_anomaly_true", k: float = FALSE_ALARM_WEIGHT) -> dict:
    y, p = df[truth].astype(int), df[pred].astype(int)
    tp, fp = int(((y == 1) & (p == 1)).sum()), int(((y == 0) & (p == 1)).sum())
    fn, tn = int(((y == 1) & (p == 0)).sum()), int(((y == 0) & (p == 0)).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    te, pe = episodes(df, truth), episodes(df, pred)
    hit = overlap(pe, te) if len(pe) else np.array([])
    ep_prec = float(hit.mean()) if len(pe) else 0.0
    ep_rec = float(overlap(te, pe).mean()) if len(te) else 0.0
    tpe, fpe = float(hit.sum()), float(len(pe) - hit.sum())
    prec_k = tp / (tp + k * fp) if tp + fp else 0.0
    ep_prec_k = tpe / (tpe + k * fpe) if len(pe) else 0.0
    adjusted = {"precision_k": round(prec_k, 3), "f1_k": _f1(prec_k, rec),
                "episode_precision_k": round(ep_prec_k, 3), "episode_f1_k": _f1(ep_prec_k, ep_rec)}
    return adjusted | {
        "days": len(df), "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "accuracy": round((tp + tn) / max(len(df), 1), 4),
        "precision": round(prec, 3), "recall": round(rec, 3),
        "f1": round(2 * prec * rec / (prec + rec), 3) if prec + rec else 0.0,
        "false_positive_rate": round(fp / (fp + tn), 4) if fp + tn else 0.0,
        "pr_auc": round(float(average_precision_score(y, df[score])), 3) if score and y.sum() else None,
        "roc_auc": round(float(roc_auc_score(y, df[score])), 3) if score and 0 < y.sum() < len(y) else None,
        "true_episodes": len(te), "predicted_episodes": len(pe),
        "episodes_detected": int(round(len(te) * ep_rec)), "false_episodes": int(len(pe) - round(len(pe) * ep_prec)),
        "episode_precision": round(ep_prec, 3), "episode_recall": round(ep_rec, 3),
        "episode_f1": round(2 * ep_prec * ep_rec / (ep_prec + ep_rec), 3) if ep_prec + ep_rec else 0.0,
    }


def tune_threshold(cv: pd.DataFrame, score: np.ndarray, flagger=None, objective=("episode_f1", "f1")) -> float:
    """Threshold maximising the CV objective (default episode-F1, ties -> day F1, then the higher, more cautious
    threshold). flagger(score, t) -> 0/1 flags (lets the ensemble apply its decision layer while tuning).
    """
    flagger = flagger or (lambda s, t: (s >= t).astype(int))
    cands = np.unique(np.round(np.quantile(score, np.linspace(0.50, 0.999, 200)), 6))
    best, best_t = (-1, -1), float(cands[-1])
    for t in cands:
        m = evaluate(cv.assign(anomaly_score=score, is_anomaly=flagger(score, t)), score=None)
        key = tuple(m[o] for o in objective)
        if key >= best:
            best, best_t = key, float(t)
    return best_t
