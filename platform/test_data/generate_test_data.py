"""Generate test2.xlsx (existing + new merchants) and test3.xlsx (new merchants only) with designed scenarios.

The data is NOT produced by the model: each merchant-day is drawn at random (Poisson payment counts, log-normal
amounts, channel / status / hour mixes) from the merchant's own historical statistics in X_train_transactions.csv,
then the scenarios below are written in on purpose. The expected output is therefore known before scoring.

    python platform/test_data/generate_test_data.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RAW = HERE.parents[1] / "ai_engine" / "data" / "raw" / "X_train_transactions.csv"
DATES = pd.date_range("2026-10-25", "2026-11-13").strftime("%Y-%m-%d").tolist()
HOLIDAY, HOLIDAY_FACTOR = "2026-11-01", 0.62
ECOM = "E-commerce (CIB / Edahabia)"
rng = np.random.default_rng(2026)


def history_profiles() -> dict:
    tx = pd.read_csv(RAW)
    tx = tx[tx["merchant_id"].notna() & tx["transaction_status"].notna()].copy()
    ts = pd.to_datetime(tx["transaction_date"], errors="coerce")
    tx["date"], tx["hour"], tx["wd"] = ts.dt.strftime("%Y-%m-%d"), ts.dt.hour, ts.dt.dayofweek
    tx["amount"] = pd.to_numeric(tx["amount"], errors="coerce")
    daily = tx.groupby(["date", "wd"]).size().reset_index(name="n")
    wd_factor = (daily.groupby("wd")["n"].mean() / daily["n"].mean()).to_dict()
    profiles = {}
    for mid, g in tx.groupby("merchant_id"):
        amt = g.loc[(g["transaction_status"] == "Accepted") & (g["amount"] > 0), "amount"]
        profiles[mid] = {
            "category": g["merchant_category"].dropna().mode().iloc[0],
            "per_day": len(g) / g["date"].nunique(),
            "channels": g["payment_channel"].dropna().value_counts(normalize=True).to_dict(),
            "status": g["transaction_status"].value_counts(normalize=True).to_dict(),
            "log_median": float(np.log(amt.median())), "log_sd": float(np.log(amt).std()),
            "hours": g["hour"].value_counts(normalize=True).sort_index().to_dict()}
    return profiles, wd_factor


def new_profile(category, per_day, channels, median_amount):
    return {"category": category, "per_day": per_day, "channels": channels,
            "status": {"Accepted": 0.93, "Declined": 0.035, "Cancelled": 0.02, "Refunded": 0.015},
            "log_median": float(np.log(median_amount)), "log_sd": 0.55, "hours": {h: 1 / 24 for h in range(24)}}


def draw(p: dict) -> dict:
    keys = list(p)
    return keys[rng.choice(len(keys), p=np.array(list(p.values())) / sum(p.values()))]


def day_rows(mid, prof, date, n, wd_factor, max_hour=24):
    rows = []
    hours = {h: w for h, w in prof["hours"].items() if h < max_hour} or {0: 1.0}
    for _ in range(n):
        h = draw(hours)
        rows.append({"merchant_id": mid,
                     "masked_pan": f"{rng.integers(4000, 6999)} {rng.integers(10, 99)}** **** {rng.integers(1000, 9999)}",
                     "transaction_date": f"{date} {h:02d}:{rng.integers(0, 60):02d}:{rng.integers(0, 60):02d}",
                     "amount": round(float(np.exp(rng.normal(prof["log_median"], prof["log_sd"]))), 2),
                     "payment_channel": draw(prof["channels"]), "transaction_status": draw(prof["status"]),
                     "merchant_category": prof["category"]})
    return rows


def build(merchants: dict, scenarios: dict, wd_factor: dict, ecom_outage: bool):
    rows, expected = [], []
    for mid, prof in merchants.items():
        for date in DATES:
            wd = pd.Timestamp(date).dayofweek
            mu = prof["per_day"] * wd_factor.get(wd, 1.0) * (HOLIDAY_FACTOR if date == HOLIDAY else 1.0)
            sc = scenarios.get((mid, date))
            kind = sc[0] if sc else None
            n = int(rng.poisson(mu))
            max_hour = 24
            if kind == "INTERRUPTION":
                n = 0
            elif kind == "DROP_VOLUME":
                n = int(rng.poisson(mu * 0.25))
            elif kind == "ATYPICAL_SURGE":
                n = int(rng.poisson(mu * 3.5))
            elif kind == "PARTIAL_OUTAGE":
                max_hour = 10
                n = int(rng.poisson(mu * 10 / 24))
            day = day_rows(mid, prof, date, n, wd_factor, max_hour)
            if kind == "SPIKE_AMOUNT":
                for r in day:
                    r["amount"] = round(r["amount"] * 4, 2)
            if kind == "SPIKE_DECLINED":
                for r in day:
                    if rng.random() < 0.55:
                        r["transaction_status"] = "Declined"
            outage_hit = ecom_outage and date == "2026-11-10" and prof["channels"].get(ECOM, 0) >= 0.35
            if outage_hit:
                for r in day:
                    if r["payment_channel"] == ECOM and rng.random() < 0.85:
                        r["transaction_status"] = "Declined"
            rows += day
            if sc:
                expected.append((mid, date, sc[1], kind, sc[2]))
            elif outage_hit:
                expected.append((mid, date, "ANOMALY", "CHANNEL_OUTAGE", "E-commerce gateway rejecting ~85% of payments at several merchants"))
            elif date == HOLIDAY:
                expected.append((mid, date, "normal", "", "Public holiday: every merchant ~38% quieter - must NOT be flagged"))
            else:
                expected.append((mid, date, "normal", "", ""))
    tx = pd.DataFrame(rows).sort_values("transaction_date").reset_index(drop=True)
    exp = pd.DataFrame(expected, columns=["merchant_id", "date", "expected", "expected_type", "scenario"])
    return tx, exp


T4_DATES = pd.date_range("2026-11-14", "2026-12-13").strftime("%Y-%m-%d").tolist()
BANK = "Bank Transfer / Virement"


def make_test4(wd_factor: dict):
    """10 never-seen merchants, Nov 14 - Dec 13; 3 normal weeks, then anomaly types the model was never trained on."""
    pos, nfc, app = "TPE / POS Terminal", "Contactless / NFC", "Mobile App"
    m = {"MER-9501": new_profile("Food & Dining", 16, {pos: 0.6, nfc: 0.3, app: 0.1}, 2200),
         "MER-9502": new_profile("Groceries & Supermarkets", 22, {pos: 0.7, nfc: 0.3}, 4000),
         "MER-9503": new_profile("Retail & Apparel", 14, {pos: 0.6, ECOM: 0.25, nfc: 0.15}, 6500),
         "MER-9504": new_profile("Electronics & Tech", 12, {pos: 0.55, ECOM: 0.3, app: 0.15}, 28000),
         "MER-9505": new_profile("Travel & Hospitality", 10, {ECOM: 0.6, app: 0.3, pos: 0.1}, 45000),
         "MER-9506": new_profile("Healthcare & Pharmacy", 18, {pos: 0.7, nfc: 0.3}, 3500),
         "MER-9507": new_profile("Digital Services & Telecom", 20, {app: 0.6, ECOM: 0.4}, 1500),
         "MER-9508": new_profile("Food & Dining", 15, {pos: 0.6, nfc: 0.4}, 2000),
         "MER-9509": new_profile("Retail & Apparel", 18, {pos: 0.6, ECOM: 0.2, nfc: 0.2}, 5500),
         "MER-9510": new_profile("Electronics & Tech", 13, {pos: 0.6, ECOM: 0.3, app: 0.1}, 30000)}
    decline_days = T4_DATES[17:]
    plan = {
        "MER-9503": (T4_DATES[21:24], "NIGHT_SHIFT", "All payments move to 01:00-05:00 (same volume) - unusual timing",
                     "likely: the day shows a ~20 h silence, caught as 'activity stopped during the day'"),
        "MER-9504": (T4_DATES[22:24], "CHANNEL_SWITCH", "Every payment goes through Bank Transfer, a channel never used before",
                     "likely: its usual channels drop to zero ('one channel stopped')"),
        "MER-9505": (T4_DATES[23:25], "REFUND_WAVE", "~40% of payments refunded (usually ~1.5%)",
                     "likely: refund signal exists (rated LOW criticality)"),
        "MER-9506": (T4_DATES[21:24], "AMOUNT_COLLAPSE", "Every amount divided by 5, same volume",
                     "unlikely: low amounts are used only as context, never alert alone (known blind spot)"),
        "MER-9507": (T4_DATES[24:25], "MICRO_PAYMENT_BURST", "x4 payments, all tiny amounts (5-50 DZD)",
                     "likely as a volume surge; the tiny amounts are not explained"),
        "MER-9508": (T4_DATES[21:24], "REPEATED_CARDS", "x2 payments, all from the same 5 cards",
                     "possible as a volume surge; the repeated cards themselves are not measured"),
        "MER-9509": (decline_days, "SLOW_DECLINE", "Activity fades steadily to ~30% over 13 days",
                     "partly: only the deepest days are likely caught (slow declines are a known weak spot)"),
        "MER-9510": (T4_DATES[20:27:2], "INTERMITTENT_OUTAGE", "No payment every other day",
                     "likely: each empty day is an interruption"),
    }
    rows, expected = [], []
    for mid, prof in m.items():
        days, kind, note, detect = plan.get(mid, ([], None, "", ""))
        cards = [f"{rng.integers(4000, 6999)} {rng.integers(10, 99)}** **** {rng.integers(1000, 9999)}" for _ in range(5)]
        for i, date in enumerate(T4_DATES):
            mu = prof["per_day"] * wd_factor.get(pd.Timestamp(date).dayofweek, 1.0)
            hit = date in days
            k = kind if hit else None
            if k == "SLOW_DECLINE":
                mu *= 1 - 0.7 * (decline_days.index(date) + 1) / len(decline_days)
            if k == "MICRO_PAYMENT_BURST":
                mu *= 4
            if k == "REPEATED_CARDS":
                mu *= 2
            n = 0 if k == "INTERMITTENT_OUTAGE" else int(rng.poisson(mu))
            p = dict(prof)
            if k == "NIGHT_SHIFT":
                p["hours"] = {h: 0.25 for h in (1, 2, 3, 4)}
            if k == "CHANNEL_SWITCH":
                p["channels"] = {BANK: 1.0}
            if k == "REFUND_WAVE":
                p["status"] = {"Accepted": 0.57, "Refunded": 0.4, "Declined": 0.03}
            day = day_rows(mid, p, date, n, wd_factor)
            for r in day:
                if k == "AMOUNT_COLLAPSE":
                    r["amount"] = round(r["amount"] / 5, 2)
                if k == "MICRO_PAYMENT_BURST":
                    r["amount"] = round(float(rng.uniform(5, 50)), 2)
                if k == "REPEATED_CARDS":
                    r["masked_pan"] = cards[rng.integers(0, 5)]
            rows += day
            expected.append((mid, date, i + 1, "ANOMALY" if hit else "normal", kind if hit else "",
                             note if hit else ("Normal control merchant" if mid not in plan else ""),
                             detect if hit else ""))
    tx = pd.DataFrame(rows).sort_values("transaction_date").reset_index(drop=True)
    exp = pd.DataFrame(expected, columns=["merchant_id", "date", "merchant_day_number", "expected", "unseen_anomaly",
                                          "scenario", "can_the_model_catch_it"])
    tx.to_excel(HERE / "test4.xlsx", index=False, sheet_name="transactions")
    exp.to_excel(HERE / "test4_expected.xlsx", index=False, sheet_name="expected")
    print(f"test4.xlsx: {len(tx)} transactions, {tx.merchant_id.nunique()} merchants | expected anomalies: "
          f"{(exp.expected == 'ANOMALY').sum()} merchant-days")
    print(exp[exp.expected == "ANOMALY"].groupby(["merchant_id", "unseen_anomaly"])["date"].agg(["min", "max", "count"]).to_string())


def main():
    profiles, wd_factor = history_profiles()
    new = {"MER-7001": new_profile("Food & Dining", 15, {"TPE / POS Terminal": 0.6, "Contactless / NFC": 0.25, "Mobile App": 0.15}, 2500),
           "MER-7002": new_profile("Electronics & Tech", 12, {"TPE / POS Terminal": 0.7, "Mobile App": 0.3}, 30000),
           "MER-7003": new_profile("Retail & Apparel", 20, {ECOM: 0.15, "TPE / POS Terminal": 0.6, "Contactless / NFC": 0.25}, 6000)}
    busy = sorted((m for m, p in profiles.items() if p["per_day"] >= 10), key=lambda m: -profiles[m]["per_day"])
    a, b, c, d, e, f = busy[:6]
    existing_sc = {}
    for mid, dates, kind, note in [
            (a, ["2026-11-03", "2026-11-04"], "INTERRUPTION", "No payment at all for 2 days (terminal / connection down) - S4"),
            (b, ["2026-11-06", "2026-11-07", "2026-11-08"], "DROP_VOLUME", "Activity falls to ~25% of normal for 3 days - S1"),
            (c, ["2026-11-09", "2026-11-10"], "ATYPICAL_SURGE", "Payments x3.5 for 2 days - S2 (volume)"),
            (d, ["2026-11-11", "2026-11-12"], "SPIKE_AMOUNT", "Every payment amount x4 for 2 days - S2 (amounts)"),
            (e, ["2026-11-04", "2026-11-05"], "SPIKE_DECLINED", "~55% of payments declined for 2 days - S3"),
            (f, ["2026-11-07"], "PARTIAL_OUTAGE", "Payments stop at 10:00 (no activity the rest of the day)")]:
        for dt in dates:
            existing_sc[(mid, dt)] = (kind, "ANOMALY", note)
    new_sc = {("MER-7002", "2026-11-10"): ("INTERRUPTION", "ANOMALY", "New merchant (day 17): no payment for 2 days"),
              ("MER-7002", "2026-11-11"): ("INTERRUPTION", "ANOMALY", "New merchant (day 18): no payment for 2 days"),
              ("MER-7003", "2026-11-12"): ("SPIKE_DECLINED", "ANOMALY", "New merchant (day 19): ~55% of payments declined"),
              ("MER-7003", "2026-10-28"): ("DROP_VOLUME", "normal",
                                           "New merchant (day 4): activity at 25% - NOT expected to be flagged: "
                                           "first-week warm-up, the model does not trust a 3-day-old merchant's volume yet")}

    tx2, exp2 = build({**profiles, **new}, {**existing_sc, **new_sc}, wd_factor, ecom_outage=True)
    tx3, exp3 = build(new, new_sc, wd_factor, ecom_outage=False)
    for name, tx, exp in (("test2", tx2, exp2), ("test3", tx3, exp3)):
        tx.to_excel(HERE / f"{name}.xlsx", index=False, sheet_name="transactions")
        exp.to_excel(HERE / f"{name}_expected.xlsx", index=False, sheet_name="expected")
        print(f"{name}.xlsx: {len(tx)} transactions, {tx.merchant_id.nunique()} merchants | expected anomalies: "
              f"{(exp.expected == 'ANOMALY').sum()} merchant-days")
    print("existing merchants with scenarios:", {a: "INTERRUPTION", b: "DROP", c: "SURGE", d: "AMOUNT", e: "DECLINED", f: "PARTIAL"})
    print("e-commerce outage on Nov 10 at:", sorted(exp2.loc[exp2.expected_type == "CHANNEL_OUTAGE", "merchant_id"]))
    make_test4(wd_factor)


if __name__ == "__main__":
    main()
