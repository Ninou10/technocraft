"""Layer 1b - logistic regression on the merchant-normalised features."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


class LogisticModel:
    def __init__(self, features: list[str], C: float = 0.5):
        self.features, self.C = list(features), C

    def _X(self, df: pd.DataFrame) -> np.ndarray:
        return df[self.features].fillna(0).to_numpy(dtype=float)

    def fit(self, df: pd.DataFrame, y: np.ndarray) -> "LogisticModel":
        self.model = make_pipeline(StandardScaler(),
                                   LogisticRegression(class_weight="balanced", max_iter=5000, C=self.C))
        self.model.fit(self._X(df), np.asarray(y).astype(int))
        return self

    def score(self, df: pd.DataFrame) -> np.ndarray:
        """Probability that the merchant-day is anomalous."""
        return self.model.predict_proba(self._X(df))[:, 1]

    def coefficients(self) -> pd.Series:
        """Standardised coefficients (comparable sizes): which features push towards 'anomaly'."""
        return pd.Series(self.model[-1].coef_[0], index=self.features).sort_values(key=np.abs, ascending=False)
