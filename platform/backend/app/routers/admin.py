"""Admin: pipeline runs, submission export, user accounts, audit log (FR-09, FR-10, FR-11)."""
import io

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import AuditLog, MerchantDay, PipelineRun, RefreshToken, User
from ..pipeline import active_source, is_running, start_background
from ..schemas import RunOut, UserCreate, UserOut, UserUpdate
from ..security import audit, client_ip, hash_password, require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/runs", response_model=list[RunOut])
def list_runs(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Return the 20 most recent pipeline runs."""
    return db.scalars(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(20)).all()


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def trigger_run(request: Request, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Start a pipeline run in the background (409 when one is already running)."""
    if is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "A pipeline run is already in progress")
    audit(db, "pipeline_run", user.id, ip=client_ip(request))
    db.commit()
    start_background(user.username)
    return {"status": "started"}


@router.get("/submission")
def submission(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Return y_pred_anomalies.csv: template order for the official test file, else every monitored merchant-day."""
    _, tpl_path, _ = active_source(db)
    rows = db.execute(select(MerchantDay.merchant_id, MerchantDay.date, MerchantDay.is_anomaly,
                             MerchantDay.anomaly_score, MerchantDay.period)).all()
    pred = pd.DataFrame(rows, columns=["merchant_id", "date", "is_anomaly", "anomaly_score", "period"])
    if tpl_path is not None:
        tpl = pd.read_csv(tpl_path)[["merchant_id", "date"]]
    else:
        tpl = pred.loc[pred["period"] == "monitoring", ["merchant_id", "date"]].sort_values(["date", "merchant_id"])
    if tpl.empty:
        raise HTTPException(404, "No monitored data to export")
    sub = tpl.merge(pred.drop(columns="period"), on=["merchant_id", "date"], how="left")
    sub["is_anomaly"] = sub["is_anomaly"].fillna(False).astype(int)
    sub["anomaly_score"] = sub["anomaly_score"].fillna(0.0).round(4)
    buf = io.StringIO()
    sub.to_csv(buf, index=False)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="y_pred_anomalies.csv"'})


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Return all user accounts."""
    return db.scalars(select(User).order_by(User.id)).all()


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Create an account (409 when the username exists)."""
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already exists")
    user = User(username=body.username, hashed_password=hash_password(body.password), role=body.role)
    db.add(user)
    audit(db, "user_created", admin.id, detail=f"{body.username} ({body.role})", ip=client_ip(request))
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(body: UserUpdate, request: Request, user_id: int = Path(ge=1), db: Session = Depends(get_db),
                admin: User = Depends(require_admin)):
    """Change an account's role or active flag; deactivation revokes its sessions."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if user.id == admin.id and (body.is_active is False or (body.role and body.role != "admin")):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate or demote your own account")
    if body.role:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
                       .values(revoked_at=pd.Timestamp.utcnow().to_pydatetime()))
    audit(db, "user_updated", admin.id, detail=f"{user.username}: {body.model_dump(exclude_none=True)}",
          ip=client_ip(request))
    db.commit()
    return user


@router.get("/audit")
def audit_log(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Return the most recent audit-log entries."""
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    return [{"at": r.at, "user_id": r.user_id, "action": r.action, "detail": r.detail, "ip": r.ip} for r in rows]
