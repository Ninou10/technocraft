"""Clusters of anomalies (AI engine: ai_engine/clustering/) and their reports, built from report_templates.py.

`clusters(db, start, end, category)` runs the clustering model on the anomalies detected in the period, every time it
is called, so it always reflects the current detection (live data and new files included). Single-merchant anomalies
are not reported here: they are on the Anomalies page.
"""
from __future__ import annotations

import io
from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy.orm import Session

from . import i18n
from .incidents import channel_timeline, load_days
from .pipeline import engine_modules
from .report_templates import FAMILY, SECTIONS, TEMPLATES, WEEKDAY, WHEN

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _engine():
    engine_modules()                       # puts ai_engine/ on sys.path
    from clustering import cluster_anomalies
    return cluster_anomalies


def clusters(db: Session, start: str, end: str, category: str | None = None) -> dict:
    """Run the clustering model on the period's merchant-days. Returns {"clusters": [...], "summary": {...}}."""
    days = load_days(db, start, end, category)
    if days.empty:
        return {"clusters": [], "summary": {"anomalies": 0, "clustered": 0, "single": 0, "clusters": 0}}
    res = _engine()(days)
    summary = {k: v for k, v in res["summary"].items() if k != "params"}
    for c in res["clusters"]:
        c["period_anomalies"] = summary["anomalies"]
    return {"clusters": res["clusters"], "summary": summary}


def find(db: Session, start: str, end: str, cluster_id: str) -> dict | None:
    return next((c for c in clusters(db, start, end)["clusters"] if c["id"] == cluster_id), None)


# ---- facts and texts -------------------------------------------------------------------------------------------------

def _T(lang: str) -> dict:
    return TEMPLATES[lang if lang in TEMPLATES else "en"]


def facts(c: dict, lang: str, timeline: dict | None = None) -> dict:
    """Every placeholder a template can use, formatted in `lang`."""
    sh = {s["feature"]: s for s in c["shared"]}
    m = c["metrics"]
    fam = FAMILY[lang].get(c["family"], c["family"])
    weekday = WEEKDAYS[date.fromisoformat(c["start"]).weekday()]
    cats = c["categories"]
    category = max(cats, key=cats.get) if cats else ""
    n = c["n_merchants"]
    f = {
        "n": n, "anomalies": c["n_anomalies"], "period_anomalies": c.get("period_anomalies", c["n_anomalies"]), "merchant_days": c["n_merchant_days"], "family": fam,
        "family_cap": fam[:1].upper() + fam[1:], "family_key": c["family"], "family_code": c["family"],
        "channel": i18n.channel(c["channel"], lang) if c["channel"] else "", "mode": c["mode"],
        "category": i18n.category(sh["category"]["value"], lang) if "category" in sh else i18n.category(category, lang),
        "n_categories": len(cats), "span": i18n.span(c["start"], c["end"], lang), "when": i18n.when(c["start"], c["end"], lang),
        "day": i18n.day(c["start"], lang), "weekday": WEEKDAY[lang].get(weekday, weekday), "window": c["window_days"],
        "window_days": c["window_days"], "chance": i18n.odds(c["test"]["chance"], lang),
        "lift": i18n.number(c["test"]["lift"], lang, 1), "k": c["test"]["affected_merchants"],
        "exposed": c["test"]["exposed_merchants"], "base": i18n.pct(c["test"]["chance_per_merchant"], lang),
        "declined_rate": i18n.pct(m["declined_rate"], lang) if m["declined_rate"] is not None else None,
        "usual_declined_rate": i18n.pct(m["usual_declined_rate"], lang) if m["usual_declined_rate"] is not None else "–",
        "payments": i18n.number(m["payments"], lang, 1) if m["payments"] is not None else None,
        "usual_payments": i18n.number(m["usual_payments"], lang, 1) if m["usual_payments"] is not None else "–",
        "longest": c["longest_days"], "payments_at_risk": c["payments_at_risk"], "unusual_value": c["unusual_value"],
        "has_channel": "channel" in sh, "has_category": "category" in sh, "same_day": "day" in sh,
        "same_weekday": "weekday" in sh,
    }
    if timeline and timeline.get("days"):
        worst = max(timeline["days"], key=lambda d: d["rejection_rate"] or 0)
        f["tl"] = {"day": i18n.day(worst["date"], lang), "rate": i18n.pct(worst["rejection_rate"], lang),
                   "count": i18n.number(worst["payments"], lang), "usual": i18n.pct(timeline["usual"]["rejection_rate"], lang),
                   "per_day": i18n.number(timeline["usual"]["payments_per_day"], lang)}
    return f


def _cond_facts(c: dict, f: dict) -> dict:
    """Facts for the WHEN conditions: the family code and raw numbers (texts are language-dependent)."""
    return {**f, "family": c["family"], "declined_rate": c["metrics"]["declined_rate"], "payments": c["metrics"]["payments"]}


def title(c: dict, lang: str) -> str:
    T, f = _T(lang), facts(c, lang)
    if f["has_channel"]:
        return T["title_channel_declines" if c["family"] == "declines" else "title_channel_volume"].format(**f)
    if f["has_category"]:
        return T["title_category"].format(**f)
    return T["title_network"].format(**f)


def _shared_items(c: dict, lang: str) -> list[tuple[str, str, dict]]:
    T = _T(lang)
    out = []
    same_day = any(s["feature"] == "day" for s in c["shared"])
    for s in c["shared"]:
        if s["feature"] == "weekday" and same_day:      # implied by "same day"
            continue
        v = s["value"]
        value = (FAMILY[lang].get(v, v) if s["feature"] == "family" else i18n.type_name(v, lang) if s["feature"] == "type"
                 else i18n.channel(v, lang) if s["feature"] == "channel" else i18n.category(v, lang) if s["feature"] == "category"
                 else i18n.day(v, lang) if s["feature"] == "day" else WEEKDAY[lang].get(v, v))
        out.append((T[f"f_{s['feature']}"], value, s))
    return out


def summary_item(c: dict, lang: str) -> dict:
    """Short summary for the Reports page."""
    T, f = _T(lang), facts(c, lang)
    shared = _shared_items(c, lang)
    keep = [x for x in shared if x[2]["feature"] in ("channel", "category", "day", "weekday", "type")] or shared
    owner = T["owner_tech"] if f["has_channel"] or not f["has_category"] else T["owner_relations"]
    return {"id": c["id"], "rank": c["rank"], "title": title(c, lang), "start": c["start"], "end": c["end"],
            "criticality": c["criticality"], "n_merchants": c["n_merchants"], "n_anomalies": c["n_anomalies"],
            "payments_at_risk": c["payments_at_risk"], "unusual_value": c["unusual_value"], "owner": owner,
            "summary": T["short"].format(**{**f, "shared_short": ", ".join(f"{lab} = {val}" for lab, val, _ in keep[:3])}),
            "shared": [{"label": lab, "value": val, "share": s["share"]} for lab, val, s in shared],
            "chance_text": f["chance"]}


def report(db: Session, c: dict, start: str, end: str, dataset: str, lang: str) -> dict:
    """The detailed report of one cluster: the sections of report_templates.py whose condition holds."""
    T = _T(lang)
    tl = channel_timeline(db, c["channel"], c["dates"]) if c["channel"] else None
    f = facts(c, lang, tl)
    cond = _cond_facts(c, f)
    owner = T["owner_tech"] if f["has_channel"] or not f["has_category"] else T["owner_relations"]
    sections = []
    for key in SECTIONS:
        if not WHEN[key](cond):
            continue
        sec = {"key": key, "title": T.get(f"h_{key}", "").format(**f), "paragraphs": [], "bullets": [], "table": None}
        if key == "summary":
            sec["paragraphs"].append(T["summary"].format(**f))
        elif key == "shared":
            sec["bullets"] = [T["shared_item"].format(label=lab, value=val, count=s["count"], total=c["n_anomalies"])
                              for lab, val, s in _shared_items(c, lang)]
            sec["paragraphs"].append(T["shared_test"].format(**f))
        elif key == "channel":
            sec["paragraphs"].append(T["channel_declines" if c["family"] == "declines" else "channel_volume"].format(**f))
            if f.get("tl"):
                sec["paragraphs"].append(T["channel_line"].format(channel=f["channel"], **f["tl"]))
        elif key == "low_activity":
            sec["paragraphs"].append(T["low_activity"].format(**f))
            if c["longest_days"] >= 3:
                sec["paragraphs"].append(T["low_activity_long"].format(**f))
        elif key == "impact":
            if c["payments_at_risk"]:
                sec["paragraphs"].append(T["impact_risk"].format(payments_at_risk=i18n.dzd(c["payments_at_risk"], lang),
                                                                 per_merchant=i18n.dzd(c["payments_at_risk"] / c["n_merchants"], lang)))
            if c["unusual_value"]:
                sec["paragraphs"].append(T["impact_unusual"].format(unusual_value=i18n.dzd(c["unusual_value"], lang)))
        elif key == "action":
            scope = (("channel_declines" if c["family"] == "declines" else "channel_volume") if f["has_channel"]
                     else "category" if f["has_category"] else "network")
            sec["paragraphs"].append(T["owner"].format(owner=owner))
            sec["bullets"] = [s.format(**f) for s in T[f"steps_{scope}"]]
        elif key == "merchants":
            sec["title"] = T["h_merchants"].format(n=c["n_merchants"])
            cols = [T["c_merchant"], T["c_category"], T["c_dates"], T["c_types"], T["c_level"], T["c_risk"], T["c_unusual"]]
            rows = [[m["merchant_id"], i18n.category(m["category"], lang), ", ".join(i18n.day(d, lang) for d in m["dates"]),
                     ", ".join(i18n.type_name(x, lang) for x in m["types"]), i18n.level(m["criticality"], lang) if m["criticality"] else "–",
                     i18n.dzd(m["payments_at_risk"], lang) if m["payments_at_risk"] else "–",
                     i18n.dzd(m["unusual_value"], lang) if m["unusual_value"] else "–"] for m in c["merchants"]]
            sec["table"] = {"columns": cols, "rows": rows}
        else:
            sec["paragraphs"].append(T[key].format(**f))
        sections.append(sec)
    ttl = title(c, lang)
    return {"kind": "cluster", "lang": lang, "title": T["report_title"].format(title=ttl, span=f["span"]),
            "cluster_title": ttl, "cluster_id": c["id"], "criticality": c["criticality"],
            "criticality_label": i18n.level(c["criticality"], lang) if c["criticality"] else "",
            "period": {"start": start, "end": end}, "dataset": dataset, "generated_at": datetime.now(timezone.utc).isoformat(),
            "sections": sections,
            "key_figures": {"merchants": c["n_merchants"], "anomalies": c["n_anomalies"], "merchant_days": c["n_merchant_days"],
                            "payments_at_risk": c["payments_at_risk"], "unusual_value": c["unusual_value"]},
            "limits": i18n.LIMITS[lang]}


def excel(content: dict) -> bytes:
    """Excel version of a cluster report: one sheet with the sections, one with the merchants."""
    text = []
    for s in content["sections"]:
        if s["table"]:
            continue
        text.append({"Section": s["title"], "Text": ""})
        text += [{"Section": "", "Text": p} for p in s["paragraphs"]]
        text += [{"Section": "", "Text": "• " + b} for b in s["bullets"]]
    table = next((s["table"] for s in content["sections"] if s["table"]), None)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame(text, columns=["Section", "Text"]).to_excel(w, sheet_name="Report", index=False)
        if table:
            pd.DataFrame(table["rows"], columns=table["columns"]).to_excel(w, sheet_name="Merchants", index=False)
    return buf.getvalue()
