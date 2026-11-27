"""
SATIM transaction cleaning (v2).

Runs on the RAW official files (train or test) so the IT team can reproduce it:
    python pipeline/clean.py --input Data/X_train_transactions.csv --output artifacts/X_train_clean.csv
    python pipeline/clean.py --input Data/X_test_transactions.csv  --output artifacts/X_test_clean.csv

Principles (each one is a Decision Log entry):
  1. Invalid amounts (missing / zero / negative): a SETTLED transaction
     (Accepted / Refunded) with such an amount is an impossible record -> dropped.
     A Declined / Cancelled one is still a real attempt -> kept (it counts for
     volume and rejection rate) and only its amount is excluded from amount stats.
     (--invalid-amount-policy keep  keeps every row instead.)
  2. Remove true duplicates only: same merchant + same card + same second.
     Some duplicates hide because one copy has a missing field -> keep the most
     complete copy.
  3. Never invent information: a missing channel becomes "Unknown" (not a random
     guess). A missing category is filled from the merchant's own category,
     which is safe because every merchant has exactly one category.
  4. Privacy by design: masked_pan is replaced by a salted one-way card_token
     (for unique-card / repeat-customer features) and a card_bin prefix.
     The masked card number never leaves this step.
  5. Flag, don't remove, outliers: very large amounts can be the SPIKE_AMOUNT
     signal itself.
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
SETTLED_STATUS = {"Accepted", "Refunded"}  # money actually moved
WEEKEND = {4, 5}  # Friday, Saturday (Algeria)
TOKEN_SALT = "satim-technocraft-2026"  # fixed so train/test tokens are consistent


def card_token(pan: str) -> str:
    return hashlib.sha256((TOKEN_SALT + pan).encode()).hexdigest()[:12]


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


def clean(raw: pd.DataFrame, invalid_amount_policy: str = "drop-settled") -> tuple[pd.DataFrame, dict]:
    rep: dict = {"rows_in": int(len(raw))}
    df = raw.copy()

    # --- 0. normalise text -------------------------------------------------------
    for c in ["merchant_id", "masked_pan", "payment_channel", "transaction_status", "merchant_category"]:
        df[c] = df[c].astype("string").str.strip().replace({"": pd.NA})
    df["ts"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    rep["unparseable_dates_dropped"] = int(df["ts"].isna().sum())
    df = df[df["ts"].notna()]
    rep["missing_merchant_dropped"] = int(df["merchant_id"].isna().sum())
    df = df[df["merchant_id"].notna()]

    # --- 1. duplicates -------------------------------------------------------------
    rep["exact_duplicates_removed"] = int(df.duplicated().sum())
    df = df.drop_duplicates()
    # hidden duplicates: same merchant/card/second, one copy has a missing field
    df["_completeness"] = df[["amount", "payment_channel", "merchant_category"]].notna().sum(axis=1)
    df = df.sort_values(KEY + ["_completeness"], ascending=[True, True, True, False])
    before = len(df)
    # fill gaps inside each duplicate group from the more complete copy, then keep one
    grp = df.groupby(KEY, sort=False)
    for c in ["amount", "payment_channel", "merchant_category"]:
        df[c] = grp[c].transform("first")
    df = df.drop_duplicates(subset=KEY, keep="first")
    rep["hidden_duplicates_removed"] = int(before - len(df))
    df = df.drop(columns="_completeness")

    # --- 2. status -------------------------------------------------------------------
    unknown_status = ~df["transaction_status"].isin(VALID_STATUS)
    rep["unknown_status"] = int(unknown_status.sum())
    df.loc[unknown_status, "transaction_status"] = "Unknown"

    # --- 3. amount: keep the row, flag the amount ---------------------------------------
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    issue = np.select(
        [df["amount"].isna(), df["amount"] < 0, df["amount"] == 0],
        ["missing", "negative", "zero"],
        default="ok",
    )
    df["amount_issue"] = issue
    # Team rule: a SETTLED transaction (Accepted / Refunded) moved money, so a
    # missing / zero / negative amount makes the record impossible -> drop it.
    # A Declined / Cancelled transaction moved no money: it is still a real
    # attempt (counts for volume and rejection rate) -> keep it, flag the amount.
    if invalid_amount_policy == "drop-settled":
        bad_settled = df["amount_issue"].ne("ok") & df["transaction_status"].isin(SETTLED_STATUS)
        rep["invalid_amount_settled_dropped"] = df.loc[bad_settled, "amount_issue"].value_counts().to_dict()
        df = df[~bad_settled].copy()
    df["amount_valid"] = df["amount_issue"].eq("ok")
    df["amount_raw"] = df["amount"]
    df.loc[~df["amount_valid"], "amount"] = np.nan  # excluded from amount statistics only
    rep["amount_issues_flagged_kept"] = df["amount_issue"].value_counts().drop("ok", errors="ignore").to_dict()

    # robust per-merchant outlier flag (NOT removed)
    df["amount_outlier"] = flag_amount_outliers(df)
    rep["amount_outliers_flagged_kept"] = int(df["amount_outlier"].sum())

    # --- 4. channel: honest "Unknown" -------------------------------------------------
    df["channel_missing"] = df["payment_channel"].isna()
    df["payment_channel"] = df["payment_channel"].fillna("Unknown")
    rep["channel_missing_set_unknown"] = int(df["channel_missing"].sum())

    # --- 5. category: from the merchant's own (unique) category -------------------------
    cat_map = df.dropna(subset=["merchant_category"]).groupby("merchant_id")["merchant_category"] \
                .agg(lambda s: s.mode().iloc[0])
    multi = df.dropna(subset=["merchant_category"]).groupby("merchant_id")["merchant_category"].nunique()
    rep["merchants_with_multiple_categories"] = int((multi > 1).sum())
    df["category_imputed"] = df["merchant_category"].isna()
    df["merchant_category"] = df["merchant_category"].fillna(df["merchant_id"].map(cat_map)).fillna("Unknown")
    rep["category_imputed"] = int(df["category_imputed"].sum())

    # --- 6. privacy: tokenise the card ----------------------------------------------------
    df["card_bin"] = df["masked_pan"].str.replace(" ", "").str[:6]
    df["card_token"] = df["masked_pan"].map(card_token)
    df = df.drop(columns="masked_pan")

    # --- 7. time helpers -------------------------------------------------------------------
    df["date"] = df["ts"].dt.strftime("%Y-%m-%d")
    df["hour"] = df["ts"].dt.hour
    df["day_of_week"] = df["ts"].dt.dayofweek
    df["is_weekend"] = df["day_of_week"].isin(WEEKEND)
    df["transaction_date"] = df["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    df = df.drop(columns="ts").sort_values(["transaction_date", "merchant_id"]).reset_index(drop=True)

    cols = ["merchant_id", "transaction_date", "date", "hour", "day_of_week", "is_weekend",
            "amount", "amount_raw", "amount_valid", "amount_issue", "amount_outlier",
            "payment_channel", "channel_missing", "transaction_status",
            "merchant_category", "category_imputed", "card_bin", "card_token"]
    df = df[cols]
    rep["rows_out"] = int(len(df))
    rep["merchants"] = int(df["merchant_id"].nunique())
    rep["date_range"] = [df["date"].min(), df["date"].max()]
    return df, rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--invalid-amount-policy", choices=["drop-settled", "keep"], default="drop-settled",
                    help="drop-settled: drop Accepted/Refunded rows with missing/zero/negative amount "
                         "(team rule); keep: keep every row and only flag the amount")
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
