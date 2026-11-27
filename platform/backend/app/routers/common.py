"""Shared query helpers: period resolution, transaction filters, KPI aggregation, severity ordering."""
from datetime import date, timedelta

from fastapi import HTTPException, status
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..models import MerchantDay, PipelineRun, Transaction

CRITICALITY_ORDER = ["CRITICAL", "HIGH", "MEDIUM", "LOW"]
MERCHANT_ID = r"^MER-\d{1,8}$"
EPISODE_ID = r"^MER-\d{1,8}-E\d{1,6}$"


def data_bounds(db: Session) -> tuple[str | None, str | None, str | None]:
    """Return (first date, last date, monitoring start) of the data the platform shows.

    The platform shows only the loaded (monitored) data: the historical period is used by the AI engine as the
    reference of each merchant but is never displayed, so the first visible date is the monitoring start.
    """
    lo, hi = db.execute(select(func.min(MerchantDay.date), func.max(MerchantDay.date))).one()
    last_tx = db.scalar(select(func.max(Transaction.date)))  # a live day in progress has transactions, no score yet
    if last_tx and (hi is None or last_tx > hi):
        hi = last_tx
    mon =db.scalar(select(PipelineRun.monitoring_start).where(PipelineRun.status == "success")
                    .order_by(PipelineRun.id.desc()).limit(1))
    return (mon or lo), hi, mon


def resolve_period(db: Session, start: date | None, end: date | None) -> tuple[str, str]:
    """Return the requested period as ISO strings, kept inside the loaded data (default = the whole loaded period)."""
    lo, hi, mon = data_bounds(db)
    if hi is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Data not loaded yet: the pipeline is preparing it")
    first = lo
    e = end.isoformat() if end else hi
    s = start.isoformat() if start else first
    if start and end and s > e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "start must be on or before end")
    s, e = min(max(s, first), hi), min(max(e, first), hi)
    return s, e


def visible_previous_period(db: Session, start: str, end: str) -> tuple[str, str] | None:
    """Return the comparison period before [start, end], or None when it would fall in the hidden history."""
    ps, pe = previous_period(start, end)
    first = data_bounds(db)[0]
    return (ps, pe) if first and ps >= first else None


def previous_period(start: str, end: str) -> tuple[str, str]:
    """Return the period of the same length just before [start, end]."""
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    n = (e - s).days + 1
    pe = s - timedelta(days=1)
    return (pe - timedelta(days=n - 1)).isoformat(), pe.isoformat()


def tx_filters(start: str, end: str, category: str | None = None, channel: str | None = None,
               merchant_id: str | None = None, status_: str | None = None) -> list:
    """Return SQL conditions on transactions."""
    c = [Transaction.date >= start, Transaction.date <= end]
    if category:
        c.append(Transaction.category == category)
    if channel:
        c.append(Transaction.channel == channel)
    if merchant_id:
        c.append(Transaction.merchant_id == merchant_id)
    if status_:
        c.append(Transaction.status == status_)
    return c


def kpi_columns():
    """Return the aggregate columns used for every activity indicator."""
    accepted_value = case(((Transaction.status == "Accepted") & Transaction.amount_valid, Transaction.amount), else_=0.0)
    return (func.count(Transaction.id).label("transactions"),
            func.sum(case((Transaction.status == "Declined", 1), else_=0)).label("declined"),
            func.sum(case((Transaction.status == "Cancelled", 1), else_=0)).label("cancelled"),
            func.coalesce(func.sum(accepted_value), 0.0).label("value"),
            func.count(func.distinct(Transaction.merchant_id)).label("merchants"))


def kpis(db: Session, conditions: list) -> dict:
    """Return transactions, value, rejection rate, cancellation rate and active merchants."""
    r = db.execute(select(*kpi_columns()).where(*conditions)).one()
    n = r.transactions or 0
    return {"transactions": n, "value": round(float(r.value or 0), 2), "declined": int(r.declined or 0),
            "rejection_rate": round((r.declined or 0) / n, 4) if n else 0.0,
            "cancellation_rate": round((r.cancelled or 0) / n, 4) if n else 0.0,
            "active_merchants": r.merchants or 0}


def breakdown(db: Session, column, conditions: list) -> list[dict]:
    """Return KPI rows grouped by a transaction column."""
    rows = db.execute(select(column.label("key"), *kpi_columns()).where(*conditions).group_by(column)
                      .order_by(func.count(Transaction.id).desc())).all()
    return [{"key": r.key, "transactions": r.transactions, "value": round(float(r.value or 0), 2),
             "rejection_rate": round((r.declined or 0) / r.transactions, 4) if r.transactions else 0.0}
            for r in rows]


def severity_order(column):
    """Return an ORDER BY expression ranking CRITICAL first."""
    return case({c: i for i, c in enumerate(CRITICALITY_ORDER)}, value=column, else_=len(CRITICALITY_ORDER))
