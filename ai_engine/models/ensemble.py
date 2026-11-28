"""Layer 2 - weighted average of the layers' percentile ranks + holiday guard -> final output."""
from __future__ import annotations

import numpy as np
import pandas as pd

from data.daily_features import TREND_FEATURE
from models import traps
from models.autoencoder import AutoencoderModel
from models.logistic import LogisticModel
from models.statistical import SIGNALS, StatisticalModel, finalize

FUSED = {"mode": "fused"}
SIGNAL_FAMILY = {"sig_interruption": "low", "sig_drop": "low", "sig_partial": "low", "sig_channel_drop": "low",
                 "sig_surge": "high", "sig_declined": "declines", "sig_channel_declined": "declines",
                 "sig_network": "network", "sig_amount_high": "amount", "sig_cancelled": "cancel_refund",
                 "sig_refunded": "cancel_refund", "sig_hours": "hours"}


def layered_flags(det: pd.DataFrame, score: np.ndarray, t_open: float, t_cont: float, e_min: float,
                  stat: np.ndarray) -> np.ndarray:
    """Decision layer. The statistical engine's alerts always stand (it is calibrated and has its own episodes).
    The learned layers may OPEN an episode when the fused score is high (>= t_open) AND the day has at least
    some statistical evidence (>= e_min, e.g. 2 = a 1-in-100 day), and may CONTINUE an open episode while the
    fused score stays >= t_cont and the day's strongest signal is of the same kind as the day before (the same
    problem still going on). Causal: a day is decided from today and the past only.
    """
    o = np.lexsort((det["date"].astype(str).to_numpy(), det["merchant_id"].astype(str).to_numpy()))
    mer = det["merchant_id"].astype(str).to_numpy()[o]
    s = np.asarray(score, dtype=float)[o]
    st = np.asarray(stat).astype(bool)[o]
    ev = det["evidence"].fillna(0).to_numpy()[o]
    fam = det["top_signal"].map(SIGNAL_FAMILY).fillna("")
    if "network_channel" in det:  # a network problem is the same problem only on the same channel
        fam = fam.where(fam.ne("network"), "network:" + det["network_channel"].fillna("").astype(str))
    fam = fam.to_numpy()[o]
    same_fam = np.r_[False, (fam[1:] == fam[:-1]) & (mer[1:] == mer[:-1])]
    opened = st | ((s >= t_open) & (ev >= e_min))
    cont = st | ((s >= t_cont) & same_fam)
    run = np.cumsum(np.r_[True, mer[1:] != mer[:-1]] | ~cont)
    on = pd.Series(opened).groupby(run).cummax().to_numpy() & cont
    f = np.zeros(len(o), dtype=int)
    f[o] = on.astype(int)
    return f


FAMILY_SIGNALS = {"low": ["sig_interruption", "sig_drop", "sig_partial", "sig_channel_drop"], "high": ["sig_surge"],
                  "declines": ["sig_declined", "sig_channel_declined"], "network": ["sig_network"],
                  "amount": ["sig_amount_high"], "cancel_refund": ["sig_cancelled", "sig_refunded"], "hours": ["sig_hours"]}
BACKFILL_MIN_EVIDENCE = 1.0


def date_back(det: pd.DataFrame, flags: np.ndarray, max_days: int, min_ev: float = BACKFILL_MIN_EVIDENCE) -> np.ndarray:
    """Recorded dates of an episode (not live alerts): once an episode is confirmed, its start is moved back over at
    most max_days preceding days that were already unusual in the same direction (same family, evidence >= min_ev,
    a 1-in-10 day). Live alerting stays causal; this only corrects when the incident is recorded to have started."""
    if max_days <= 0:
        return flags
    o = np.lexsort((det["date"].astype(str).to_numpy(), det["merchant_id"].astype(str).to_numpy()))
    mer = det["merchant_id"].astype(str).to_numpy()[o]
    top = det["top_signal"].astype(str).to_numpy()[o]
    tx = det["tx_count"].fillna(0).to_numpy()[o]
    exp = det["expected_count"].fillna(0).to_numpy()[o]
    dec_up = (det["declined_rate"].fillna(0) > det["ref_declined_rate"].fillna(1)).to_numpy()[o]
    amt_up = (det.get("amount_log_ratio", pd.Series(0.0, index=det.index)).fillna(0) > 0).to_numpy()[o]
    chan = det.get("network_channel", pd.Series("", index=det.index)).fillna("").astype(str).to_numpy()[o]
    fam_ev = {k: det[[c for c in cols if c in det]].max(axis=1).to_numpy()[o] for k, cols in FAMILY_SIGNALS.items()}
    direction = {"low": tx < exp, "high": tx > exp, "declines": dec_up, "amount": amt_up}
    f = np.asarray(flags).astype(int)[o].copy()
    starts = [i for i in range(len(f)) if f[i] == 1 and (i == 0 or f[i - 1] == 0 or mer[i - 1] != mer[i])]
    for i in starts:
        fam = SIGNAL_FAMILY.get(top[i], "")
        if fam not in fam_ev:
            continue
        for j in range(i - 1, max(i - 1 - max_days, -1), -1):
            ok = (mer[j] == mer[i] and f[j] == 0 and fam_ev[fam][j] >= min_ev
                  and bool(direction.get(fam, np.ones(len(f), dtype=bool))[j])
                  and (fam != "network" or chan[j] == chan[i]))
            if not ok:
                break
            f[j] = 1
    out = np.zeros(len(f), dtype=int)
    out[o] = f
    return out


NEAR_DAYS = 2
NEAR_MIN_EVIDENCE = 1.0


def near_episode(det: pd.DataFrame, flags: np.ndarray) -> np.ndarray:
    """Unflagged days within NEAR_DAYS of a flagged day of the same merchant, showing the same kind of problem
    (same signal family, evidence >= NEAR_MIN_EVIDENCE): the soft edges of an episode."""
    o = np.lexsort((det["date"].astype(str).to_numpy(), det["merchant_id"].astype(str).to_numpy()))
    mer = det["merchant_id"].astype(str).to_numpy()[o]
    fam = det["top_signal"].map(SIGNAL_FAMILY).fillna("").to_numpy()[o]
    ev = det["evidence"].fillna(0).to_numpy()[o]
    f = np.asarray(flags).astype(int)[o]
    near = np.zeros(len(o), dtype=bool)
    for i in np.flatnonzero(f == 1):
        for j in range(max(i - NEAR_DAYS, 0), min(i + NEAR_DAYS + 1, len(o))):
            if f[j] == 0 and mer[j] == mer[i] and fam[j] == fam[i] and ev[j] >= NEAR_MIN_EVIDENCE:
                near[j] = True
    out = np.zeros(len(o), dtype=bool)
    out[o] = near
    return out


def final_score(score: np.ndarray, flags: np.ndarray, det: pd.DataFrame | None = None) -> np.ndarray:
    """Submitted score: flagged days above 0.5, other days below, each ordered by the fused score, so the
    ranking agrees with the decision (higher = more anomalous). With det: unflagged days at the soft edge of an
    episode (near_episode) rank above the other unflagged days (0.25-0.5); no flag changes."""
    s = np.asarray(score, dtype=float)
    f = np.asarray(flags)
    if det is None:
        return np.where(f == 1, 0.5 + 0.5 * s, 0.5 * s)
    near = near_episode(det, f)
    return np.where(f == 1, 0.5 + 0.5 * s, np.where(near, 0.25 + 0.25 * s, 0.25 * s))

FEATURES = list(SIGNALS) + [
    "log_count_ratio", "count_ratio_3d", "declined_rate_excess", "cancelled_rate_excess",
    "refunded_rate_excess", "share_above_ref_q75", "surprise_amount_low", "gap_excess_hours",
    "active_hours_ratio", "new_card_share_excess", "surprise_channel_low_max",
    "surprise_channel_declined_max", TREND_FEATURE]
FEATURES_EXTRA = ["surprise_amount_mag", "prev_surprise_max", "count_ratio_7d", "cards_ratio", "dq_share",
                  "net_share_merchants_declined", "net_channel_incident_max", "cat_day_factor", "net_day_factor"]
FEATURES = FEATURES + FEATURES_EXTRA   # round 3c: kept only if CV says so (audit/PREREGISTRATION.md)
# Round 3 redundancy test: surprise_channel_low_max / surprise_channel_declined_max equal sig_channel_drop /
# sig_channel_declined except on zero-activity days (opposite logistic signs). Without them the logistic CV PR-AUC
# moved 0.8812 -> 0.8776 but the autoencoder fell 0.8568 -> 0.8378 (> 0.005): kept by the pre-registered rule.
COMPONENTS = ("statistical", "logistic", "autoencoder")


class RankEnsemble:
    def __init__(self, features: list[str] = FEATURES, t_high: float = 3.5, threshold: float | None = None,
                 dispersion: float = 1.0, lr_C: float = 0.5, ae_transform: str = "standard", ae_error: str = "mean",
                 weights: dict[str, float] | None = None):
        self.features, self.t_high, self.threshold, self.dispersion = list(features), t_high, threshold, dispersion
        self.weights = dict(weights) if weights else {k: 1.0 for k in COMPONENTS}
        self.statistical = StatisticalModel(t_high=t_high, dispersion=dispersion)
        self.logistic = LogisticModel(self.features, C=lr_C)
        self.autoencoder = AutoencoderModel(self.features, transform=ae_transform, error=ae_error)

    def fit(self, det: pd.DataFrame) -> "RankEnsemble":
        """det: labelled merchant-days ALREADY scored by the statistical engine
        (columns: features, anomaly_score, is_anomaly, is_anomaly_true).
        """
        y = det["is_anomaly_true"].astype(int).to_numpy()
        self.logistic.fit(det, y)
        self.autoencoder.fit(det[y == 0])
        self.reference = {k: np.sort(v) for k, v in self.components(det).items()}
        return self

    def components(self, det: pd.DataFrame) -> dict[str, np.ndarray]:
        return {"statistical": det["anomaly_score"].to_numpy(dtype=float),
                "logistic": self.logistic.score(det),
                "autoencoder": self.autoencoder.score(det)}

    def ranks(self, det: pd.DataFrame, comps: dict | None = None) -> dict[str, np.ndarray]:
        comps = comps or self.components(det)
        return {k: np.searchsorted(self.reference[k], v, side="right") / len(self.reference[k]) for k, v in comps.items()}

    def combine(self, r: dict[str, np.ndarray], weights: dict[str, float] | None = None) -> np.ndarray:
        """Weighted mean of percentile ranks (models saved before weights existed: equal weights)."""
        w = weights or getattr(self, "weights", None) or {k: 1.0 for k in COMPONENTS}
        return sum(w.get(k, 0.0) * r[k] for k in COMPONENTS) / sum(w.get(k, 0.0) for k in COMPONENTS)

    def score(self, det: pd.DataFrame) -> np.ndarray:
        return self.combine(self.ranks(det))

    def flags(self, det: pd.DataFrame, score: np.ndarray, threshold: float | None = None,
              decision: dict | None = None, with_reason: bool = False):
        """0/1 decision per merchant-day. mode "fused" (models saved before 27 Nov): fused score >= threshold
        + holiday guard. mode "layered": layered_flags + the trap layer (models/traps.py)."""
        t = self.threshold if threshold is None else threshold
        dec = decision or getattr(self, "decision", None) or FUSED
        stat = det["is_anomaly"].to_numpy().astype(int)
        if dec.get("mode") != "layered":
            f = (np.asarray(score) >= t).astype(int)
            holiday = det["is_holiday"].fillna(0).astype(int).to_numpy() == 1
            f = np.where(holiday & (stat == 0), 0, f)
            return (f, np.array([""] * len(f), dtype=object)) if with_reason else f
        f = layered_flags(det, score, t, t - dec.get("cont_gap", 0.0), dec.get("e_min", 0.0), stat)
        f, reason = traps.vetoes(det, f, stat)
        f = date_back(det, f, int(dec.get("backfill_days", 0)), dec.get("backfill_min_ev", BACKFILL_MIN_EVIDENCE))
        return (f, reason) if with_reason else f

    def output_score(self, score: np.ndarray, flags: np.ndarray, det: pd.DataFrame | None = None) -> np.ndarray:
        dec = getattr(self, "decision", None) or FUSED
        return final_score(score, flags, det) if dec.get("mode") == "layered" else np.asarray(score, dtype=float)

    def predict(self, daily: pd.DataFrame) -> pd.DataFrame:
        """daily merchant-day rows (data/daily_features.py) -> final output with explanations."""
        det = self.statistical.predict(daily)
        comps = self.components(det)
        r = self.ranks(det, comps)
        score = self.combine(r)
        out = det.copy()
        out["stat_flag"] = det["is_anomaly"].to_numpy()
        for k in COMPONENTS:
            out[f"score_{k}"], out[f"rank_{k}"] = np.round(comps[k], 5), np.round(r[k], 4)
        f, veto = self.flags(det, score, with_reason=True)
        out["detection_score"] = np.round(score, 4)
        out["anomaly_score"] = np.round(self.output_score(score, f, det), 4)
        out["is_anomaly"] = f
        out["trap_veto"] = veto
        out["trap_checks"] = traps.notes(out, f, out["stat_flag"].to_numpy())
        out["autoencoder_top_features"] = self.autoencoder.top_features(det)
        return finalize(out)


OUTPUT_COLUMNS = ["merchant_id", "date", "merchant_category", "anomaly_score", "is_anomaly", "anomaly_type",
                  "anomaly_subtype", "episode_id", "episode_type", "incident_id", "incident_criticality",
                  "criticality", "severity_score", "priority_reason", "priority_drivers", "catalog_id", "catalog_type",
                  "impact_dzd", "recurrence", "contributing_factors", "explanation", "trap_checks", "trap_veto",
                  "detection_score", "score_statistical", "score_logistic",
                  "score_autoencoder", "rank_statistical", "rank_logistic", "rank_autoencoder",
                  "stat_flag", "autoencoder_top_features"]
