"""Group anomalous merchant-days into incidents by statistically significant shared patterns (docs/BANK_REPORTING.md)."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
from scipy.stats import binom
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .models import MerchantDay, Transaction
from .pipeline import TYPE_LABEL

CHANNELS = {"ecom": "E-commerce (CIB / Edahabia)", "pos": "TPE / POS Terminal", "app": "Mobile App",
            "nfc": "Contactless / NFC"}
FAMILY = {"INTERRUPTION": "low_activity", "DROP_VOLUME": "low_activity", "PARTIAL_OUTAGE": "low_activity",
          "CHANNEL_DROP": "low_activity", "SPIKE_DECLINED": "declines", "CHANNEL_DECLINED": "declines",
          "ATYPICAL_SURGE": "high_activity", "SPIKE_AMOUNT": "amounts", "AMOUNT_DROP": "amounts",
          "CANCELLATION_SPIKE": "cancellations_refunds", "REFUND_SPIKE": "cancellations_refunds"}
FAMILY_LABEL = {"low_activity": "drop in activity", "declines": "rise in rejected payments",
                "high_activity": "surge in activity", "amounts": "unusual payment amounts",
                "cancellations_refunds": "rise in cancellations / refunds"}
CRITICALITY = ["CRITICAL", "HIGH", "MEDIUM", "LOW", ""]
MIN_MERCHANTS, MIN_LIFT, MAX_CHANCE = 3, 2.0, 1e-3
LOSS_FAMILIES = {"low_activity", "declines"}
ISOLATED_ACTION = {
    "low_activity": ("Merchant support", "Call the merchant: payment terminal, connection, opening hours."),
    "declines": ("Merchant support", "Call the merchant and check the terminal / acquirer configuration."),
    "high_activity": ("Merchant relations", "Confirm the surge with the merchant (event, promotion, repeated submissions)."),
    "amounts": ("Merchant relations", "Confirm the unusual amounts with the merchant (price change, data entry)."),
    "cancellations_refunds": ("Merchant relations", "Ask the merchant about the cancellations / refunds (returns, service issue)."),
}


def odds(p: float) -> str:
    """Return 'about 1 in N' for a probability."""
    if p <= 1e-9:
        return "less than 1 in a billion"
    n = 1 / p
    return f"about 1 in {n:,.0f}" if n < 1e6 else f"about 1 in {n / 1e6:,.0f} million"


FACT_COLUMNS = [MerchantDay.expected_count, MerchantDay.declined_rate, MerchantDay.ref_declined_rate,
                MerchantDay.cancelled_rate, MerchantDay.ref_cancelled_rate, MerchantDay.refunded_rate,
                MerchantDay.ref_refunded_rate, MerchantDay.amount_median, MerchantDay.ref_amount_median,
                MerchantDay.max_gap_hours, MerchantDay.ref_max_gap_hours]


def _facts(row) -> dict:
    """Return the language-neutral facts of one merchant-day (used to write explanations in any language)."""
    num = lambda v: None if v is None or pd.isna(v) else round(float(v), 4)  # noqa: E731
    return {"date": row["date"], "type": row["anomaly_type"], "channel": row["failing_channel"], "mode": row["failing_mode"],
            "tx": int(row["tx_count"]), **{c.key: num(row.get(c.key)) for c in FACT_COLUMNS}}


def load_days(db: Session, start: str, end: str, category: str | None = None) -> pd.DataFrame:
    """Return every merchant-day of the period with the columns the grouping needs."""
    cols = [MerchantDay.id, MerchantDay.merchant_id, MerchantDay.date, MerchantDay.category, MerchantDay.is_anomaly,
            MerchantDay.anomaly_type, MerchantDay.criticality, MerchantDay.anomaly_score, MerchantDay.impact_dzd,
            MerchantDay.episode_id, MerchantDay.explanation, MerchantDay.failing_channel, MerchantDay.failing_mode,
            MerchantDay.channel_evidence, MerchantDay.channels_used, MerchantDay.tx_count, *FACT_COLUMNS]
    q = select(*cols).where(MerchantDay.date >= start, MerchantDay.date <= end)
    if category:
        q = q.where(MerchantDay.category == category)
    return pd.DataFrame(db.execute(q).all(), columns=[c.key for c in cols])


def _label(row) -> str:
    """Return the anomaly type label; a network-type alert seen at one merchant is named after its failing channel."""
    if row.anomaly_type == "CHANNEL_OUTAGE" and row.failing_channel in CHANNELS:
        what = "rejections" if str(row.failing_mode).startswith("declines") else "activity drop"
        return f"{CHANNELS[row.failing_channel]} {what}"
    return TYPE_LABEL.get(row.anomaly_type, row.anomaly_type)


def _family(row) -> str:
    if row.anomaly_type == "CHANNEL_OUTAGE":
        return "declines" if row.failing_mode == "declines" else "low_activity"
    return FAMILY.get(row.anomaly_type, "low_activity")


def _test(k: int, n: int, p0: float) -> tuple[float, float]:
    return float(binom.sf(k - 1, n, p0)), (k / n) / p0 if n else 0.0


def _candidates(days: pd.DataFrame, flagged: pd.DataFrame, p0: float) -> list[dict]:
    out = []
    for d, g in days.groupby("date"):
        f = flagged[flagged["date"] == d]
        if len(f) < MIN_MERCHANTS:
            continue
        uses = {c: g[g["channels_used"].str.split(",").apply(lambda s, c=c: c in s)] for c in CHANNELS}
        for c, users in uses.items():
            user_ids = set(users["merchant_id"])
            for mode in ("declines", "volume"):
                rows = f[(f["failing_channel"] == c) & (f["failing_mode"] == mode)]
                out.append({"date": d, "kind": "channel", "key": (c, mode), "rows": set(rows.index), "n": len(users),
                            "others_n": len(g) - len(users), "others_k": int((~f["merchant_id"].isin(user_ids)).sum())})
        for (cat, fam), rows in f.groupby(["category", "family"]):
            n = int((g["category"] == cat).sum())
            out.append({"date": d, "kind": "category", "key": (cat, fam), "rows": set(rows.index), "n": n,
                        "others_n": len(g) - n, "others_k": int((f["category"] != cat).sum())})
        for fam, rows in f.groupby("family"):
            out.append({"date": d, "kind": "network", "key": (fam,), "rows": set(rows.index), "n": len(g),
                        "others_n": 0, "others_k": 0})
    kept = []
    for c in out:
        k = len(c["rows"])
        if k < MIN_MERCHANTS or not c["n"]:
            continue
        p, lift = _test(k, c["n"], p0)
        if p <= MAX_CHANCE and lift >= MIN_LIFT:
            kept.append({**c, "p": p, "lift": lift})
    rank = {"channel": 0, "category": 1, "network": 2}
    return sorted(kept, key=lambda c: (np.log10(max(c["p"], 1e-300)), rank[c["kind"]], -len(c["rows"])))


def _incident_id(kind: str, key: tuple, start: str, merchant: str = "") -> str:
    tag = merchant if kind == "isolated" else "-".join(str(x).replace(" ", "").replace("&", "and") for x in key)
    return f"INC-{start.replace('-', '')}-{kind[:3].upper()}-{tag}"


def _owner(kind: str, key: tuple, family: str) -> tuple[str, str]:
    if kind == "channel":
        c, mode = key
        if mode == "declines":
            return "Technical operations", (f"Check the {CHANNELS[c]} gateway / processor (error logs, recent changes): "
                                            "one ticket covers every affected merchant.")
        return "Technical operations", f"Check {CHANNELS[c]} availability (connectivity, gateway, terminal / app fleet)."
    if kind == "category":
        return "Merchant relations", (f"Look for a sector-wide cause in {key[0]} (supplier, calendar, promotion) "
                                      "before contacting merchants one by one.")
    if kind == "network":
        return "Technical operations", "Check network-wide systems (switch, authorisation servers) and the calendar."
    return ISOLATED_ACTION.get(family, ISOLATED_ACTION["low_activity"])


def _title(kind: str, key: tuple, n_merchants: int, merchant: str = "", type_label: str = "") -> str:
    if kind == "channel":
        c, mode = key
        what = "rejections" if mode == "declines" else "activity drop"
        return f"{CHANNELS[c]} {what} at {n_merchants} merchants"
    if kind == "category":
        return f"{FAMILY_LABEL[key[1]].capitalize()} in {key[0]} ({n_merchants} merchants)"
    if kind == "network":
        return f"Network-wide {FAMILY_LABEL[key[0]]} ({n_merchants} merchants)"
    return f"{type_label} at {merchant}"


def find_incidents(days: pd.DataFrame) -> dict:
    """Return the incidents of the period: significant shared patterns first, then isolated anomalies."""
    if days.empty:
        return {"base_rate": 0.0, "incidents": []}
    days = days.reset_index(drop=True)
    p0 = max(float(days["is_anomaly"].mean()), 1e-3)
    flagged = days[days["is_anomaly"]].copy()
    flagged["family"] = [_family(r) for r in flagged.itertuples()]

    groups, assigned = [], set()
    for c in _candidates(days, flagged, p0):
        rows = c["rows"] - assigned
        if len(rows) < MIN_MERCHANTS:
            continue
        p, lift = _test(len(rows), c["n"], p0)
        if p > MAX_CHANCE or lift < MIN_LIFT:
            continue
        assigned |= rows
        groups.append({**c, "rows": rows, "p": p, "lift": lift})

    merged: list[dict] = []
    for g in sorted(groups, key=lambda g: (g["kind"], str(g["key"]), g["date"])):
        last = merged[-1] if merged else None
        if (last and last["kind"] == g["kind"] and last["key"] == g["key"]
                and date.fromisoformat(g["date"]) == date.fromisoformat(last["dates"][-1]) + timedelta(days=1)):
            last["dates"].append(g["date"])
            last["rows"] |= g["rows"]
            last["parts"].append(g)
        else:
            merged.append({"kind": g["kind"], "key": g["key"], "dates": [g["date"]], "rows": set(g["rows"]), "parts": [g]})

    incidents = [_grouped(m, flagged, days, p0) for m in merged]
    rest = flagged.loc[sorted(set(flagged.index) - assigned)]
    rest = rest.assign(_ep=np.where(rest["episode_id"] != "", rest["episode_id"], rest["merchant_id"] + "|" + rest["date"]))
    for _, g in rest.groupby("_ep"):
        incidents.append(_isolated(g))
    incidents.sort(key=lambda i: (CRITICALITY.index(i["criticality"]) if i["criticality"] in CRITICALITY else 9,
                                  not i["grouped"], -i["payments_at_risk"], -i["unusual_value"], i["start"]))
    for rank, i in enumerate(incidents, 1):
        i["rank"] = rank
    return {"base_rate": round(p0, 4), "incidents": incidents}


def _money(g: pd.DataFrame) -> tuple[int, int]:
    """Return (payments at risk from drops / rejections, unusual value from surges / amounts)."""
    loss = g["family"].isin(LOSS_FAMILIES)
    return round(float(g.loc[loss, "impact_dzd"].sum())), round(float(g.loc[~loss, "impact_dzd"].sum()))


def _merchant_rows(g: pd.DataFrame) -> list[dict]:
    out = []
    for mid, m in g.groupby("merchant_id"):
        peak = m.loc[m["anomaly_score"].idxmax()]
        out.append({"merchant_id": mid, "category": peak["category"], "dates": sorted(m["date"]),
                    "anomaly_types": sorted({_label(r) for r in m.itertuples()}),
                    "criticality": min(m["criticality"], key=lambda c: CRITICALITY.index(c) if c in CRITICALITY else 9),
                    "payments_at_risk": _money(m)[0], "unusual_value": _money(m)[1], "explanation": peak["explanation"],
                    "type_codes": sorted({(r.anomaly_type, r.failing_channel, r.failing_mode) for r in m.itertuples()}),
                    "facts": _facts(peak)})
    return sorted(out, key=lambda r: (-r["payments_at_risk"], -r["unusual_value"]))


def _worst(levels) -> str:
    return min(levels, key=lambda c: CRITICALITY.index(c) if c in CRITICALITY else 9)


def _grouped(m: dict, flagged: pd.DataFrame, days: pd.DataFrame, p0: float) -> dict:
    g = flagged.loc[sorted(m["rows"])]
    kind, key = m["kind"], m["key"]
    best = min(m["parts"], key=lambda p: p["p"])
    family = key[1] if kind == "category" else key[0] if kind == "network" else ("declines" if key[1] == "declines" else "low_activity")
    owner, step = _owner(kind, key, family)
    k, n = len(best["rows"]), best["n"]
    evidence = {"feature": {"channel": "payment channel", "category": "merchant category", "network": "anomaly type"}[kind],
                "value": CHANNELS[key[0]] if kind == "channel" else key[0] if kind == "category" else FAMILY_LABEL[key[0]],
                "date": best["date"], "affected": k, "population": n, "affected_rate": round(k / n, 4),
                "others_affected": best["others_k"], "others": best["others_n"],
                "others_rate": round(best["others_k"] / best["others_n"], 4) if best["others_n"] else None,
                "expected_rate": round(p0, 4), "lift": round(best["lift"], 1), "chance": float(best["p"]),
                "chance_text": odds(best["p"])}
    near = []
    if kind == "channel":
        c, mode = key
        cand = days[(days["date"].isin(m["dates"])) & (~days["is_anomaly"]) & (days["failing_channel"] == c)
                    & (days["failing_mode"].isin([mode, f"{mode}_weak"]))]
        near = [{"merchant_id": r.merchant_id, "date": r.date, "category": r.category,
                 "evidence": round(float(r.channel_evidence), 2), "chance_text": odds(10 ** -float(r.channel_evidence))}
                for r in cand.itertuples()]
    merchants = _merchant_rows(g)
    return {"id": _incident_id(kind, key, m["dates"][0]), "kind": kind, "grouped": True, "key": list(key),
            "title": _title(kind, key, len(merchants)), "start": m["dates"][0], "end": m["dates"][-1],
            "dates": m["dates"], "family": family, "channel": CHANNELS.get(key[0]) if kind == "channel" else None,
            "channel_key": key[0] if kind == "channel" else None, "mode": key[1] if kind == "channel" else None,
            "n_merchants": len(merchants), "n_merchant_days": len(g), "payments_at_risk": _money(g)[0], "unusual_value": _money(g)[1],
            "criticality": _worst(g["criticality"]), "owner": owner, "first_step": step, "evidence": evidence,
            "merchants": merchants, "near_misses": near}


def _isolated(g: pd.DataFrame) -> dict:
    peak = g.loc[g["anomaly_score"].idxmax()]
    family = _family(peak)
    owner, step = _owner("isolated", (), family)
    start = g["date"].min()
    return {"id": _incident_id("isolated", (), start, peak["merchant_id"]), "kind": "isolated", "grouped": False, "key": [],
            "title": _title("isolated", (), 1, peak["merchant_id"], _label(peak)),
            "start": start, "end": g["date"].max(), "dates": sorted(g["date"]), "family": family, "channel": None,
            "channel_key": None, "mode": None, "n_merchants": 1, "n_merchant_days": len(g),
            "payments_at_risk": _money(g)[0], "unusual_value": _money(g)[1], "criticality": _worst(g["criticality"]),
            "owner": owner, "first_step": step, "evidence": None, "merchants": _merchant_rows(g), "near_misses": []}


def channel_timeline(db: Session, channel_key: str, dates: list[str]) -> dict:
    """Return the network-wide payments / rejection rate of a channel on the incident days vs its previous 28 days."""
    name = CHANNELS[channel_key]
    first = date.fromisoformat(min(dates))
    lo, hi = (first - timedelta(days=28)).isoformat(), (first - timedelta(days=1)).isoformat()
    dec = func.sum(case((Transaction.status == "Declined", 1), else_=0))
    usual = db.execute(select(func.count(Transaction.id), dec).where(
        Transaction.channel == name, Transaction.date >= lo, Transaction.date <= hi)).one()
    rows = db.execute(select(Transaction.date, func.count(Transaction.id), dec).where(
        Transaction.channel == name, Transaction.date.in_(dates)).group_by(Transaction.date)).all()
    days_usual = max((first - date.fromisoformat(lo)).days, 1)
    return {"channel": name,
            "usual": {"payments_per_day": round((usual[0] or 0) / days_usual, 1),
                      "rejection_rate": round((usual[1] or 0) / usual[0], 4) if usual[0] else None},
            "days": [{"date": d, "payments": n, "rejection_rate": round((k or 0) / n, 4) if n else None} for d, n, k in rows]}
