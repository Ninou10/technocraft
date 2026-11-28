"""Payment channels: GET /api/channels/radar?days=14&category=... and GET /api/channels/categories?days=14
(logic: app/channels.py). days = 14, 21, 28 ... loaded days, or 0 = the whole loaded period."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from .. import channels, i18n
from ..db import get_db
from ..models import User
from ..security import get_current_user

router = APIRouter(prefix="/api/channels", tags=["channels"])


@router.get("/radar")
def channel_radar(request: Request, days: int = Query(14, ge=0, le=366),
                  category: str | None = Query(None, max_length=64), db: Session = Depends(get_db),
                  _: User = Depends(get_current_user)):
    """Last `days` days, one radar per scope (network or one merchant category): payments, value, acceptance and how
    unusual each channel-day is (radius 0.9 = alert level, never 1), with what to focus on in plain words."""
    if 0 < days < 7:
        raise HTTPException(422, "days must be 0 (whole period) or at least 7")
    try:
        return channels.radar(db, days=days, category=category, lang=i18n.get_lang(request))
    except KeyError:
        raise HTTPException(404, "Not found")


@router.get("/categories")
def channel_categories(request: Request, days: int = Query(14, ge=0, le=366), db: Session = Depends(get_db),
                       _: User = Depends(get_current_user)):
    """Merchant categories x payment channels: each channel's share of each category's accepted payments over the
    shown days, compared with the category's usual share before them, with what stands out in plain words."""
    if 0 < days < 7:
        raise HTTPException(422, "days must be 0 (whole period) or at least 7")
    return channels.category_mix(db, days=days, lang=i18n.get_lang(request))
