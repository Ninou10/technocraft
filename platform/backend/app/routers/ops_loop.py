"""Operator loop (E3): POST /api/recommendations/{item_id}/state -> the updated recommendation.

Writes only recommendation_actions (append-only) and the audit log; merchant-days, scores and episodes never change.
Logic: app/ops_loop.py.
"""
from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import ops_loop
from ..db import get_db
from ..models import Incident, RecommendationAction, User
from ..security import audit, client_ip, get_current_user
from .recommendations import ITEM_ID, Context, build, build_life, request_lang

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])


class StateIn(BaseModel):
    state: str = Field(pattern=r"^(ack|done|not_useful|reopen)$")
    note: str = Field("", max_length=500)


def current(db: Session, item_id: str, lang: str) -> dict:
    """The recommendation of one item with its operator fields, or 404."""
    ctx = Context(db)
    if item_id.startswith("LIFE-"):
        m = ctx.merchants.get(item_id[len("LIFE-"):])
        if m is None or not getattr(m, "lifecycle", ""):
            raise HTTPException(404, "Not found")
        rec = build_life(m, ctx, lang)
    else:
        inc = db.get(Incident, item_id)
        if inc is None:
            raise HTTPException(404, "Not found")
        rec = build(inc, ctx, lang, inc.rank)
    return ops_loop.attach(db, [rec], lang, ctx.data_end)[0]


@router.post("/{item_id}/state")
def set_state(body: StateIn, request: Request, item_id: str = Path(pattern=ITEM_ID), db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    """Record what the operator did (acknowledged, done, not useful, reopened) and return the updated card."""
    lang = request_lang(request)
    current(db, item_id, lang)                                   # 404 before writing anything
    key = ops_loop.canonical(item_id)
    db.add(RecommendationAction(item_id=key, state=ops_loop.ACTIONS[body.state], user_id=user.id,
                                username=user.username, note=body.note.strip()))
    audit(db, "recommendation_" + body.state, user.id, detail=f"{key}: {body.note.strip()}"[:500], ip=client_ip(request))
    db.commit()
    return current(db, item_id, lang)
