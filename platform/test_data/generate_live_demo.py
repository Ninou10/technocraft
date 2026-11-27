"""Generate live_demo.xlsx: the days right AFTER the official test file (14 - 27 Nov 2026) for the same 36 merchants,
to be replayed into a simulated bank database for the real-time analysis demo (platform/tools/live_feed.py).

Same method as generate_test_data.py: every merchant-day is drawn at random from the merchant's own history, then a few
scenarios are written in on purpose (expected answers in live_demo_expected.xlsx). Card numbers are random fake values.

    python platform/test_data/generate_live_demo.py
"""
import numpy as np
import pandas as pd

import generate_test_data as gen

DATES = pd.date_range("2026-11-14", "2026-11-27").strftime("%Y-%m-%d").tolist()
OUTAGE_DAY = "2026-11-23"


def main():
    gen.rng = np.random.default_rng(1114)
    rng = gen.rng
    profiles, wd_factor = gen.history_profiles()
    train = gen.RAW
    gen.RAW = train.with_name("X_test_transactions.csv")  # merchants that only appear in the official test file
    profiles.update({m: p for m, p in gen.history_profiles()[0].items() if m not in profiles})
    gen.RAW = train
    busy = sorted((m for m, p in profiles.items() if p["per_day"] >= 10), key=lambda m: -profiles[m]["per_day"])
    a, b, c, f = busy[0], busy[4], busy[2], busy[5]
    plan = {(a, "2026-11-18"): ("INTERRUPTION", "No payment at all (terminal / connection down)"),
            (a, "2026-11-19"): ("INTERRUPTION", "No payment at all (terminal / connection down)"),
            (b, "2026-11-21"): ("SPIKE_DECLINED", "~55% of payments declined"),
            (c, "2026-11-25"): ("ATYPICAL_SURGE", "Payments x3.5"),
            (f, "2026-11-26"): ("PARTIAL_OUTAGE", "Payments stop at 10:00")}
    rows, expected = [], []
    for mid, prof in profiles.items():
        for date in DATES:
            mu = prof["per_day"] * wd_factor.get(pd.Timestamp(date).dayofweek, 1.0)
            kind, note = plan.get((mid, date), (None, ""))
            n, max_hour = int(rng.poisson(mu)), 24
            if kind == "INTERRUPTION":
                n = 0
            elif kind == "ATYPICAL_SURGE":
                n = int(rng.poisson(mu * 3.5))
            elif kind == "PARTIAL_OUTAGE":
                n, max_hour = int(rng.poisson(mu * 10 / 24)), 10
            day = gen.day_rows(mid, prof, date, n, wd_factor, max_hour)
            if kind == "SPIKE_DECLINED":
                for r in day:
                    if rng.random() < 0.55:
                        r["transaction_status"] = "Declined"
            outage = date == OUTAGE_DAY and prof["channels"].get(gen.ECOM, 0) >= 0.35
            if outage:
                for r in day:
                    if r["payment_channel"] == gen.ECOM and rng.random() < 0.85:
                        r["transaction_status"] = "Declined"
                kind, note = "CHANNEL_OUTAGE", "E-commerce gateway rejecting ~85% of payments at several merchants"
            rows += day
            expected.append((mid, date, "ANOMALY" if kind else "normal", kind or "", note))
    tx = pd.DataFrame(rows).sort_values("transaction_date").reset_index(drop=True)
    exp = pd.DataFrame(expected, columns=["merchant_id", "date", "expected", "expected_type", "scenario"])
    tx.to_excel(gen.HERE / "live_demo.xlsx", index=False, sheet_name="transactions")
    exp.to_excel(gen.HERE / "live_demo_expected.xlsx", index=False, sheet_name="expected")
    print(f"live_demo.xlsx: {len(tx)} transactions, {tx.merchant_id.nunique()} merchants, {DATES[0]} -> {DATES[-1]} | "
          f"expected anomalies: {(exp.expected == 'ANOMALY').sum()} merchant-days")
    print(exp[exp.expected == "ANOMALY"].groupby(["expected_type"])["merchant_id"].agg(lambda s: sorted(set(s))).to_string())


if __name__ == "__main__":
    main()
