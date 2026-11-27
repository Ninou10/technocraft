"""Layer 1c - autoencoder trained on normal days; score = reconstruction error."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler


class AutoencoderModel:
    def __init__(self, features: list[str], seed: int = 42, transform: str = "standard", error: str = "mean"):
        self.features, self.seed, self.transform, self.error = list(features), seed, transform, error

    def _raw(self, df: pd.DataFrame) -> np.ndarray:
        X = df[self.features].fillna(0).to_numpy(dtype=float)
        if getattr(self, "transform", "standard") == "signed_log":
            X = np.sign(X) * np.log1p(np.abs(X))
        return X

    def _Z(self, df: pd.DataFrame) -> np.ndarray:
        return np.clip(self.scaler.transform(self._raw(df)), -10, 10)

    def fit(self, df_normal: pd.DataFrame) -> "AutoencoderModel":
        """df_normal: normal merchant-days only."""
        self.scaler = StandardScaler().fit(self._raw(df_normal))
        Z = self._Z(df_normal)
        k = Z.shape[1]
        self.mlp = MLPRegressor(hidden_layer_sizes=(max(4, k), max(2, round(k / 3)), max(4, k)), activation="tanh",
                                alpha=1e-3, max_iter=400, early_stopping=True, n_iter_no_change=20,
                                random_state=self.seed).fit(Z, Z)
        self.err_scale = ((self.mlp.predict(Z) - Z) ** 2).mean(axis=0) + 1e-6
        return self

    def feature_errors(self, df: pd.DataFrame) -> np.ndarray:
        Z = self._Z(df)
        err = (self.mlp.predict(Z) - Z) ** 2
        if getattr(self, "error", "mean") == "normalized":
            err = err / self.err_scale
        return err

    def score(self, df: pd.DataFrame) -> np.ndarray:
        return self.feature_errors(df).mean(axis=1)

    def top_features(self, df: pd.DataFrame, k: int = 3) -> list[str]:
        """The k features the autoencoder found most unusual, per row ('sig_declined, log_count_ratio, ...')."""
        err = self.feature_errors(df)
        names = np.array(self.features)
        return [", ".join(names[np.argsort(-e)[:k]]) for e in err]
