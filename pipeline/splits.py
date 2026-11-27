"""
Chronological 60 / 20 / 20 split of the labelled period (single source of truth).

Why by TIME and not random rows: every feature uses the merchant's previous days.
A random split would put Oct 20 in train and Oct 19 in test -> the model would learn
from the future (leakage). Consecutive date blocks keep the past in train and the
future in test, exactly like real use.

    python pipeline/splits.py   # prints the windows
"""
from __future__ import annotations

import pandas as pd

RATIOS = (0.6, 0.2, 0.2)
NAMES = ("train", "cv", "test")


def split_windows(dates, ratios=RATIOS) -> dict[str, tuple[str, str]]:
    d = sorted(pd.Series(dates).astype(str).unique())
    n = len(d)
    n_tr = round(n * ratios[0])
    n_cv = round(n * ratios[1])
    cuts = [(0, n_tr), (n_tr, n_tr + n_cv), (n_tr + n_cv, n)]
    return {name: (d[a], d[b - 1]) for name, (a, b) in zip(NAMES, cuts)}


def assign_split(dates: pd.Series, windows: dict[str, tuple[str, str]]) -> pd.Series:
    out = pd.Series("", index=dates.index)
    for name, (lo, hi) in windows.items():
        out[(dates >= lo) & (dates <= hi)] = name
    return out


def windows_arg(windows: dict[str, tuple[str, str]]) -> str:
    return ",".join(f"{k}:{lo}:{hi}" for k, (lo, hi) in windows.items())


if __name__ == "__main__":
    lab = pd.read_csv("Data/y_train_labels.csv")
    w = split_windows(lab["date"])
    lab["split"] = assign_split(lab["date"], w)
    for k, (lo, hi) in w.items():
        g = lab[lab["split"] == k]
        print(f"{k:5s} {lo} -> {hi}  {g['date'].nunique():2d} days  real anomaly days: {int(g['is_anomaly'].sum())}")
