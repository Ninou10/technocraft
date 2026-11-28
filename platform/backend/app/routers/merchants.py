"""Merchants: list with period indicators and status, merchant detail (FR-02, FR-07)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..i18n import get_lang
from ..models import Episode, Merchant, MerchantDay, Transaction, User
from ..security import get_current_user
from .anomalies import episode_out
from .common import (CRITICALITY_ORDER, MERCHANT_ID, breakdown, data_bounds, kpi_columns, kpis, resolve_period,
                     severity_order, tx_filters)

router = APIRouter(prefix="/api/merchants", tags=["merchants"])


@router.get("")
def list_merchants(start: date | None = None, end: date | None = None, category: str | None = Query(None, max_length=64),
                   channel: str | None = Query(None, max_length=64), search: str | None = Query(None, max_length=16),
                   db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Return every merchant with its period indicators, episode count and worst criticality."""
    s, e = resolve_period(db, start, end)
    q = select(Merchant)
    if category:
        q = q.where(Merchant.category == category)
    if search:
        q = q.where(Merchant.id.contains(search.upper()))
    merchants = db.scalars(q.order_by(Merchant.id)).all()
    stats = {r.merchant_id: r for r in db.execute(
        select(Transaction.merchant_id, *kpi_columns()).where(*tx_filters(s, e, category, channel))
        .group_by(Transaction.merchant_id)).all()}
    ep_rows = db.execute(select(Episode.merchant_id, Episode.criticality, func.count(), func.max(Episode.end_date))
                         .where(Episode.start_date <= e, Episode.end_date >= s)
                         .group_by(Episode.merchant_id, Episode.criticality)).all()
    eps: dict[str, dict] = {}
    for mid, crit, n, last in ep_rows:
        x = eps.setdefault(mid, {"episodes": 0, "worst": None, "last": None})
        x["episodes"] += n
        if x["worst"] is None or CRITICALITY_ORDER.index(crit) < CRITICALITY_ORDER.index(x["worst"]):
            x["worst"] = crit
        x["last"] = max(x["last"] or "", last)
    out = []
    for m in merchants:
        st, ep = stats.get(m.id), eps.get(m.id, {})
        n = st.transactions if st else 0
        out.append({"id": m.id, "category": m.category, "first_date": m.first_date, "transactions": n,
                    "value": round(float(st.value or 0), 2) if st else 0.0,
                    "rejection_rate": round((st.declined or 0) / n, 4) if n else 0.0,
                    "episodes": ep.get("episodes", 0), "worst_criticality": ep.get("worst"),
                    "last_anomaly": ep.get("last"), "anomaly_on_last_day": ep.get("last") == e,
                    "lifecycle": m.lifecycle, "lifecycle_status": m.lifecycle_status, "lifecycle_detail": m.lifecycle_detail})
    out.sort(key=lambda r: (CRITICALITY_ORDER.index(r["worst_criticality"]) if r["worst_criticality"] else 9, r["id"]))
    return {"period": {"start": s, "end": e}, "items": out}


@router.get("/{merchant_id}")
def merchant_detail(merchant_id: str = Path(pattern=MERCHANT_ID), start: date | None = None, end: date | None = None,
                    db: Session = Depends(get_db), _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Return a merchant's KPIs, daily series vs its normal, channel breakdown and episodes."""
    m = db.get(Merchant, merchant_id)
    if m is None:
        raise HTTPException(404, "Merchant not found")
    s, e = resolve_period(db, start, end)
    cond = tx_filters(s, e, merchant_id=merchant_id)
    days = db.scalars(select(MerchantDay).where(MerchantDay.merchant_id == merchant_id, MerchantDay.date >= s,
                                                MerchantDay.date <= e).order_by(MerchantDay.date)).all()
    first = data_bounds(db)[0]
    episodes = db.scalars(select(Episode).where(Episode.merchant_id == merchant_id, Episode.end_date >= first)
                          .order_by(Episode.end_date.desc(), severity_order(Episode.criticality))).all()
    seen = db.execute(select(func.min(MerchantDay.date), func.max(MerchantDay.date)).where(
        MerchantDay.merchant_id == merchant_id, MerchantDay.date >= first, MerchantDay.tx_count > 0)).one()
    return {"merchant": {"id": m.id, "category": m.category, "first_date": seen[0], "last_date": seen[1],
                         "lifecycle": m.lifecycle, "lifecycle_status": m.lifecycle_status,
                         "lifecycle_detail": m.lifecycle_detail},
            "period": {"start": s, "end": e}, "kpis": kpis(db, cond),
            "daily": [{"date": d.date, "transactions": d.tx_count,
                       "expected": round(d.expected_count, 1) if d.expected_count is not None else None,
                       "value": round(d.value_accepted, 2), "rejection_rate": d.declined_rate,
                       "reference_rejection_rate": d.ref_declined_rate, "is_anomaly": d.is_anomaly,
                       "anomaly_type": d.anomaly_type, "criticality": d.criticality, "episode_id": d.episode_id,
                       "score": round(d.anomaly_score, 4)} for d in days],
            "by_channel": breakdown(db, Transaction.channel, cond),
            "episodes": [episode_out(x, lang) for x in episodes]}
