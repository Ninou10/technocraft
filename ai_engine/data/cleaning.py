"""Cleaning rules for a transaction file.

    python data/cleaning.py --input X.csv --output X_clean.csv
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

KEY = ["merchant_id", "masked_pan", "transaction_date"]
VALID_STATUS = {"Accepted", "Declined", "Refunded", "Cancelled"}
SETTLED_STATUS = {"Accepted", "Refunded"}
WEEKEND = {4, 5}
TOKEN_SALT = "satim-technocraft-2026"
NEAR_DUP_SECONDS = 120
RETRY_SECONDS = 600
LOW_AMOUNT_Z = -4.0


def card_token(pan: str) -> str:
    return hashlib.sha256((TOKEN_SALT + pan).encode()).hexdigest()[:12]


def _same(a: pd.Series, b: pd.Series) -> pd.Series:
    return a.eq(b).fillna(False).astype(bool)


def merge_near_duplicates(df: pd.DataFrame, window: int = NEAR_DUP_SECONDS) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One payment recorded twice a few seconds apart: same merchant, card, amount and status, channel equal or
    missing, less than `window` seconds apart. In the training file such same-amount pairs only exist 15-55 s
    apart (82 pairs, about 1 expected by chance) and never at longer gaps, so they are copies, not purchases.
    The first record is kept, its blanks are filled from the copies, dup_count = records merged into it.
    Returns (data, merged copies) so the cleaning report can list what was merged.
    """
    d = df.sort_values(["merchant_id", "masked_pan", "ts"]).reset_index(drop=True)
    p = d.shift()
    gap = (d["ts"] - p["ts"]).dt.total_seconds()
    compatible = lambda c: _same(d[c], p[c]) | d[c].isna() | p[c].isna()
    dup = (_same(d["merchant_id"], p["merchant_id"]) & _same(d["masked_pan"], p["masked_pan"])
           & gap.gt(0) & gap.le(window) & _same(d["transaction_status"], p["transaction_status"])
           & compatible("amount") & compatible("payment_channel"))
    gid = (~dup).cumsum()
    for c in ["amount", "payment_channel", "merchant_category"]:
        d[c] = d.groupby(gid)[c].transform("first")
    d["dup_count"] = d.groupby(gid)["ts"].transform("size").astype(int)
    copies = d.loc[dup, ["merchant_id", "ts"]].assign(gap_seconds=gap[dup])
    return d[~dup].copy(), copies


def flag_low_amounts(df: pd.DataFrame, z_min: float = LOW_AMOUNT_Z) -> pd.Series:
    """Amount implausibly close to zero for this merchant: robust z-score of log(amount) below z_min
    (median / MAD of the merchant's log amounts). Flag only, never remove."""
    valid = df["amount_valid"].astype(bool) & df["amount"].gt(0)
    la = np.log(df.loc[valid, "amount"])
    g = la.groupby(df.loc[valid, "merchant_id"])
    med = g.transform("median")
    mad = g.transform(lambda s: (s - s.median()).abs().median())
    z = (la - med) / (1.4826 * mad.replace(0, np.nan))
    flag = pd.Series(False, index=df.index)
    flag.loc[z.index] = (z < z_min).to_numpy()
    return flag


def flag_amount_outliers(df: pd.DataFrame, z_max: float = 6.0) -> pd.Series:
    """Robust per-merchant z-score (median / MAD) on valid amounts. Flag only, never remove."""
    valid = df["amount_valid"].astype(bool)
    g = df[valid].groupby("merchant_id")["amount"]
    med = g.transform("median")
    mad = g.transform(lambda s: (s - s.median()).abs().median())
    z = (df.loc[valid, "amount"] - med) / (1.4826 * mad.replace(0, np.nan))
    flag = pd.Series(False, index=df.index)
    flag.loc[z.index] = (z.abs() > z_max).to_numpy()
    return flag


def clean(raw: pd.DataFrame, invalid_amount_policy: str = "keep") -> tuple[pd.DataFrame, dict]:
    """invalid_amount_policy: "keep" (default) = a negative amount is a sign error and is made positive; a
    missing or zero amount keeps its row for counts and rates, with the amount excluded from amount statistics.
    "drop-settled" = the first team rule (Accepted / Refunded rows with a missing, zero or negative amount dropped).
    """
    rep: dict = {"rows_in": int(len(raw))}
    df = raw.copy()

    for c in ["merchant_id", "masked_pan", "payment_channel", "transaction_status", "merchant_category"]:
        df[c] = df[c].astype("string").str.strip().replace({"": pd.NA})
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    df["ts"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    rep["unparseable_dates_dropped"] = int(df["ts"].isna().sum())
    df = df[df["ts"].notna()]
    rep["missing_merchant_dropped"] = int(df["merchant_id"].isna().sum())
    df = df[df["merchant_id"].notna()]

    rep["exact_duplicates_removed"] = int(df.duplicated().sum())
    df = df.drop_duplicates()
    df["_completeness"] = df[["amount", "payment_channel", "merchant_category"]].notna().sum(axis=1)
    df = df.sort_values(KEY + ["_completeness"], ascending=[True, True, True, False])
    before = len(df)
    grp = df.groupby(KEY, sort=False)
    for c in ["amount", "payment_channel", "merchant_category"]:
        df[c] = grp[c].transform("first")
    df = df.drop_duplicates(subset=KEY, keep="first")
    rep["hidden_duplicates_removed"] = int(before - len(df))
    df = df.drop(columns="_completeness")

    df, copies = merge_near_duplicates(df)
    rep["near_duplicates_merged"] = int(len(copies))
    rep["near_duplicate_window_seconds"] = NEAR_DUP_SECONDS
    if len(copies):
        rep["near_duplicate_gap_seconds"] = {k: round(float(v), 1) for k, v in
                                             copies["gap_seconds"].describe()[["min", "50%", "max"]].items()}
        rep["near_duplicate_merchant_days"] = int(copies.assign(d=copies["ts"].dt.date)
                                                  .drop_duplicates(["merchant_id", "d"]).shape[0])

    p = df.shift()
    gap = (df["ts"] - p["ts"]).dt.total_seconds()
    df["is_retry"] = (_same(df["merchant_id"], p["merchant_id"]) & _same(df["masked_pan"], p["masked_pan"])
                      & gap.gt(0) & gap.le(RETRY_SECONDS) & p["transaction_status"].eq("Declined").fillna(False)).astype(bool)
    rep["retries_after_decline_flagged"] = int(df["is_retry"].sum())

    unknown_status = ~df["transaction_status"].isin(VALID_STATUS)
    rep["unknown_status"] = int(unknown_status.sum())
    df.loc[unknown_status, "transaction_status"] = "Unknown"

    df["amount_raw"] = df["amount"]
    issue = np.select(
        [df["amount"].isna(), df["amount"] < 0, df["amount"] == 0],
        ["missing", "negative", "zero"],
        default="ok",
    )
    df["amount_issue"] = issue
    if invalid_amount_policy == "drop-settled":
        bad_settled = df["amount_issue"].ne("ok") & df["transaction_status"].isin(SETTLED_STATUS)
        rep["invalid_amount_settled_dropped"] = df.loc[bad_settled, "amount_issue"].value_counts().to_dict()
        df = df[~bad_settled].copy()
    else:
        neg = df["amount_issue"].eq("negative")
        df.loc[neg, "amount"] = df.loc[neg, "amount"].abs()
        df.loc[neg, "amount_issue"] = "negative_fixed"
        rep["negative_amounts_made_positive"] = df.loc[neg, "transaction_status"].value_counts().to_dict()
    df["amount_valid"] = df["amount_issue"].isin(["ok", "negative_fixed"])
    df.loc[~df["amount_valid"], "amount"] = np.nan
    rep["amount_issues_flagged_kept"] = df["amount_issue"].value_counts().drop(["ok", "negative_fixed"], errors="ignore").to_dict()

    df["amount_outlier"] = flag_amount_outliers(df)
    rep["amount_outliers_flagged_kept"] = int(df["amount_outlier"].sum())
    df["amount_low_outlier"] = flag_low_amounts(df)
    rep["amount_low_outliers_flagged_kept"] = int(df["amount_low_outlier"].sum())

    df["channel_missing"] = df["payment_channel"].isna()
    df["payment_channel"] = df["payment_channel"].fillna("Unknown")
    rep["channel_missing_set_unknown"] = int(df["channel_missing"].sum())

    cat_map = df.dropna(subset=["merchant_category"]).groupby("merchant_id")["merchant_category"] \
                .agg(lambda s: s.mode().iloc[0])
    multi = df.dropna(subset=["merchant_category"]).groupby("merchant_id")["merchant_category"].nunique()
    rep["merchants_with_multiple_categories"] = int((multi > 1).sum())
    df["category_imputed"] = df["merchant_category"].isna()
    df["merchant_category"] = df["merchant_category"].fillna(df["merchant_id"].map(cat_map)).fillna("Unknown")
    rep["category_imputed"] = int(df["category_imputed"].sum())

    df["card_bin"] = df["masked_pan"].str.replace(" ", "").str[:6]
    df["card_token"] = df["masked_pan"].map(card_token)
    df = df.drop(columns="masked_pan")

    df["date"] = df["ts"].dt.strftime("%Y-%m-%d")
    df["hour"] = df["ts"].dt.hour
    df["day_of_week"] = df["ts"].dt.dayofweek
    df["is_weekend"] = df["day_of_week"].isin(WEEKEND)
    df["transaction_date"] = df["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    df = df.drop(columns="ts").sort_values(["transaction_date", "merchant_id"]).reset_index(drop=True)

    cols = ["merchant_id", "transaction_date", "date", "hour", "day_of_week", "is_weekend",
            "amount", "amount_raw", "amount_valid", "amount_issue", "amount_outlier", "amount_low_outlier",
            "payment_channel", "channel_missing", "transaction_status",
            "merchant_category", "category_imputed", "card_bin", "card_token", "dup_count", "is_retry"]
    df = df[cols]
    rep["rows_out"] = int(len(df))
    rep["merchants"] = int(df["merchant_id"].nunique())
    rep["date_range"] = [df["date"].min(), df["date"].max()]
    return df, rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--invalid-amount-policy", choices=["keep", "drop-settled"], default="keep",
                    help="keep: negative amounts made positive, missing/zero amounts kept for counts and flagged; "
                         "drop-settled: drop Accepted/Refunded rows with missing/zero/negative amount (first team rule)")
    a = ap.parse_args()
    raw = pd.read_csv(a.input)
    df, rep = clean(raw, a.invalid_amount_policy)
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    out.with_suffix(".report.json").write_text(json.dumps(rep, indent=2, default=str))
    print(json.dumps(rep, indent=2, default=str))


if __name__ == "__main__":
    main()
