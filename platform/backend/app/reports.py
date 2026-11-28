"""Report generation: a fixed template (English or French) filled with computed numbers, saved as immutable snapshots."""
import copy
import io
import json
import re
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy.orm import Session

from . import i18n
from .i18n import t
from .incidents import channel_timeline, find_incidents, load_days
from .routers.common import kpis, tx_filters, visible_previous_period

FORBIDDEN = ["fraud", "fraude", "frauduleu", "suspicious", "suspect", "suspicion", "criminal", "criminel", "launder",
             "blanchiment", "poisson", "z-score", "p-value"]


def localize(inc: dict, timeline: dict | None, base_rate: float, lang: str) -> dict:
    """Return a copy of the incident with every label and sentence in `lang`."""
    i = copy.deepcopy(inc)
    i["title"] = i18n.title(inc, lang)
    i["owner"], i["first_step"] = i18n.owner_and_step(inc["kind"], inc["key"], inc["family"], lang)
    i["channel"] = i18n.channel(inc["channel_key"], lang) if inc["channel_key"] else None
    i["criticality_label"] = i18n.level(inc["criticality"], lang)
    for m in i["merchants"]:
        m["category"] = i18n.category(m["category"], lang)
        m["anomaly_types"] = sorted({i18n.type_label(c, ch, mode, lang) for c, ch, mode in m["type_codes"]})
        m["explanation"] = i18n.explanation(m["explanation"], lang)
        m["criticality_label"] = i18n.level(m["criticality"], lang)
    for n in i["near_misses"]:
        n["category"] = i18n.category(n["category"], lang)
        n["chance_text"] = i18n.odds(10 ** -n["evidence"], lang)
    e = i["evidence"]
    if e:
        e["feature"] = t(lang, f"feature_{inc['kind']}")
        e["value"] = (i18n.channel(inc["key"][0], lang) if inc["kind"] == "channel" else
                      i18n.category(inc["key"][0], lang) if inc["kind"] == "category" else i18n.family(inc["key"][0], lang))
        e["chance_text"] = i18n.odds(e["chance"], lang)
    if timeline:
        timeline = {**timeline, "channel": i18n.channel(inc["channel_key"], lang)}
    i["timeline"] = timeline
    i["text"] = _sentences(i, timeline, lang)
    return i


def _sentences(i: dict, timeline: dict | None, lang: str) -> dict:
    when = i18n.when(i["start"], i["end"], lang)
    if i["grouped"]:
        e = i["evidence"]
        if i["kind"] == "channel":
            what = t(lang, f"what_channel_{'declines' if i['mode'] == 'declines' else 'volume'}", when=when,
                     n=i["n_merchants"], ch=i["channel"])
        else:
            what = t(lang, "what_group", when=when, n=i["n_merchants"], family=i18n.family(i["family"], lang))
        others = t(lang, "others", k=e["others_affected"], n=e["others"]) if e["others"] else ""
        pattern = t(lang, "pattern", feature=e["feature"], value=e["value"], k=e["affected"], n=e["population"],
                    rate=i18n.pct(e["affected_rate"], lang), others=others, base=i18n.pct(e["expected_rate"], lang),
                    chance=e["chance_text"])
    else:
        what = i["merchants"][0]["explanation"]
        pattern = t(lang, "pattern_isolated")
    channel = ""
    if timeline and timeline["days"]:
        worst = max(timeline["days"], key=lambda d: d["rejection_rate"] or 0)
        channel = t(lang, "channel_line", ch=timeline["channel"], rate=i18n.pct(worst["rejection_rate"], lang),
                    n=i18n.number(worst["payments"], lang), day=i18n.day(worst["date"], lang),
                    usual=i18n.pct(timeline["usual"]["rejection_rate"], lang),
                    per_day=i18n.number(timeline["usual"]["payments_per_day"], lang))
    parts = []
    if i["payments_at_risk"]:
        parts.append(t(lang, "at_risk", v=i18n.dzd(i["payments_at_risk"], lang)))
    if i["unusual_value"]:
        parts.append(t(lang, "unusual", v=i18n.dzd(i["unusual_value"], lang)))
    impact = t(lang, "impact", n=i["n_merchant_days"], parts=" ; ".join(parts) if lang == "fr" else "; ".join(parts)) if parts else ""
    near = ""
    if i["near_misses"]:
        near = t(lang, "near", n=len(i["near_misses"]), ids=", ".join(sorted({n["merchant_id"] for n in i["near_misses"]})))
    return {"what": what, "pattern": pattern, "channel": channel, "impact": impact, "near_misses": near,
            "action": t(lang, "action", owner=i["owner"], step=i["first_step"])}


def _check_wording(content: dict) -> None:
    text = json.dumps(content, ensure_ascii=False).lower()
    bad = [w for w in FORBIDDEN if re.search(rf"\b{re.escape(w)}", text)]
    if bad:
        raise ValueError(f"forbidden wording in report: {bad}")


def _timeline(db: Session, inc: dict) -> dict | None:
    return channel_timeline(db, inc["channel_key"], inc["dates"]) if inc["kind"] == "channel" else None


def period_report(db: Session, start: str, end: str, dataset: str, category: str | None = None, lang: str = "en") -> dict:
    """Return the content of a period report: summary, key figures, incidents (grouped then isolated), method, limits."""
    days = load_days(db, start, end, category)
    res = find_incidents(days)
    incs = [localize(i, _timeline(db, i), res["base_rate"], lang) for i in res["incidents"]]
    cur = kpis(db, tx_filters(start, end, category))
    before = visible_previous_period(db, start, end)
    prev = kpis(db, tx_filters(*before, category)) if before else None
    grouped = [i for i in incs if i["grouped"]]
    isolated = [i for i in incs if not i["grouped"]]
    risk = sum(i["payments_at_risk"] for i in incs)
    figures = {"transactions": cur["transactions"], "accepted_value": cur["value"], "rejection_rate": cur["rejection_rate"],
               "previous_rejection_rate": prev["rejection_rate"] if prev else None, "active_merchants": cur["active_merchants"],
               "merchant_days": len(days), "anomalous_merchant_days": int(days["is_anomaly"].sum()) if len(days) else 0,
               "incidents": len(incs), "multi_merchant_incidents": len(grouped), "isolated_incidents": len(isolated),
               "payments_at_risk": risk}
    period = i18n.span(start, end, lang)
    summary = [t(lang, "sum_1", n=len(incs), span=i18n.between(start, end, lang), g=len(grouped), i=len(isolated),
                 a=figures["anomalous_merchant_days"], d=figures["merchant_days"])]
    if incs:
        top = incs[0]
        summary.append(t(lang, "sum_2", title=top["title"], span=i18n.span(top["start"], top["end"], lang), owner=top["owner"]))
    if prev:
        delta = (cur["rejection_rate"] - prev["rejection_rate"]) * 100
        summary.append(t(lang, "sum_3", risk=i18n.dzd(risk, lang), rate=i18n.pct(cur["rejection_rate"], lang, 2),
                         delta=("+" if delta >= 0 else "") + i18n.number(delta, lang, 2)))
    else:
        summary.append(t(lang, "sum_3_alone", risk=i18n.dzd(risk, lang), rate=i18n.pct(cur["rejection_rate"], lang, 2)))
    content = {"kind": "period", "lang": lang, "title": t(lang, "report_period", span=period),
               "period": {"start": start, "end": end}, "category": i18n.category(category, lang) if category else None,
               "dataset": dataset, "generated_at": datetime.now(timezone.utc).isoformat(), "summary": summary,
               "key_figures": figures, "base_rate": res["base_rate"], "incidents": grouped, "isolated": isolated,
               "method": i18n.METHOD[lang], "limits": i18n.LIMITS[lang]}
    _check_wording(content)
    return content


def incident_report(db: Session, start: str, end: str, incident_id: str, dataset: str, lang: str = "en") -> dict:
    """Return the content of a single-incident report."""
    res = find_incidents(load_days(db, start, end))
    raw = next((i for i in res["incidents"] if i["id"] == incident_id), None)
    if raw is None:
        raise KeyError(incident_id)
    inc = localize(raw, _timeline(db, raw), res["base_rate"], lang)
    content = {"kind": "incident", "lang": lang,
               "title": t(lang, "report_incident", title=inc["title"], span=i18n.span(inc["start"], inc["end"], lang)),
               "period": {"start": start, "end": end}, "dataset": dataset,
               "generated_at": datetime.now(timezone.utc).isoformat(), "incident": inc, "base_rate": res["base_rate"],
               "method": i18n.METHOD[lang], "limits": i18n.LIMITS[lang]}
    _check_wording(content)
    return content


def excel(content: dict) -> bytes:
    """Return the report tables as an Excel workbook, in the report's language."""
    if content.get("kind") == "cluster":
        from .cluster_report import excel as cluster_excel
        return cluster_excel(content)
    lang = content.get("lang", "en")
    x = i18n.EXCEL[lang]
    incs = [content["incident"]] if content["kind"] == "incident" else content.get("incidents", []) + content.get("isolated", [])
    rows = [dict(zip(x["cols"], [i.get("rank"), i["title"], x["multi"] if i["grouped"] else x["isolated"], i["start"], i["end"],
                                 i["n_merchants"], i["n_merchant_days"], i.get("criticality_label", i["criticality"]),
                                 i["payments_at_risk"], i["unusual_value"], i["owner"], i["first_step"]])) for i in incs]
    merchants = [dict(zip(x["mcols"], [i["title"], m["merchant_id"], m["category"], ", ".join(m["dates"]),
                                       ", ".join(m["anomaly_types"]), m.get("criticality_label", m["criticality"]),
                                       m["payments_at_risk"], m["unusual_value"], m["explanation"]]))
                 for i in incs for m in i["merchants"]]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        if content["kind"] == "period":
            pd.DataFrame([{x["item"]: x["figures"].get(k, k), x["value"]: v} for k, v in content["key_figures"].items()]
                         ).to_excel(w, sheet_name=x["sheets"][0], index=False)
        pd.DataFrame(rows, columns=x["cols"]).to_excel(w, sheet_name=x["sheets"][1], index=False)
        pd.DataFrame(merchants, columns=x["mcols"]).to_excel(w, sheet_name=x["sheets"][2], index=False)
    return buf.getvalue()
