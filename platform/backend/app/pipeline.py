"""Backend pipeline: official CSV files -> AI engine (clean, daily features, predict) -> database."""
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import delete, insert

from .config import get_settings
from .db import SessionLocal
from sqlalchemy import select
from .models import Dataset, Episode, Merchant, MerchantDay, PipelineRun, Transaction

_lock = threading.Lock()
TYPE_LABEL: dict[str, str] = {}


def engine_modules():
    """Import the AI engine (ai_engine/ on sys.path) and return (clean, build_daily, joblib, TYPE_LABEL)."""
    root = str(get_settings().ai_engine_dir)
    if root not in sys.path:
        sys.path.insert(0, root)
    import joblib
    from data.cleaning import clean
    from data.daily_features import build_daily
    from models.statistical import TYPE_LABEL as labels
    TYPE_LABEL.update(labels)
    return clean, build_daily, joblib, labels


def is_running() -> bool:
    return _lock.locked()


def _none(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    return v.item() if isinstance(v, np.generic) else v


def _records(df: pd.DataFrame) -> list[dict]:
    return [{k: _none(v) for k, v in row.items()} for row in df.to_dict("records")]


def active_source(db) -> tuple[Path | None, Path | None, str]:
    """Return (monitoring file, template file, label): the active uploaded dataset, else the official test file."""
    raw = get_settings().raw_dir
    ds = db.scalar(select(Dataset).where(Dataset.is_active.is_(True)).limit(1))
    if ds is not None and Path(ds.stored_path).exists():
        return Path(ds.stored_path), None, ds.filename
    test, tpl = raw / "X_test_transactions.csv", raw / "y_pred_template.csv"
    return (test if test.exists() else None), (tpl if tpl.exists() else None), "official test file"


def compute(raw_dir: Path, monitoring_path: Path | None, template_path: Path | None) -> dict[str, pd.DataFrame]:
    """Run the AI engine: official history + monitoring file -> tables to store (no card data)."""
    s = get_settings()
    clean, build_daily, joblib, _ = engine_modules()
    model = joblib.load(s.ai_engine_dir / "models" / "saved" / "ensemble.joblib")
    tx_hist, _ = clean(pd.read_csv(raw_dir / "X_train_transactions.csv"))
    tx_hist["period"] = "history"
    monitoring_start = None
    frames = [tx_hist]
    if monitoring_path is not None:
        tx_new, _ = clean(pd.read_csv(monitoring_path))
        if tx_new.empty:
            raise ValueError("the monitoring file has no valid transaction after cleaning")
        tx_new["period"] = "monitoring"
        monitoring_start = tx_new["date"].min()
        frames = [tx_hist[tx_hist["date"] < monitoring_start], tx_new]
    tx = pd.concat(frames, ignore_index=True)

    daily = build_daily(tx.drop(columns="period"), str(template_path) if template_path else None,
                        dispersion=getattr(model, "dispersion", 1.0))
    pred = model.predict(daily)
    pred["period"] = np.where(monitoring_start is not None and pred["date"] >= (monitoring_start or ""), "monitoring", "history")

    transactions = pd.DataFrame({
        "merchant_id": tx["merchant_id"], "ts": tx["transaction_date"].astype(str).str[:19], "date": tx["date"],
        "hour": tx["hour"].astype(int), "amount": tx["amount"].where(tx["amount_valid"].astype(bool)),
        "amount_valid": tx["amount_valid"].astype(bool), "channel": tx["payment_channel"].fillna("Unknown"),
        "status": tx["transaction_status"], "category": tx["merchant_category"], "period": tx["period"]})

    days = pd.DataFrame({
        "merchant_id": pred["merchant_id"], "date": pred["date"], "category": pred["merchant_category"],
        "period": pred["period"], "is_holiday": pred["is_holiday"].fillna(0).astype(bool),
        "tx_count": pred["tx_count"].fillna(0).astype(int), "n_declined": pred["n_declined"].fillna(0).astype(int),
        "n_cancelled": pred["n_cancelled"].fillna(0).astype(int), "n_refunded": pred["n_refunded"].fillna(0).astype(int),
        "value_accepted": pred["amount_accepted_sum"].fillna(0.0), "expected_count": pred["expected_count"],
        "declined_rate": pred["declined_rate"], "ref_declined_rate": pred["ref_declined_rate"],
        "cancelled_rate": pred["cancelled_rate"], "ref_cancelled_rate": pred["ref_cancelled_rate"],
        "refunded_rate": pred["refunded_rate"], "ref_refunded_rate": pred["ref_refunded_rate"],
        "amount_median": pred["amount_median"], "ref_amount_median": pred["ref_amount_median"],
        "max_gap_hours": pred["max_gap_hours"], "ref_max_gap_hours": pred["ref_max_gap_hours"],
        "reference_source": pred["reference_source"].fillna(""), "anomaly_score": pred["anomaly_score"].astype(float),
        "is_anomaly": pred["is_anomaly"].astype(bool), "anomaly_type": pred["anomaly_type"].fillna("NORMAL"),
        "criticality": pred["criticality"].fillna(""), "episode_id": pred["episode_id"].fillna(""),
        "impact_dzd": pred["impact_dzd"].fillna(0.0), "explanation": pred["explanation"].fillna(""),
        "contributing_factors": pred["contributing_factors"].fillna(""),
        "rank_statistical": pred["rank_statistical"], "rank_logistic": pred["rank_logistic"],
        "rank_autoencoder": pred["rank_autoencoder"], "ae_top_features": pred["autoencoder_top_features"].fillna("")})

    flagged = pred[pred["is_anomaly"] == 1].sort_values(["episode_id", "date"])
    episodes = []
    for eid, g in flagged.groupby("episode_id"):
        peak = g.loc[g["anomaly_score"].idxmax()]
        episodes.append({
            "id": eid, "merchant_id": peak["merchant_id"], "category": peak["merchant_category"],
            "start_date": g["date"].min(), "end_date": g["date"].max(), "n_days": len(g),
            "anomaly_type": g["episode_type"].iloc[0] or peak["anomaly_type"], "criticality": peak["criticality"],
            "peak_date": peak["date"], "peak_score": float(g["anomaly_score"].max()),
            "impact_dzd": float(g["impact_dzd"].fillna(0).sum()), "explanation": peak["explanation"],
            "contributing_factors": peak["contributing_factors"] or "",
            "network_channel": peak.get("network_channel", "") or "",
            "network_merchants": int(g["network_merchants"].fillna(0).max()) if "network_merchants" in g else 0,
            "period": "monitoring" if monitoring_start and g["date"].max() >= monitoring_start else "history"})
    episodes = pd.DataFrame(episodes)

    merchants = tx.groupby("merchant_id").agg(category=("merchant_category", "first"),
                                               first_date=("date", "min"), last_date=("date", "max")).reset_index()
    merchants = merchants.rename(columns={"merchant_id": "id"})
    return {"transactions": transactions, "days": days, "episodes": episodes, "merchants": merchants,
            "monitoring_start": monitoring_start}


def run_pipeline(triggered_by: str = "system") -> int:
    """Run the pipeline once (serialized); replace the stored data atomically; return the run id."""
    if not _lock.acquire(blocking=False):
        raise RuntimeError("A pipeline run is already in progress")
    db = SessionLocal()
    monitoring_path, template_path, label = active_source(db)
    run = PipelineRun(triggered_by=triggered_by, dataset=label)
    db.add(run)
    db.commit()
    try:
        out = compute(get_settings().raw_dir, monitoring_path, template_path)
        with db.begin_nested():
            for table in (Transaction, MerchantDay, Episode, Merchant):
                db.execute(delete(table))
            db.execute(insert(Merchant), _records(out["merchants"]))
            db.execute(insert(Transaction), _records(out["transactions"]))
            db.execute(insert(MerchantDay), _records(out["days"]))
            if len(out["episodes"]):
                db.execute(insert(Episode), _records(out["episodes"]))
        run.status = "success"
        run.n_transactions = len(out["transactions"])
        run.n_merchant_days = len(out["days"])
        run.n_anomaly_days = int(out["days"]["is_anomaly"].sum())
        run.n_episodes = len(out["episodes"])
        run.monitoring_start = out["monitoring_start"]
        run.message = "ok"
    except Exception as e:
        db.rollback()
        run = db.get(PipelineRun, run.id)
        run.status = "failed"
        run.message = f"{type(e).__name__}: {e}"[:1000]
    finally:
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        rid = run.id
        db.close()
        _lock.release()
    return rid


def start_background(triggered_by: str) -> None:
    """Start a pipeline run in a daemon thread."""
    threading.Thread(target=_safe_run, args=(triggered_by,), daemon=True).start()


def _safe_run(triggered_by: str) -> None:
    try:
        run_pipeline(triggered_by)
    except RuntimeError:
        pass
