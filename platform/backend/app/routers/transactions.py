"""Transaction records filtered by merchant, period, category, channel and status (FR-02). No card data (NFR-02)."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Transaction, User
from ..security import get_current_user
from .common import MERCHANT_ID, resolve_period, tx_filters

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


@router.get("")
def list_transactions(start: date | None = None, end: date | None = None,
                      merchant_id: str | None = Query(None, pattern=MERCHANT_ID),
                      category: str | None = Query(None, max_length=64), channel: str | None = Query(None, max_length=64),
                      status: str | None = Query(None, pattern=r"^(Accepted|Declined|Cancelled|Refunded)$"),
                      page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                      db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Return a page of transactions (newest first) and the total count."""
    s, e = resolve_period(db, start, end)
    cond = tx_filters(s, e, category, channel, merchant_id, status)
    total = db.scalar(select(func.count(Transaction.id)).where(*cond)) or 0
    rows = db.scalars(select(Transaction).where(*cond).order_by(Transaction.ts.desc(), Transaction.id.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return {"period": {"start": s, "end": e}, "total": total, "page": page, "page_size": page_size,
            "items": [{"id": t.id, "ts": t.ts, "merchant_id": t.merchant_id, "category": t.category,
                       "channel": t.channel, "status": t.status, "amount": t.amount, "source": t.source} for t in rows]}
