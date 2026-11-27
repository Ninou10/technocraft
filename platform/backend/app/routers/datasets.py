"""Load new transaction data: upload + validation, dataset list, activation (then the pipeline scores it)."""
import re
import uuid
from datetime import datetime, timezone

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Path, Request, UploadFile, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import BACKEND_DIR
from ..db import get_db
from .. import live
from ..models import Dataset, User
from ..pipeline import is_running, start_background
from ..security import audit, client_ip, require_admin

router = APIRouter(prefix="/api/admin/datasets", tags=["datasets"])
UPLOAD_DIR = BACKEND_DIR / "var" / "uploads"
MAX_BYTES = 50 * 1024 * 1024
REQUIRED = ["merchant_id", "masked_pan", "transaction_date", "amount", "payment_channel", "transaction_status",
            "merchant_category"]
STATUSES = {"Accepted", "Declined", "Cancelled", "Refunded"}


def dataset_out(d: Dataset) -> dict:
    return {"id": d.id, "filename": d.filename, "uploaded_by": d.uploaded_by, "uploaded_at": d.uploaded_at,
            "rows": d.rows, "merchants": d.merchants, "date_min": d.date_min, "date_max": d.date_max,
            "is_active": d.is_active}


EXTENSIONS = (".csv", ".xlsx")


def read_table(path, extension: str) -> pd.DataFrame:
    """Read a CSV or the first sheet of an Excel workbook as text columns, or raise 422."""
    try:
        if extension == ".xlsx":
            return pd.read_excel(path, sheet_name=0, dtype=str, engine="openpyxl").fillna("")
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except Exception:
        kind = "Excel workbook" if extension == ".xlsx" else "CSV"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"The file is not a readable {kind}")


def validate(df: pd.DataFrame) -> dict:
    """Return a summary of a transactions table, or raise 422 with the problem found."""
    df.columns = [str(c).strip() for c in df.columns]
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"Missing column(s): {', '.join(missing)}. Expected: {', '.join(REQUIRED)}")
    if df.empty:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The file has no rows")
    dates = pd.to_datetime(df["transaction_date"], errors="coerce")
    bad_dates = int(dates.isna().sum())
    if bad_dates > 0.05 * len(df):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{bad_dates} of {len(df)} transaction dates cannot be read (expected YYYY-MM-DD HH:MM:SS)")
    statuses = set(df["transaction_status"].unique()) - STATUSES - {""}
    if statuses:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"Unknown transaction_status value(s): {', '.join(sorted(statuses)[:5])}")
    ids = df["merchant_id"].str.match(r"^MER-\d{1,8}$")
    if ids.mean() < 0.95:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "merchant_id values must look like MER-1234")
    return {"rows": len(df), "merchants": int(df["merchant_id"].nunique()),
            "date_min": dates.min().strftime("%Y-%m-%d"), "date_max": dates.max().strftime("%Y-%m-%d"),
            "unreadable_dates": bad_dates}


@router.get("")
def list_datasets(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Return the uploaded datasets (newest first) and whether the official test file is the active source."""
    items = db.scalars(select(Dataset).order_by(Dataset.id.desc())).all()
    return {"official_active": not any(d.is_active for d in items), "items": [dataset_out(d) for d in items]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
                 user: User = Depends(require_admin)):
    """Store and validate a transactions CSV / Excel file, make it the active dataset and start scoring it."""
    if is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "A pipeline run is in progress; try again in a few seconds")
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", file.filename or "upload.csv")[-120:]
    extension = next((e for e in EXTENSIONS if name.lower().endswith(e)), None)
    if extension is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Only .csv and .xlsx files are accepted (save older .xls files as .xlsx)")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now(timezone.utc):%Y%m%d%H%M%S}_{uuid.uuid4().hex[:8]}"
    received, stored = UPLOAD_DIR / f"{stem}{extension}", UPLOAD_DIR / f"{stem}.csv"
    size = 0
    with received.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_BYTES:
                out.close()
                received.unlink(missing_ok=True)
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File larger than 50 MB")
            out.write(chunk)
    try:
        table = read_table(received, extension)
        summary = validate(table)
        if extension != ".csv":
            table.to_csv(stored, index=False)
            received.unlink(missing_ok=True)
    except HTTPException:
        received.unlink(missing_ok=True)
        raise
    db.execute(update(Dataset).values(is_active=False))
    ds = Dataset(filename=name, stored_path=str(stored), uploaded_by=user.username, is_active=True, **{
        k: summary[k] for k in ("rows", "merchants", "date_min", "date_max")})
    db.add(ds)
    db.flush()
    live_off = live.switch_off_for_file(db, ds.id)  # a file under test is analysed on its own (FR-17)
    audit(db, "dataset_uploaded", user.id, detail=f"{name}: {summary['rows']} rows, {summary['date_min']}..{summary['date_max']}",
          ip=client_ip(request))
    if live_off:
        audit(db, "live_switched_off", user.id, detail=f"file loaded for testing: {name}", ip=client_ip(request))
    db.commit()
    start_background(user.username)
    return {**dataset_out(ds), "unreadable_dates": summary["unreadable_dates"], "pipeline": "started",
            "live_switched_off": live_off}


@router.post("/{dataset_id}/activate")
def activate(request: Request, dataset_id: int = Path(ge=0), db: Session = Depends(get_db),
             user: User = Depends(require_admin)):
    """Make an uploaded dataset (or 0 = the official test file) the active source and re-score."""
    if is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "A pipeline run is in progress; try again in a few seconds")
    if dataset_id:
        ds = db.get(Dataset, dataset_id)
        if ds is None:
            raise HTTPException(404, "Dataset not found")
    db.execute(update(Dataset).values(is_active=False))
    if dataset_id:
        ds.is_active = True
    live_off = live.switch_off_for_file(db, dataset_id)
    audit(db, "dataset_activated", user.id, detail=str(dataset_id or "official test file"), ip=client_ip(request))
    if live_off:
        audit(db, "live_switched_off", user.id, detail=f"file activated for testing: {dataset_id or 'official test file'}",
              ip=client_ip(request))
    db.commit()
    start_background(user.username)
    return {"status": "started", "live_switched_off": live_off}
