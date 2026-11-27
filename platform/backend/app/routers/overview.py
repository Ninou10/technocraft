"""Network overview: KPIs with change vs the previous period, trends, breakdowns, priority anomalies (FR-03)."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..i18n import get_lang
from ..models import Episode, MerchantDay, Transaction, User
from ..security import get_current_user
from .common import breakdown, kpis, resolve_period, severity_order, tx_filters, visible_previous_period
from .anomalies import episode_out

router = APIRouter(prefix="/api/overview", tags=["overview"])


@router.get("")
def overview(start: date | None = None, end: date | None = None, category: str | None = Query(None, max_length=64),
             channel: str | None = Query(None, max_length=64), db: Session = Depends(get_db),
             _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Return KPIs (+ previous period), daily trend, channel / category / merchant breakdowns and priority anomalies."""
    s, e = resolve_period(db, start, end)
    prev = visible_previous_period(db, s, e)
    cond = tx_filters(s, e, category, channel)
    current = kpis(db, cond)
    previous = kpis(db, tx_filters(*prev, category, channel)) if prev else None

    daily = db.execute(select(Transaction.date, func.count(Transaction.id),
                              func.sum(case((Transaction.status == "Declined", 1), else_=0)))
                       .where(*cond).group_by(Transaction.date).order_by(Transaction.date)).all()
    md_cond = [MerchantDay.date >= s, MerchantDay.date <= e, MerchantDay.is_anomaly.is_(True)]
    if category:
        md_cond.append(MerchantDay.category == category)
    md_all = [MerchantDay.date >= s, MerchantDay.date <= e] + ([MerchantDay.category == category] if category else [])
    merchant_days = db.scalar(select(func.count()).select_from(MerchantDay).where(*md_all)) or 0
    anomalies_per_day = dict(db.execute(select(MerchantDay.date, func.count()).where(*md_cond)
                                        .group_by(MerchantDay.date)).all())
    trend = [{"date": d, "transactions": n, "rejection_rate": round((dec or 0) / n, 4) if n else 0.0,
              "anomalies": anomalies_per_day.get(d, 0)} for d, n, dec in daily]

    ep_cond = [Episode.start_date <= e, Episode.end_date >= s]
    if category:
        ep_cond.append(Episode.category == category)
    by_crit = dict(db.execute(select(Episode.criticality, func.count()).where(*ep_cond)
                              .group_by(Episode.criticality)).all())
    priority = db.scalars(select(Episode).where(*ep_cond).order_by(
        severity_order(Episode.criticality), Episode.peak_score.desc(), Episode.end_date.desc()).limit(8)).all()

    return {"period": {"start": s, "end": e},
            "previous_period": {"start": prev[0], "end": prev[1]} if prev else None,
            "kpis": current, "previous_kpis": previous,
            "anomalies": {"episodes": sum(by_crit.values()), "by_criticality": by_crit,
                          "merchant_days": merchant_days, "anomalous_days": sum(anomalies_per_day.values()),
                          "merchants_affected": db.scalar(select(func.count(func.distinct(Episode.merchant_id)))
                                                          .where(*ep_cond)) or 0},
            "trend": trend,
            "by_channel": breakdown(db, Transaction.channel, cond),
            "by_category": breakdown(db, Transaction.category, cond),
            "priority": [episode_out(x, lang) for x in priority]}
