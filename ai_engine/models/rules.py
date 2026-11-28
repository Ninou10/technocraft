"""Business rules on single payments (configurable). They run beside the anomaly engine and NEVER change
y_pred_anomalies.csv: a rule says "this breaks a policy", an anomaly says "this merchant behaves unlike itself".

    CONTACTLESS_CAP  accepted contactless payment above the cap (team rule: any amount above it is CRITICAL)
    FOOD_AMOUNT_LIMIT  accepted Food & Dining payment above 25,000 DZD (team rule: the further above, the more critical)
    DOUBLE_RECORD    one payment recorded twice a few seconds apart (merged by cleaning): possible duplicate charge
    RETRY_DECLINED   a declined payment retried by the same card at the same merchant within 10 minutes
    ZERO_OR_TINY_AMOUNT  accepted payment of 0 DZD or implausibly small for this merchant (flagged, never dropped)

When a rule fires on most payments of the whole network, it is reported ONCE as a network finding (the rule or
its threshold does not match the data), not as hundreds of merchant alerts.
"""
from __future__ import annotations

import pandas as pd

RULES = {
    "CONTACTLESS_CAP": {"enabled": True, "cap_dzd": 2500, "criticality": "CRITICAL"},
    # team rule ("ta3 lfood"): nobody pays 50,000 DZD for food. Level from how far above the limit (models/priority.py
    # food_limit_score: x1 LOW 20, x3 MEDIUM 40, x9 HIGH 60, x27 CRITICAL 80). Measured: 1 payment in X_train, 0 in X_test.
    "FOOD_AMOUNT_LIMIT": {"enabled": True, "category": "Food & Dining", "limit_dzd": 25000},
    "DOUBLE_RECORD": {"enabled": True, "criticality": "MEDIUM"},
    "RETRY_DECLINED": {"enabled": True, "criticality": "LOW"},
    "ZERO_OR_TINY_AMOUNT": {"enabled": True, "criticality": "LOW"},
    # N9: refunds and cancellations worth more than the day's accepted sales (the merchant lost money that day)
    "REFUNDS_ABOVE_SALES": {"enabled": True, "criticality": "HIGH"},
    # team proposal, widened: payment above its category's historical Q3 + 6 x IQR (instead of 1.5); repeats
    # within 7 days raise the level (ISOLATED -> REPEATED_WARNING -> RECURRING), one occurrence per merchant-day.
    # Measured on the labelled period: x3 fires on 16.6% of merchant-days, x6 on 2.2% (4 of 4 labelled spike days),
    # x10 on 0.4% (2 of 4).
    "CATEGORY_AMOUNT_SPIKE": {"enabled": True, "iqr_factor": 6.0, "categories": None, "window_days": 7,
                              "levels": {"ISOLATED": "LOW", "REPEATED_WARNING": "MEDIUM", "RECURRING": "HIGH"}},
}


def category_fences(history: pd.DataFrame, factor: float) -> pd.DataFrame:
    v = history[history["amount_valid"].astype(bool) & history["amount"].gt(0)]
    q = v.groupby("merchant_category")["amount"].quantile([0.25, 0.75]).unstack()
    q.columns = ["q1", "q3"]
    q["upper"] = q["q3"] + factor * (q["q3"] - q["q1"])
    return q
NETWORK_FINDING_SHARE = 0.30


def rule_alerts(tx: pd.DataFrame, history: pd.DataFrame | None = None) -> tuple[pd.DataFrame, list[dict]]:
    """Clean transactions -> (alerts per merchant-day and rule, network findings).
    history: earlier clean transactions, used for the category amount fences (default: tx itself)."""
    rows, findings = [], []
    key = ["merchant_id", "date"]
    cfg = RULES["CATEGORY_AMOUNT_SPIKE"]
    if cfg["enabled"]:
        fences = category_fences(history if history is not None else tx, cfg["iqr_factor"])
        t = tx.join(fences, on="merchant_category")
        if cfg["categories"]:
            t = t[t["merchant_category"].isin(cfg["categories"])]
        over = t[t["amount"].gt(t["upper"])]
        g = over.groupby(key).agg(n=("amount", "size"), max_amount=("amount", "max"),
                                  q3=("q3", "first"), upper=("upper", "first")).reset_index()
        g["d"] = pd.to_datetime(g["date"])
        g = g.sort_values(["merchant_id", "d"])
        g["recurrence"] = g.groupby("merchant_id")["d"].transform(
            lambda s: [int(((s <= x) & (s > x - pd.Timedelta(days=cfg["window_days"]))).sum()) for x in s])
        status = g["recurrence"].map(lambda k: "ISOLATED" if k == 1 else "REPEATED_WARNING" if k == 2 else "RECURRING")
        g["rule"], g["criticality"] = "CATEGORY_AMOUNT_SPIKE", status.map(cfg["levels"])
        g["detail"] = [f"{int(r.n)} payment(s) above the category limit {r.upper:,.0f} DZD (Q3 {r.q3:,.0f}); largest "
                       f"{r.max_amount:,.0f} DZD, +{(r.max_amount / r.q3 - 1) * 100:.0f}% over Q3; {s} "
                       f"({int(r.recurrence)} day(s) in {cfg['window_days']})".replace(",", " ")
                       for r, s in zip(g.itertuples(), status)]
        rows.append(g.drop(columns=["d", "q3", "upper", "recurrence"]))
    if RULES["CONTACTLESS_CAP"]["enabled"]:
        cap = RULES["CONTACTLESS_CAP"]["cap_dzd"]
        nfc = tx["payment_channel"].astype(str).str.startswith("Contactless") & tx["transaction_status"].eq("Accepted")
        over = nfc & tx["amount"].gt(cap)
        share = float(over.sum() / max(nfc.sum(), 1))
        g = tx[over].groupby(key).agg(n=("amount", "size"), max_amount=("amount", "max"),
                                      over_amount=("amount", "sum")).reset_index()
        g["rule"], g["criticality"] = "CONTACTLESS_CAP", RULES["CONTACTLESS_CAP"]["criticality"]
        g["detail"] = g.apply(lambda r: f"{int(r['n'])} accepted contactless payment(s) above {cap:,} DZD "
                                        f"(largest {r['max_amount']:,.0f} DZD)".replace(",", " "), axis=1)
        rows.append(g)
        if share >= NETWORK_FINDING_SHARE:
            findings.append({"rule": "CONTACTLESS_CAP", "share": round(share, 3), "payments": int(over.sum()),
                             "merchants": int(tx.loc[over, "merchant_id"].nunique()),
                             "text": f"{share:.0%} of accepted contactless payments are above {cap:,} DZD at "
                                     f"{tx.loc[over, 'merchant_id'].nunique()} merchants: the cap is not applied in "
                                     f"this data or its value is different. Check the cap before alerting merchants."
                                     .replace(",", " ")})
    if RULES["FOOD_AMOUNT_LIMIT"]["enabled"]:
        cfg_f = RULES["FOOD_AMOUNT_LIMIT"]
        over = (tx["merchant_category"].eq(cfg_f["category"]) & tx["transaction_status"].eq("Accepted")
                & tx["amount"].gt(cfg_f["limit_dzd"]))
        g = tx[over].groupby(key).agg(n=("amount", "size"), max_amount=("amount", "max"),
                                      over_amount=("amount", "sum")).reset_index()
        g["rule"] = "FOOD_AMOUNT_LIMIT"
        g["criticality"] = ""   # set from the distance above the limit (models/priority.py rule_anomalies)
        g["detail"] = [f"{int(r.n)} accepted Food & Dining payment(s) above {cfg_f['limit_dzd']:,} DZD (largest "
                       f"{r.max_amount:,.0f} DZD, x{r.max_amount / cfg_f['limit_dzd']:.1f} the limit)".replace(",", " ")
                       for r in g.itertuples()]
        rows.append(g)
    if RULES["DOUBLE_RECORD"]["enabled"] and "dup_count" in tx:
        d = tx[tx["dup_count"].fillna(1).astype(int) > 1]
        g = d.groupby(key).agg(n=("dup_count", lambda s: int((s - 1).sum())), max_amount=("amount", "max")).reset_index()
        g["rule"], g["criticality"] = "DOUBLE_RECORD", RULES["DOUBLE_RECORD"]["criticality"]
        g["detail"] = g["n"].map(lambda n: f"{n} payment(s) recorded twice within 2 minutes (same card, same amount): "
                                           f"check with the acquiring bank that the customer was debited once")
        rows.append(g)
    if RULES["RETRY_DECLINED"]["enabled"] and "is_retry" in tx:
        r = tx[tx["is_retry"].astype(str).str.lower().eq("true")]
        g = r.groupby(key).agg(n=("is_retry", "size"), max_amount=("amount", "max")).reset_index()
        g["rule"], g["criticality"] = "RETRY_DECLINED", RULES["RETRY_DECLINED"]["criticality"]
        g["detail"] = g["n"].map(lambda n: f"{n} declined payment(s) tried again by the same card within 10 minutes")
        rows.append(g)
    if RULES["ZERO_OR_TINY_AMOUNT"]["enabled"] and "amount_issue" in tx:
        z = tx[tx["transaction_status"].eq("Accepted") & (tx["amount_issue"].eq("zero")
                                                          | tx.get("amount_low_outlier", pd.Series(False, index=tx.index)).astype(bool))]
        g = z.groupby(key).agg(n=("amount_issue", "size"), max_amount=("amount", "max")).reset_index()
        g["rule"], g["criticality"] = "ZERO_OR_TINY_AMOUNT", RULES["ZERO_OR_TINY_AMOUNT"]["criticality"]
        g["detail"] = g["n"].map(lambda n: f"{n} accepted payment(s) with a zero or implausibly small amount "
                                           f"(card check or entry error): kept for counts, left out of amount statistics")
        rows.append(g)
    if RULES["REFUNDS_ABOVE_SALES"]["enabled"]:
        v = tx[tx["amount"].notna()]
        sales = v[v["transaction_status"].eq("Accepted")].groupby(key)["amount"].sum()
        back = v[v["transaction_status"].isin(["Refunded", "Cancelled"])].groupby(key)["amount"].agg(["sum", "size"])
        both = back.join(sales.rename("sales"), how="left").fillna({"sales": 0.0})
        hit = both[both["sum"] > both["sales"]].reset_index()
        hit["n"], hit["max_amount"] = hit["size"].astype(int), hit["sum"]
        hit["rule"], hit["criticality"] = "REFUNDS_ABOVE_SALES", RULES["REFUNDS_ABOVE_SALES"]["criticality"]
        hit["detail"] = [f"refunds and cancellations worth {r['sum']:,.0f} DZD vs {r['sales']:,.0f} DZD of accepted sales"
                         .replace(",", " ") for _, r in hit.iterrows()]
        rows.append(hit[key + ["n", "max_amount", "rule", "criticality", "detail"]])
    cols = key + ["rule", "n", "max_amount", "over_amount", "criticality", "detail"]
    out = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=cols)
    out = out.reindex(columns=cols)
    out["over_amount"] = out["over_amount"].fillna(0.0)
    return out, findings
