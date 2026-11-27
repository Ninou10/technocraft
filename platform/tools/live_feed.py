"""Simulated bank database for the real-time analysis demo: replays a transactions file into a SQLite table.

    python platform/tools/live_feed.py --db platform/backend/var/bank.db --source platform/test_data/test4.xlsx
    python platform/tools/live_feed.py --db ... --source ... --step 6h --every 10     # 6 hours of data every 10 s
    python platform/tools/live_feed.py --db ... --source ... --all                    # everything at once

The table `transactions` has an auto-increment `id` (the platform's read position) and the columns of the official
files. Running the command again continues after the last transaction already in the table; --reset starts over.
In Parameters, choose "SQLite file", the same --db path, table `transactions`, read position column `id`.
"""
from __future__ import annotations

import argparse
import sqlite3
import time
from pathlib import Path

import pandas as pd

COLUMNS = ["merchant_id", "masked_pan", "transaction_date", "amount", "payment_channel", "transaction_status",
           "merchant_category"]
DDL = """CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, merchant_id TEXT, masked_pan TEXT, transaction_date TEXT, amount REAL,
    payment_channel TEXT, transaction_status TEXT, merchant_category TEXT)"""


def create(db: Path, reset: bool = False) -> None:
    db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db) as con:
        if reset:
            con.execute("DROP TABLE IF EXISTS transactions")
        con.execute(DDL)


def read_source(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path, dtype=str) if path.suffix.lower() == ".xlsx" else pd.read_csv(path, dtype=str)
    df = df[COLUMNS].copy()
    df["_ts"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    df["transaction_date"] = df["_ts"].dt.strftime("%Y-%m-%d %H:%M:%S").fillna(df["transaction_date"])
    return df.sort_values("_ts", kind="stable").reset_index(drop=True)


def insert(db: Path, rows: pd.DataFrame) -> int:
    values = rows[COLUMNS].astype(object).where(rows[COLUMNS].notna(), None).values.tolist()
    with sqlite3.connect(db, timeout=10) as con:
        con.executemany(f"INSERT INTO transactions ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})", values)
    return len(values)


def last_in_table(db: Path) -> pd.Timestamp | None:
    with sqlite3.connect(db) as con:
        v = con.execute("SELECT max(transaction_date) FROM transactions").fetchone()[0]
    return pd.Timestamp(v) if v else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", required=True, type=Path, help="SQLite file of the simulated bank database")
    ap.add_argument("--source", required=True, type=Path, help="CSV or Excel file to replay")
    ap.add_argument("--step", default="1D", help="data time added per tick, e.g. 1D, 6h, 30min (default 1D)")
    ap.add_argument("--every", type=float, default=15, help="seconds between ticks (default 15)")
    ap.add_argument("--all", action="store_true", help="insert everything at once and stop")
    ap.add_argument("--reset", action="store_true", help="empty the table first")
    a = ap.parse_args()

    create(a.db, a.reset)
    src = read_source(a.source)
    done = last_in_table(a.db)
    if done is not None:
        src = src[src["_ts"] > done]
        print(f"table already has data up to {done}; continuing after it")
    if src.empty:
        print("nothing left to insert")
        return
    if a.all:
        print(f"inserted {insert(a.db, src)} rows ({src['_ts'].min()} -> {src['_ts'].max()})")
        return
    step = pd.Timedelta(a.step.upper() if a.step[-1:] in "dD" else a.step)
    t = src["_ts"].min().normalize()
    while t <= src["_ts"].max():
        chunk = src[(src["_ts"] >= t) & (src["_ts"] < t + step)]
        n = insert(a.db, chunk) if len(chunk) else 0
        print(f"{pd.Timestamp.now():%H:%M:%S}  {t:%Y-%m-%d %H:%M} + {a.step}: {n} rows", flush=True)
        t += step
        time.sleep(a.every)
    print("replay finished")


if __name__ == "__main__":
    main()
