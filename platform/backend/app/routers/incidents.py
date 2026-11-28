"""Incident triage queue (E3): one row per shared cause, ranked; its root cause and members (E4)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import i18n
from ..db import get_db
from ..models import Episode, Incident, MerchantDay, User
from ..pipeline import TYPE_LABEL
from ..security import get_current_user
from .common import resolve_period

router = APIRouter(prefix="/api/queue", tags=["queue"])
INCIDENT_ID = r"^(INC-\d{4}-\d{2}-\d{2}-[A-Z]{2,12}|MER-\d{1,8}-E\d{1,6}|RULE-[A-Z]{3,12}-MER-\d{1,8}-\d{8})$"


def type_label(code: str, lang: str) -> str:
    t = i18n.type_name(code, lang)
    return TYPE_LABEL.get(code, code) if t == code else t


def incident_out(i: Incident, lang: str = "en") -> dict:
    return {"id": i.id, "rank": i.rank, "start_date": i.start_date, "end_date": i.end_date, "merchants": i.merchants,
            "days": i.days, "anomaly_type": i.anomaly_type, "type_label": type_label(i.anomaly_type, lang),
            "criticality": i.criticality, "severity": round(i.severity, 1), "impact_dzd": round(i.impact_dzd),
            "root_cause": i.root_cause, "first_action": i.first_action, "shared": i.id.startswith("INC-"),
            "rule": i.id.startswith("RULE-"), "catalog_id": i.catalog_id,
            "merchant_ids": [m for m in i.merchant_ids.split(",") if m]}


@router.get("")
def list_incidents(request: Request, start: date | None = None, end: date | None = None,
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=1000),
                   rule: bool | None = Query(None, description="true: rule anomalies only; false: detected anomalies only"),
                   db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Return the incidents overlapping the period, in triage order (1 = handle first). `rank` is the position in
    the whole queue, also when `rule` keeps only one part of it."""
    s, e = resolve_period(db, start, end)
    cond = [Incident.start_date <= e, Incident.end_date >= s]
    order = db.scalars(select(Incident.id).where(*cond).order_by(Incident.period.desc(), Incident.rank)).all()
    position = {iid: n for n, iid in enumerate(order, 1)}
    if rule is not None:
        cond.append(Incident.id.startswith("RULE-") if rule else ~Incident.id.startswith("RULE-"))
    total = db.scalar(select(func.count()).select_from(Incident).where(*cond)) or 0
    items = db.scalars(select(Incident).where(*cond).order_by(Incident.period.desc(), Incident.rank)
                       .offset((page - 1) * page_size).limit(page_size)).all()
    return {"period": {"start": s, "end": e}, "total": total, "page": page, "page_size": page_size,
            "items": [{**incident_out(x, i18n.get_lang(request)), "rank": position[x.id]} for x in items]}


@router.get("/{incident_id}")
def incident_detail(request: Request, incident_id: str = Path(pattern=INCIDENT_ID), db: Session = Depends(get_db),
                    _: User = Depends(get_current_user)):
    """Return an incident with every merchant-day it covers."""
    lang = i18n.get_lang(request)
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(404, "Incident not found")
    days = db.scalars(select(MerchantDay).where(MerchantDay.incident_id == incident_id)
                      .order_by(MerchantDay.severity_score.desc(), MerchantDay.merchant_id)).all()
    if not days and incident_id.startswith("MER-"):
        days = db.scalars(select(MerchantDay).where(MerchantDay.episode_id == incident_id).order_by(MerchantDay.date)).all()
    if incident_id.startswith("RULE-"):   # a rule anomaly (contactless cap, food limit): the merchant-day it fired on
        days = db.scalars(select(MerchantDay).where(MerchantDay.merchant_id == inc.merchant_ids,
                                                    MerchantDay.date == inc.start_date)).all()
        return {**incident_out(inc, lang),
                "members": [{"merchant_id": d.merchant_id, "date": d.date, "category": d.category, "episode_id": "",
                             "anomaly_subtype": inc.anomaly_type, "criticality": inc.criticality,
                             "severity": round(inc.severity, 1), "explanation": inc.root_cause} for d in days]}
    return {**incident_out(inc, lang),
            "members": [{"merchant_id": d.merchant_id, "date": d.date, "category": d.category,
                         "episode_id": d.episode_id, "anomaly_subtype": d.anomaly_subtype, "criticality": d.criticality,
                         "severity": round(d.severity_score, 1), "explanation": i18n.explanation(d.explanation, lang)} for d in days]}
