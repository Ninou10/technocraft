"""
Automatic rule checks for the cleaned and the augmented training data.
Exits with code 1 if any rule is broken, so it can guard the pipeline / CI.

    python pipeline/validate_data.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RAW_TX = ROOT / "Data/X_train_transactions.csv"
RAW_LAB = ROOT / "Data/y_train_labels.csv"
CLEAN = ROOT / "artifacts" / "X_train_clean.csv"
REPORT = ROOT / "artifacts" / "X_train_clean.report.json"
AUG_TX = ROOT / "augmented" / "X_train_augmented.csv"
AUG_LAB = ROOT / "augmented" / "y_train_augmented.csv"
AUG_LOG = ROOT / "augmented" / "injection_log.csv"

STATUSES = {"Accepted", "Declined", "Refunded", "Cancelled"}
CHANNELS = {"E-commerce (CIB / Edahabia)", "TPE / POS Terminal", "Mobile App",
            "Contactless / NFC", "Bank Transfer / Virement", "Unknown"}
MIN_HISTORY_DAYS = 21

results: list[tuple[bool, str, str]] = []


def check(ok: bool, rule: str, detail: str = "") -> None:
    results.append((bool(ok), rule, detail))


def transaction_rules(df: pd.DataFrame, name: str) -> None:
    """Rules every transaction file must satisfy (clean AND augmented)."""
    check("masked_pan" not in df.columns, f"[{name}] no card number column (privacy)")
    check(not df["card_token"].astype(str).str.contains(r"\*|\d{4} \d{2}", regex=True).any(),
          f"[{name}] card_token is not a card number")
    check(df.duplicated().sum() == 0, f"[{name}] no exact duplicates", f"{df.duplicated().sum()} found")
    k = df.duplicated(["merchant_id", "card_token", "transaction_date"]).sum()
    check(k == 0, f"[{name}] no hidden duplicates (same merchant, card, second)", f"{k} found")
    for c in ["merchant_id", "transaction_date", "payment_channel", "transaction_status", "merchant_category"]:
        check(df[c].notna().all(), f"[{name}] no missing {c}", f"{df[c].isna().sum()} missing")
    check(set(df["transaction_status"]) <= STATUSES, f"[{name}] only known statuses",
          str(set(df["transaction_status"]) - STATUSES))
    check(set(df["payment_channel"]) <= CHANNELS, f"[{name}] only known channels (missing -> Unknown)",
          str(set(df["payment_channel"]) - CHANNELS))
    settled_bad = df["transaction_status"].isin(["Accepted", "Refunded"]) & ~df["amount_valid"].astype(bool)
    check(settled_bad.sum() == 0, f"[{name}] no Accepted/Refunded row with missing/zero/negative amount",
          f"{settled_bad.sum()} found")
    check((df["amount"].isna() == ~df["amount_valid"].astype(bool)).all(),
          f"[{name}] invalid amounts are excluded from amount statistics")
    check((df.loc[df["amount_valid"].astype(bool), "amount"] > 0).all(),
          f"[{name}] every valid amount is > 0")
    cats = df.groupby("merchant_id")["merchant_category"].nunique()
    check((cats == 1).all(), f"[{name}] one category per merchant")
    ts = pd.to_datetime(df["transaction_date"], errors="coerce")
    check(ts.notna().all(), f"[{name}] every timestamp parses")
    check((ts.dt.strftime("%Y-%m-%d") == df["date"]).all(), f"[{name}] date column matches timestamp")


def main() -> int:
    raw = pd.read_csv(RAW_TX)
    lab = pd.read_csv(RAW_LAB)
    clean = pd.read_csv(CLEAN)
    rep = json.loads(REPORT.read_text())

    # ------------------------------------------------------------------ clean
    transaction_rules(clean, "clean")
    removed = (rep["exact_duplicates_removed"] + rep["hidden_duplicates_removed"]
               + rep.get("unparseable_dates_dropped", 0) + rep.get("missing_merchant_dropped", 0)
               + sum(rep.get("invalid_amount_settled_dropped", {}).values()))
    check(len(raw) - removed == len(clean), "[clean] every removed row is accounted for in the report",
          f"raw {len(raw)} - removed {removed} vs clean {len(clean)}")
    check(rep["rows_out"] == len(clean), "[clean] report matches file")
    check(set(clean["merchant_id"]) == set(lab["merchant_id"]), "[clean] same 35 merchants as the labels")
    check(not any(c.endswith("_imputed") and c not in ("category_imputed",) for c in clean.columns),
          "[clean] channel is never guessed (no channel_imputed)")

    # ------------------------------------------------------------------ augmented
    aug = pd.read_csv(AUG_TX)
    alab = pd.read_csv(AUG_LAB)
    log = pd.read_csv(AUG_LOG)
    transaction_rules(aug.drop(columns="is_synthetic"), "augmented")

    real = aug[aug["is_synthetic"] == 0][clean.columns]
    cols = list(clean.columns)
    same = real.sort_values(cols).reset_index(drop=True).astype(str).equals(
        clean.sort_values(cols).reset_index(drop=True).astype(str))
    check(same, "[augmented] real transactions are byte-for-byte the cleaned data (never modified)")

    rl = alab[alab["is_synthetic"] == 0][lab.columns]
    same_lab = rl.sort_values(["merchant_id", "date"]).reset_index(drop=True).equals(
        lab.sort_values(["merchant_id", "date"]).reset_index(drop=True))
    check(same_lab, "[augmented] real labels identical to Data/y_train_labels.csv")

    syn = aug[aug["is_synthetic"] == 1]
    check(syn["merchant_id"].str.startswith("SYN-").all(), "[augmented] every synthetic row is on a virtual SYN- merchant")
    check(not aug.loc[aug["merchant_id"].str.startswith("MER-"), "is_synthetic"].astype(bool).any(),
          "[augmented] no synthetic row on a real merchant")
    check(alab.loc[alab["merchant_id"].str.startswith("SYN-"), "is_synthetic"].eq(1).all(),
          "[augmented] every virtual-merchant label is flagged is_synthetic=1")

    first_day = pd.to_datetime(lab["date"]).min()
    hist = (pd.to_datetime(log["start"]) - first_day).dt.days
    check((hist >= MIN_HISTORY_DAYS).all(), f"[augmented] every injected episode has >= {MIN_HISTORY_DAYS} days of normal history",
          f"min {hist.min()}")
    if "split" in log:
        from pipeline.splits import split_windows
        w = split_windows(lab["date"])
        inside = [(w[s][0] <= st and en <= w[s][1]) for s, st, en in zip(log["split"], log["start"], log["end"])]
        check(all(inside), "[augmented] every injected episode lies fully inside its train / cv / test window",
              f"{len(inside) - sum(inside)} outside")
        tag_ok = [mid.startswith(f"SYN-{s[:2].upper()}-") for mid, s in zip(log["merchant_id"], log["split"])]
        check(all(tag_ok), "[augmented] virtual merchant id names its window (SYN-TR / SYN-CV / SYN-TE)")
    inj = alab[alab["episode_id"].astype(str).str.match(r"^(EP|SYS)")]
    check(len(inj) == int(log["days"].sum()), "[augmented] injected anomaly days match the injection log",
          f"labels {len(inj)} vs log {int(log['days'].sum())}")
    check(inj["is_anomaly"].eq(1).all(), "[augmented] injected days are labelled anomalies")

    # ------------------------------------------------------------------ report
    width = max(len(r) for _, r, _ in results)
    failed = 0
    for ok, rule, detail in results:
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {rule:<{width}}  {'' if ok else detail}")
    print(f"\n{len(results) - failed}/{len(results)} rules passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
