"""Payment channels radar: GET /api/channels/radar?days=14&category=... (logic: app/channels.py)."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from .. import channels, i18n
from ..db import get_db
from ..models import User
from ..security import get_current_user

router = APIRouter(prefix="/api/channels", tags=["channels"])


@router.get("/radar")
def channel_radar(request: Request, days: int = Query(14, ge=7, le=60),
                  category: str | None = Query(None, max_length=64), db: Session = Depends(get_db),
                  _: User = Depends(get_current_user)):
    """Last `days` days, one radar per scope (network or one merchant category): payments, value, acceptance and how
    unusual each channel-day is (radius 0.9 = alert level, never 1), with what to focus on in plain words."""
    try:
        return channels.radar(db, days=days, category=category, lang=i18n.get_lang(request))
    except KeyError:
        raise HTTPException(404, "Not found")
