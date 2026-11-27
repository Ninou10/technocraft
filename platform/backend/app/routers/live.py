"""Real-time analysis (FR-16): bank database connection, auto-refresh period, live status and refresh history."""
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .. import live, pipeline
from ..db import get_db
from ..i18n import error as translate, get_lang
from ..models import LiveFetch, LiveSource, User
from ..security import audit, client_ip, get_current_user, require_admin

router = APIRouter(prefix="/api/live", tags=["live"])
BUSY = "The platform is busy; try again in a few seconds"


class SourceIn(BaseModel):
    driver: Literal["sqlite", "postgresql", "mysql"] = "sqlite"
    sqlite_path: str = Field("", max_length=500)
    host: str = Field("", max_length=255, pattern=r"^[A-Za-z0-9._\-:\[\]]*$")
    port: int | None = Field(None, ge=1, le=65535)
    database: str = Field("", max_length=128)
    username: str = Field("", max_length=128)
    password: str | None = Field(None, max_length=256, description="None keeps the saved password")
    table_name: str = Field("transactions", pattern=live.TABLE_RE.pattern)
    cursor_column: str = Field("id", pattern=rf"^{live.IDENT}$")
    interval_seconds: int = Field(30, ge=live.MIN_INTERVAL, le=live.MAX_INTERVAL)
    enabled: bool = False
    read_existing: bool = Field(True, description="New source: also read the rows already in the table")


FIELDS = ("driver", "sqlite_path", "host", "port", "database", "username", "table_name", "cursor_column",
          "interval_seconds", "enabled")


def config_out(cfg: LiveSource | None) -> dict:
    if cfg is None:
        return {**{k: v.default for k, v in SourceIn.model_fields.items() if k in FIELDS}, "has_password": False,
                "saved": False, "updated_by": None, "updated_at": None}
    return {**{k: getattr(cfg, k) for k in FIELDS}, "has_password": bool(cfg.password_enc), "saved": True,
            "updated_by": cfg.updated_by, "updated_at": cfg.updated_at}


def _with_password(body: SourceIn, cfg: LiveSource | None) -> tuple[SimpleNamespace, str]:
    """The submitted settings as a source object, and the password to use (typed now, else the saved one)."""
    src = SimpleNamespace(**body.model_dump(include=set(FIELDS)), password_enc=cfg.password_enc if cfg else "")
    if body.driver == "sqlite":
        return src, ""
    return src, body.password if body.password is not None else live.decrypt(src.password_enc)


def _lock_or_409():
    if pipeline.is_running() or not pipeline._lock.acquire(timeout=30):
        raise HTTPException(status.HTTP_409_CONFLICT, BUSY)


@router.get("/status")
def live_status(db: Session = Depends(get_db), _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Live feed status and the data-change log (any signed-in user: the browser uses it to re-fetch what changed)."""
    out = live.status(db)
    out["last_error"] = translate(out["last_error"], lang)
    return out


@router.get("/config")
def get_config(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Saved connection settings (the password is never returned)."""
    return config_out(live.get_source(db))


@router.post("/test")
def test_connection(body: SourceIn, db: Session = Depends(get_db), _: User = Depends(require_admin),
                    lang: str = Depends(get_lang)):
    """Connect with the submitted settings (not saved) and describe the table."""
    password = ""
    try:
        src, password = _with_password(body, live.get_source(db))
        return {"ok": True, **live.source_summary(src, password)}
    except (live.LiveError, SQLAlchemyError, OSError) as e:
        return {"ok": False, "message": translate(live.describe(e, password), lang)}


@router.post("/config")
def save_config(body: SourceIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Save the connection and the refresh period. A new source (database / table / cursor) starts from zero."""
    cfg = live.get_source(db) or LiveSource(id=1)
    was_on = bool(cfg.enabled)
    for k in FIELDS:
        setattr(cfg, k, getattr(body, k))
    if body.driver == "sqlite":
        cfg.password_enc = ""
    elif body.password is not None:
        cfg.password_enc = live.encrypt(body.password)
    cfg.updated_by = user.username
    db.add(cfg)
    st = live.get_state(db)
    new_key = live.source_key(cfg)
    removed = 0
    if st.source_key != new_key:
        _lock_or_409()
        try:
            removed = st.rows_total or 0
            had_rows = st.cursor is not None
            live.reset_state(db, cfg)
            if not body.read_existing:
                try:
                    st.cursor, st.cursor_kind = live.current_end(cfg)
                    st.start_cursor = st.cursor
                except (live.LiveError, SQLAlchemyError, OSError) as e:
                    db.rollback()
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, live.describe(e))
            db.commit()
        finally:
            pipeline._lock.release()
        if had_rows:
            pipeline.start_background(user.username)  # removes the rows of the previous source from the platform
    rerun = live.switch_on(db, cfg) if body.enabled else False
    audit(db, "live_source_updated", user.id, ip=client_ip(request),
          detail=f"{body.driver} {body.table_name}, every {body.interval_seconds}s, {'on' if body.enabled else 'off'}")
    db.commit()
    if rerun and not pipeline.is_running():
        pipeline.start_background(user.username)  # back to the live view
    if cfg.enabled:
        live.worker.poke("settings")
    return {**config_out(cfg), "removed_rows": removed, "switched_on": body.enabled and not was_on, "rerun": rerun}


class SwitchIn(BaseModel):
    on: bool


@router.post("/switch")
def switch(body: SwitchIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Live analysis On / Off. Off: the bank is no longer read, the screen stays as it is, and a file loaded next is
    analysed on its own. On: back to the live view (the data the feed runs on + every bank row read), then catch up."""
    cfg = live.get_source(db)
    if cfg is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Configure the bank database first")
    if body.on and pipeline.is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, BUSY)
    rerun = False
    if body.on:
        rerun = live.switch_on(db, cfg)
    else:
        cfg.enabled = False
    audit(db, "live_switched_on" if body.on else "live_switched_off", user.id, ip=client_ip(request),
          detail=live.dataset_label(db, cfg.base_dataset_id) or "")
    db.commit()
    if rerun:
        pipeline.start_background(user.username)
    if body.on:
        live.worker.poke("switched on")
    return {"enabled": cfg.enabled, "rerun": rerun, "base_dataset": live.dataset_label(db, cfg.base_dataset_id)}


@router.post("/fetch", status_code=status.HTTP_202_ACCEPTED)
def fetch_now(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Refresh now instead of waiting for the next period."""
    cfg = live.get_source(db)
    if cfg is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Configure the bank database first")
    if not live.live_view(db, cfg):
        raise HTTPException(status.HTTP_409_CONFLICT, "Live analysis is off: switch it on first")
    live.worker.poke("manual")
    return {"status": "started"}


@router.post("/close-day", status_code=status.HTTP_202_ACCEPTED)
def close_day(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Treat the day in progress as complete and analyse it now (late rows of that day are still added)."""
    st = live.get_state(db)
    if not st.open_day:
        raise HTTPException(status.HTTP_409_CONFLICT, "No day in progress")
    day = st.open_day
    st.closed_through = day
    audit(db, "live_day_closed", user.id, detail=day, ip=client_ip(request))
    db.commit()
    live.worker.poke("day closed")
    return {"status": "started", "day": day}


@router.post("/reset", status_code=status.HTTP_202_ACCEPTED)
def remove_live_data(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Remove the transactions read from the bank database and stop the feed (the loaded file stays)."""
    _lock_or_409()
    try:
        st = live.get_state(db)
        removed = st.rows_total or 0
        cfg = live.get_source(db)
        if cfg is not None:
            cfg.enabled = False
        live.reset_state(db, cfg)
        audit(db, "live_data_removed", user.id, detail=f"{removed} transactions", ip=client_ip(request))
        db.commit()
    finally:
        pipeline._lock.release()
    pipeline.start_background(user.username)
    return {"status": "started", "removed_rows": removed}


@router.get("/fetches")
def fetches(db: Session = Depends(get_db), _: User = Depends(require_admin), lang: str = Depends(get_lang)):
    """The 30 most recent refreshes that brought data, closed a day or failed."""
    rows = db.scalars(select(LiveFetch).order_by(LiveFetch.id.desc()).limit(30)).all()
    return [{"id": r.id, "at": r.at, "status": r.status, "trigger": r.trigger, "new_rows": r.new_rows,
             "rejected": r.rejected, "changed_days": r.changed_days, "new_anomalies": r.new_anomalies,
             "duration_ms": r.duration_ms, "message": translate(r.message, lang)} for r in rows]
