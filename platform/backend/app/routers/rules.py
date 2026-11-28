"""Business rules beside the anomaly engine (contactless cap, double records, retries, zero amounts, category limit).
They never change the submission; a rule that fires on most of the network is reported once as a finding."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import NetworkFinding, RuleAlert, User
from ..security import get_current_user
from .common import MERCHANT_ID, resolve_period

router = APIRouter(prefix="/api/rules", tags=["rules"])


@router.get("")
def list_rule_alerts(start: date | None = None, end: date | None = None,
                     rule: str | None = Query(None, pattern=r"^[A-Z_]{3,32}$"),
                     merchant_id: str | None = Query(None, pattern=MERCHANT_ID),
                     page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                     db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Return the network findings and the rule alerts of the period (filtered, paginated)."""
    s, e = resolve_period(db, start, end)
    cond = [RuleAlert.date >= s, RuleAlert.date <= e]
    if rule:
        cond.append(RuleAlert.rule == rule)
    if merchant_id:
        cond.append(RuleAlert.merchant_id == merchant_id)
    total = db.scalar(select(func.count()).select_from(RuleAlert).where(*cond)) or 0
    counts = dict(db.execute(select(RuleAlert.rule, func.count()).where(RuleAlert.date >= s, RuleAlert.date <= e)
                             .group_by(RuleAlert.rule)).all())
    items = db.scalars(select(RuleAlert).where(*cond).order_by(RuleAlert.date.desc(), RuleAlert.merchant_id)
                       .offset((page - 1) * page_size).limit(page_size)).all()
    findings = db.scalars(select(NetworkFinding)).all()
    return {"period": {"start": s, "end": e}, "total": total, "page": page, "page_size": page_size,
            "by_rule": counts,
            "findings": [{"rule": f.rule, "share": f.share, "payments": f.payments, "merchants": f.merchants,
                          "text": f.text} for f in findings],
            "items": [{"merchant_id": a.merchant_id, "date": a.date, "rule": a.rule, "n": a.n,
                       "criticality": a.criticality, "severity": round(a.severity or 0.0, 1), "catalog_id": a.catalog_id,
                       "catalog_type": a.catalog_type, "detail": a.detail} for a in items]}
