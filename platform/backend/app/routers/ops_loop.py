"""Operator loop (E3): POST /api/recommendations/{item_id}/state -> the updated recommendation.

Writes only recommendation_actions (append-only) and the audit log; merchant-days, scores and episodes never change.
Logic: app/ops_loop.py.
"""
from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import ops_loop
from ..db import get_db
from ..models import RecommendationAction, User
from ..security import audit, client_ip, get_current_user
from .recommendations import ITEM_ID, recommendation_detail

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])


class StateIn(BaseModel):
    state: str = Field(pattern=r"^(ack|done|not_useful|reopen)$")
    note: str = Field("", max_length=500)


@router.post("/{item_id}/state")
def set_state(body: StateIn, request: Request, item_id: str = Path(pattern=ITEM_ID), db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    """Record what the operator did (acknowledged, done, not useful, reopened) and return the updated card."""
    card = recommendation_detail(request, item_id, db, user)      # same card the UI reads; 404 before any write
    diag = card.get("diagnosis") or {}
    key = ops_loop.canonical(item_id)
    db.add(RecommendationAction(item_id=key, state=ops_loop.ACTIONS[body.state], user_id=user.id,
                                username=user.username, note=body.note.strip(), cause=diag.get("cause", ""),
                                action_id=diag.get("suggested_action_id", "")))
    audit(db, "recommendation_" + body.state, user.id, detail=f"{key}: {body.note.strip()}"[:500], ip=client_ip(request))
    db.commit()
    return recommendation_detail(request, item_id, db, user)
