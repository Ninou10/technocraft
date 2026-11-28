"""Incidents (grouped anomalies) and bank reports (snapshots, Excel export) - FR-13, FR-14."""
import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import cluster_report
from ..db import get_db
from ..i18n import get_lang
from ..incidents import channel_timeline, find_incidents, load_days
from ..models import PipelineRun, Report, User
from ..reports import _check_wording as check_wording
from ..reports import excel, incident_report, localize, period_report
from ..security import audit, client_ip, get_current_user, require_admin
from .common import resolve_period

router = APIRouter(prefix="/api", tags=["reporting"])


def active_dataset(db: Session) -> str:
    run = db.scalar(select(PipelineRun).where(PipelineRun.status == "success").order_by(PipelineRun.id.desc()).limit(1))
    return run.dataset if run else "–"


@router.get("/incidents")
def list_incidents(start: date | None = None, end: date | None = None, category: str | None = Query(None, max_length=64),
                   db: Session = Depends(get_db), _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Return the period's incidents: anomalies grouped by significant shared patterns, ranked."""
    s, e = resolve_period(db, start, end)
    res = find_incidents(load_days(db, s, e, category))
    incs = [localize(i, None, res["base_rate"], lang) for i in res["incidents"]]
    slim = [{k: v for k, v in i.items() if k not in ("merchants", "near_misses", "text")} | {
        "merchant_ids": [m["merchant_id"] for m in i["merchants"]]} for i in incs]
    return {"period": {"start": s, "end": e}, "base_rate": res["base_rate"], "items": slim}


@router.get("/incidents/{incident_id}")
def incident_detail(incident_id: str = Path(pattern=r"^INC-\d{8}-[A-Z]{3}-[A-Za-z0-9_.,&-]{1,80}$"),
                    start: date | None = None, end: date | None = None,
                    db: Session = Depends(get_db), _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Return one incident with merchants, near-misses and, for channel incidents, the network-wide channel timeline."""
    s, e = resolve_period(db, start, end)
    res = find_incidents(load_days(db, s, e))
    inc = next((i for i in res["incidents"] if i["id"] == incident_id), None)
    if inc is None:
        raise HTTPException(404, "Incident not found in this period")
    tl = channel_timeline(db, inc["channel_key"], inc["dates"]) if inc["kind"] == "channel" else None
    return {"period": {"start": s, "end": e}, **localize(inc, tl, res["base_rate"], lang)}


@router.get("/clusters")
def list_clusters(start: date | None = None, end: date | None = None, category: str | None = Query(None, max_length=64),
                  db: Session = Depends(get_db), _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Clusters of the period: detected anomalies that share a pattern (AI engine clustering model, run now).
    Merchant-specific anomalies are counted, not listed (they are on the Anomalies page)."""
    s, e = resolve_period(db, start, end)
    res = cluster_report.clusters(db, s, e, category)
    return {"period": {"start": s, "end": e}, "summary": res["summary"],
            "items": [cluster_report.summary_item(c, lang) for c in res["clusters"]]}


class ReportIn(BaseModel):
    kind: str = Field(pattern=r"^(period|incident|cluster)$")
    start: date | None = None
    end: date | None = None
    category: str | None = Field(None, max_length=64)
    incident_id: str | None = Field(None, max_length=120)
    cluster_id: str | None = Field(None, max_length=120)
    lang: str | None = Field(None, pattern=r"^(en|fr)$")


@router.post("/reports", status_code=status.HTTP_201_CREATED)
def create_report(body: ReportIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user),
                  platform_lang: str = Depends(get_lang)):
    """Generate a report (in the platform language unless `lang` is given) and store it as an immutable snapshot."""
    s, e = resolve_period(db, body.start, body.end)
    lang = body.lang or platform_lang
    ds = active_dataset(db)
    try:
        if body.kind == "period":
            content = period_report(db, s, e, ds, body.category, lang)
        elif body.kind == "cluster":
            if not body.cluster_id:
                raise HTTPException(422, "cluster_id is required for a cluster report")
            c = cluster_report.find(db, s, e, body.cluster_id)
            if c is None:
                raise HTTPException(404, "Cluster not found in this period")
            content = cluster_report.report(db, c, s, e, ds, lang)
            check_wording(content)
        else:
            if not body.incident_id:
                raise HTTPException(422, "incident_id is required for an incident report")
            content = incident_report(db, s, e, body.incident_id, ds, lang)
    except KeyError:
        raise HTTPException(404, "Incident not found in this period")
    rep = Report(kind=body.kind, title=content["title"], dataset=ds, created_by=user.username,
                 scope=json.dumps({"start": s, "end": e, "category": body.category, "incident_id": body.incident_id,
                                   "cluster_id": body.cluster_id, "lang": lang}),
                 content=json.dumps(content, default=str, ensure_ascii=False))
    db.add(rep)
    audit(db, "report_generated", user.id, detail=content["title"], ip=client_ip(request))
    db.commit()
    return {"id": rep.id, "title": rep.title}


@router.get("/reports")
def list_reports(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Return the stored report snapshots (newest first)."""
    rows = db.scalars(select(Report).order_by(Report.id.desc()).limit(200)).all()
    return [{"id": r.id, "kind": r.kind, "title": r.title, "dataset": r.dataset, "created_by": r.created_by,
             "lang": json.loads(r.scope).get("lang", "en"),
             "created_at": r.created_at, "scope": json.loads(r.scope)} for r in rows]


@router.get("/reports/{report_id}")
def get_report(report_id: int = Path(ge=1), db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Return a stored report exactly as generated."""
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "Report not found")
    return {"id": r.id, "created_by": r.created_by, "created_at": r.created_at, **json.loads(r.content)}


@router.get("/reports/{report_id}/excel")
def report_excel(report_id: int = Path(ge=1), db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Return the report tables as an .xlsx file."""
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "Report not found")
    return Response(excel(json.loads(r.content)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="report_{r.id}.xlsx"'})


@router.post("/reports/{report_id}/delete", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(request: Request, report_id: int = Path(ge=1), db: Session = Depends(get_db),
                  admin: User = Depends(require_admin)):
    """Delete a stored report (admin only)."""
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "Report not found")
    audit(db, "report_deleted", admin.id, detail=r.title, ip=client_ip(request))
    db.delete(r)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
