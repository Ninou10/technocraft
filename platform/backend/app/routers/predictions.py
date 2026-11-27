"""Model output per merchant-day (one row per merchant per day = the rows of y_pred_anomalies.csv)."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import MerchantDay, User
from .. import i18n
from ..i18n import get_lang
from ..security import get_current_user
from .common import MERCHANT_ID, resolve_period

router = APIRouter(prefix="/api/predictions", tags=["predictions"])


@router.get("")
def list_predictions(start: date | None = None, end: date | None = None,
                     merchant_id: str | None = Query(None, pattern=MERCHANT_ID),
                     category: str | None = Query(None, max_length=64), only_anomalies: bool = False,
                     page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                     db: Session = Depends(get_db), _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Return the model's answer for every merchant-day of the period (paginated) with totals."""
    s, e = resolve_period(db, start, end)
    cond = [MerchantDay.date >= s, MerchantDay.date <= e]
    if merchant_id:
        cond.append(MerchantDay.merchant_id == merchant_id)
    if category:
        cond.append(MerchantDay.category == category)
    total_days = db.scalar(select(func.count()).select_from(MerchantDay).where(*cond)) or 0
    anomalous = db.scalar(select(func.count()).select_from(MerchantDay).where(*cond, MerchantDay.is_anomaly.is_(True))) or 0
    tx = db.scalar(select(func.coalesce(func.sum(MerchantDay.tx_count), 0)).where(*cond)) or 0
    if only_anomalies:
        cond.append(MerchantDay.is_anomaly.is_(True))
    total = db.scalar(select(func.count()).select_from(MerchantDay).where(*cond)) or 0
    rows = db.scalars(select(MerchantDay).where(*cond).order_by(MerchantDay.date, MerchantDay.merchant_id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return {"period": {"start": s, "end": e}, "merchant_days": total_days, "anomalous_days": anomalous,
            "transactions": int(tx), "total": total, "page": page, "page_size": page_size,
            "items": [{"merchant_id": d.merchant_id, "date": d.date, "category": d.category, "transactions": d.tx_count,
                       "expected": round(d.expected_count, 1) if d.expected_count is not None else None,
                       "rejection_rate": d.declined_rate, "usual_rejection_rate": d.ref_declined_rate,
                       "median_amount": d.amount_median, "usual_median_amount": d.ref_amount_median,
                       "reference": d.reference_source,
                       "is_anomaly": d.is_anomaly, "anomaly_score": round(d.anomaly_score, 4),
                       "anomaly_type": d.anomaly_type, "type_label": i18n.type_name(d.anomaly_type, lang) if d.is_anomaly else "",
                       "criticality": d.criticality, "episode_id": d.episode_id} for d in rows]}
