"""Layer 2 - weighted average of the layers' percentile ranks + holiday guard -> final output."""
from __future__ import annotations

import numpy as np
import pandas as pd

from data.daily_features import TREND_FEATURE
from models.autoencoder import AutoencoderModel
from models.logistic import LogisticModel
from models.statistical import SIGNALS, StatisticalModel, finalize

FEATURES = list(SIGNALS) + [
    "log_count_ratio", "count_ratio_3d", "declined_rate_excess", "cancelled_rate_excess",
    "refunded_rate_excess", "share_above_ref_q75", "surprise_amount_low", "gap_excess_hours",
    "active_hours_ratio", "new_card_share_excess", "surprise_channel_low_max",
    "surprise_channel_declined_max", TREND_FEATURE]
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

    def flags(self, det: pd.DataFrame, score: np.ndarray, threshold: float | None = None) -> np.ndarray:
        t = self.threshold if threshold is None else threshold
        f = (score >= t).astype(int)
        holiday = det["is_holiday"].fillna(0).astype(int).to_numpy() == 1
        return np.where(holiday & (det["is_anomaly"].to_numpy() == 0), 0, f)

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
        out["anomaly_score"] = np.round(score, 4)
        out["is_anomaly"] = self.flags(det, score)
        out["autoencoder_top_features"] = self.autoencoder.top_features(det)
        return finalize(out)


OUTPUT_COLUMNS = ["merchant_id", "date", "merchant_category", "anomaly_score", "is_anomaly", "anomaly_type",
                  "episode_id", "episode_type", "criticality", "impact_dzd", "contributing_factors", "explanation",
                  "score_statistical", "score_logistic",
                  "score_autoencoder", "rank_statistical", "rank_logistic", "rank_autoencoder",
                  "stat_flag", "autoencoder_top_features"]
