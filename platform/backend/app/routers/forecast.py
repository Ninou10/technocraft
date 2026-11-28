"""Look ahead (spec E1): GET /api/forecast. Read-only; logic in app/forecast.py."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import forecast as fc
from ..db import get_db
from ..models import MerchantDay, User
from ..security import get_current_user
from .common import data_bounds

router = APIRouter(prefix="/api/forecast", tags=["forecast"])
_cache: dict = {}


def holiday_calendar(start: str, days: int) -> set[str]:
    """Algerian public holidays (the engine's calendar, cited in the decision log) from `start` for `days` days."""
    try:
        from ..pipeline import engine_modules
        engine_modules()
        from data.daily_features import DZ_FIXED_HOLIDAYS, DZ_HOLIDAYS_2026
    except Exception:                                            # engine not importable: no holiday adjustment
        return set()
    d0 = date.fromisoformat(start)
    out = set()
    for k in range(days):
        d = (d0 + timedelta(days=k)).isoformat()
        if d in DZ_HOLIDAYS_2026 or d[5:] in DZ_FIXED_HOLIDAYS:
            out.add(d)
    return out


@router.get("")
def look_ahead(target: str = Query("tx_count", pattern=r"^(tx_count|value_accepted)$"),
               merchant_id: str | None = Query(None, pattern=r"^MER-\d{1,8}$"),
               db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """7-day forecast (network, categories, merchants) with 80% ranges, notable days and the backtest."""
    sig = db.execute(select(func.count(MerchantDay.id), func.min(MerchantDay.date), func.max(MerchantDay.date),
                            func.sum(MerchantDay.tx_count))).one()
    if not sig[0]:
        raise HTTPException(503, "Data not loaded yet: the pipeline is preparing it")
    key = (tuple(sig), target, merchant_id)
    if key not in _cache:
        rows = db.execute(select(MerchantDay.merchant_id, MerchantDay.date, MerchantDay.category, MerchantDay.tx_count,
                                 MerchantDay.value_accepted, MerchantDay.is_anomaly, MerchantDay.is_holiday)).all()
        import pandas as pd
        df = pd.DataFrame(rows, columns=fc.COLUMNS)
        span = (date.fromisoformat(sig[2]) - date.fromisoformat(sig[1])).days + fc.HORIZON + 1
        show_from = data_bounds(db)[2] or data_bounds(db)[0]   # history is the reference, never displayed
        _cache.clear()
        _cache[key] = fc.look_ahead(df, target, holiday_calendar(sig[1], span), merchant_id, show_from)
    return _cache[key]
