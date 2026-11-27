"""Filter options, labels and data status for the UI, and the public health check."""
from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Merchant, PipelineRun, Transaction, User
from .. import i18n
from ..i18n import get_lang
from ..pipeline import TYPE_LABEL, is_running
from ..security import get_current_user
from .common import CRITICALITY_ORDER, data_bounds

router = APIRouter(prefix="/api", tags=["meta"])


def last_run(db: Session) -> PipelineRun | None:
    return db.scalar(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(1))


@router.get("/health")
def health(db: Session = Depends(get_db)):
    """Return service, database and pipeline status (no authentication)."""
    db.execute(text("SELECT 1"))
    run = last_run(db)
    return {"status": "ok", "database": "ok", "pipeline_running": is_running(),
            "last_run": run.status if run else None}


@router.get("/meta")
def meta(db: Session = Depends(get_db), _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Return categories, channels, statuses, date bounds, anomaly type labels and criticality levels."""
    lo, hi, mon = data_bounds(db)
    run = last_run(db)
    ok = db.scalar(select(PipelineRun).where(PipelineRun.status == "success").order_by(PipelineRun.id.desc()).limit(1))
    return {"dataset": ok.dataset if ok else None, "categories": sorted(db.scalars(select(Merchant.category).distinct()).all()),
            "channels": sorted(db.scalars(select(Transaction.channel).distinct()).all()),
            "statuses": ["Accepted", "Declined", "Cancelled", "Refunded"],
            "merchants": db.scalars(select(Merchant.id).order_by(Merchant.id)).all(),
            "date_min": lo, "date_max": hi, "monitoring_start": mon,
            "anomaly_types": {k: i18n.type_name(k, lang) for k in TYPE_LABEL}, "criticality_levels": CRITICALITY_ORDER,
            "data_ready": hi is not None, "pipeline_running": is_running(),
            "last_run": {"status": run.status, "finished_at": run.finished_at, "dataset": run.dataset} if run else None}
