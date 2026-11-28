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
from .models import (Dataset, Episode, Incident, Merchant, MerchantDay, NetworkFinding, PipelineRun, RuleAlert,
                     Transaction)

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


CHANNEL_NAMES = {"ecom": "E-commerce (CIB / Edahabia)", "pos": "TPE / POS terminal", "app": "Mobile App",
                 "nfc": "Contactless / NFC"}
FIRST_ACTION = {
    "CHANNEL_OUTAGE": "SATIM operations: check the {channel} channel (gateway / switch) for all affected merchants at once.",
    "INTERRUPTION": "Acquiring bank: call the merchant and check the terminal / connection.",
    "DROP_VOLUME": "Acquiring bank: check the terminal and whether the merchant is still operating normally.",
    "PARTIAL_OUTAGE": "Acquiring bank: check when the terminal / connection stopped during the day.",
    "SPIKE_DECLINED": "Acquiring bank: look at the decline codes of the merchant's payments.",
    "CHANNEL_DECLINED": "Acquiring bank: look at the decline codes on the affected channel.",
    "CHANNEL_DROP": "Acquiring bank: check the merchant's equipment for that channel.",
    "SPIKE_AMOUNT": "Acquiring bank: confirm a price change or an amount entry error with the merchant.",
    "ATYPICAL_SURGE": "Acquiring bank: check for repeated postings or a terminal replaying payments.",
    "CANCELLATION_SPIKE": "Acquiring bank: ask the merchant why payments are being cancelled.",
    "REFUND_SPIKE": "Acquiring bank: ask the merchant why refunds are rising.",
    "UNUSUAL_HOURS": "Watch: payments at unusual hours; no action unless it repeats.",
    "CONTACTLESS_OVER_LIMIT": "Acquiring bank: check the merchant's contactless terminal limit (payments above 2,500 DZD).",
    "FOOD_AMOUNT_OVER_LIMIT": "Acquiring bank: confirm the food payment amount with the merchant (entry error?).",
}


def root_cause(tx: pd.DataFrame, date: str, channel: str) -> str:
    """For a network incident: does the channel, a card issuer group or a category explain the declines?
    Card numbers are never used; the 6-digit issuer prefix only groups cards and is never stored or shown."""
    from data.daily_features import CHANNELS
    day = tx[tx["date"] == date]
    if day.empty or not channel:
        return ""
    names = {"ecom": "E-commerce", "pos": "POS terminal", "app": "Mobile App", "nfc": "Contactless / NFC"}
    on = day["payment_channel"].map(CHANNELS).fillna("unknown").eq(channel)
    dec = day["transaction_status"].eq("Declined")
    r_on, r_off = dec[on].mean() if on.any() else 0.0, dec[~on].mean() if (~on).any() else 0.0
    parts = [f"Declines are concentrated on {names.get(channel, channel)}: {r_on:.0%} of its payments declined "
             f"vs {r_off:.0%} on the other channels that day."]
    if "card_bin" in day:
        g = day[on].groupby("card_bin")["transaction_status"].apply(lambda s: (s == "Declined").mean())
        hit = int((g >= max(2 * r_off, 0.10)).sum())
        if len(g):
            parts.append(f"{hit} of {len(g)} card issuer groups are affected, so it is not one bank's cards."
                         if hit >= max(2, len(g) // 2) else
                         f"Only {hit} of {len(g)} card issuer groups are affected: check those issuers.")
    cats = day[on & dec]["merchant_category"].nunique()
    parts.append(f"Merchants of {cats} categories are affected.")
    return " ".join(parts)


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
    from models.catalog import catalog_of, rule_catalog
    from models.lifecycle import merchant_watch
    from models.priority import level_of, rank_items, rule_anomalies
    model = joblib.load(s.ai_engine_dir / "models" / "saved" / "ensemble.joblib")
    priority_path = s.ai_engine_dir / "models" / "saved" / "priority.joblib"
    if not priority_path.exists():
        raise FileNotFoundError(f"{priority_path.name} is missing: run `python ai_engine/train_priority.py` once")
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
        # history of the monitored merchants only: other merchants would continue as zero-payment days up to the end
        # of the file and distort category peers and network day factors (test4: 38 -> 1 false alarm)
        frames = [tx_hist[(tx_hist["date"] < monitoring_start) & tx_hist["merchant_id"].isin(set(tx_new["merchant_id"]))],
                  tx_new]
    tx = pd.concat(frames, ignore_index=True)

    daily = build_daily(tx.drop(columns="period"), str(template_path) if template_path else None,
                        dispersion=getattr(model, "dispersion", 1.0))
    pred = model.predict(daily)                          # detection: is_anomaly is decided here, and only here
    pred = joblib.load(priority_path).apply(pred)        # then the priority score (never changes a flag)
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
        "rank_autoencoder": pred["rank_autoencoder"], "ae_top_features": pred["autoencoder_top_features"].fillna(""),
        "anomaly_subtype": pred.get("anomaly_subtype", pd.Series("", index=pred.index)).fillna(""),
        "severity_score": pred["severity_score"].fillna(0.0).astype(float),
        "priority_reason": pred["priority_reason"].fillna(""), "priority_drivers": pred["priority_drivers"].fillna(""),
        "catalog_id": pred["catalog_id"].fillna(""), "catalog_type": pred["catalog_type"].fillna(""),
        "trap_checks": pred.get("trap_checks", pd.Series("", index=pred.index)).fillna("").astype(str),
        "incident_id": pred.get("incident_id", pd.Series("", index=pred.index)).fillna("").astype(str)})

    flagged = pred[pred["is_anomaly"] == 1].sort_values(["episode_id", "date"])
    episodes = []
    for eid, g in flagged.groupby("episode_id"):
        peak = g.loc[g["severity_score"].idxmax()]      # the most urgent day sets the episode's priority and level
        episodes.append({
            "id": eid, "merchant_id": peak["merchant_id"], "category": peak["merchant_category"],
            "start_date": g["date"].min(), "end_date": g["date"].max(), "n_days": len(g),
            "anomaly_type": g["episode_type"].iloc[0] or peak["anomaly_type"],
            "criticality": str(level_of([peak["severity_score"]])[0]),
            "priority_reason": peak["priority_reason"] or "", "priority_drivers": peak["priority_drivers"] or "",
            "catalog_id": peak["catalog_id"] or "", "catalog_type": peak["catalog_type"] or "",
            "peak_date": peak["date"], "peak_score": float(g["anomaly_score"].max()),
            "impact_dzd": float(g["impact_dzd"].fillna(0).sum()), "explanation": peak["explanation"],
            "contributing_factors": peak["contributing_factors"] or "",
            "network_channel": peak.get("network_channel", "") or "",
            "network_merchants": int(g["network_merchants"].fillna(0).max()) if "network_merchants" in g else 0,
            "period": "monitoring" if monitoring_start and g["date"].max() >= monitoring_start else "history",
            "subtype": str(peak.get("anomaly_subtype", "") or ""), "severity": float(peak["severity_score"]),
            "recurrence": str(g["recurrence"].iloc[-1] or "") if "recurrence" in g else "",
            "incident_id": str(peak.get("incident_id", "") or ""), "trap_checks": str(peak.get("trap_checks", "") or "")})
    episodes = pd.DataFrame(episodes)
    if len(episodes):  # one priority queue over every episode of every type: rank 1 = most urgent
        episodes["priority_rank"] = episodes["id"].map(
            rank_items(episodes, "id", "severity", "impact_dzd", "end_date")).astype(int)

    incidents = []
    if len(flagged) and "incident_id" in flagged:
        for iid, g in flagged.groupby("incident_id"):  # level and severity = the incident's most urgent member
            typ = g["anomaly_type"].mode().iloc[0]
            chan = str(g["network_channel"].fillna("").iloc[0]) if "network_channel" in g else ""
            crit = g["incident_criticality"].iloc[0] if "incident_criticality" in g else g["criticality"].iloc[0]
            incidents.append({
                "id": iid, "start_date": g["date"].min(), "end_date": g["date"].max(),
                "merchants": int(g["merchant_id"].nunique()), "days": len(g), "anomaly_type": typ, "criticality": crit,
                "severity": float(g.get("incident_severity", g["severity_score"]).max()),
                "impact_dzd": float(g["impact_dzd"].fillna(0).sum()),
                "root_cause": root_cause(tx, g["date"].iloc[0], chan) if iid.startswith("INC-") else "",
                "catalog_id": catalog_of(typ)[0] if iid.startswith("INC-") else g["catalog_id"].mode().iloc[0],
                "first_action": FIRST_ACTION.get(typ, "").format(channel=CHANNEL_NAMES.get(chan, chan) or "affected"),
                "merchant_ids": ",".join(sorted(g["merchant_id"].unique())),
                "period": "monitoring" if monitoring_start and g["date"].max() >= monitoring_start else "history"})
    from models.rules import rule_alerts
    scope = tx_new if monitoring_path is not None else tx_hist
    alerts, findings = rule_alerts(scope.drop(columns="period", errors="ignore"),
                                   history=tx_hist.drop(columns="period", errors="ignore"))
    # rule anomalies (contactless cap, food limit) on days the detector did not flag: their own items in the queue
    ra = rule_anomalies(alerts, pred)
    for r in ra.itertuples(index=False):
        incidents.append({
            "id": f"RULE-{r.rule.split('_')[0]}-{r.merchant_id}-{str(r.date).replace('-', '')}",
            "start_date": r.date, "end_date": r.date, "merchants": 1, "days": 1, "anomaly_type": r.anomaly_type,
            "criticality": r.criticality, "severity": float(r.severity_score), "impact_dzd": float(r.over_amount),
            "root_cause": r.detail, "catalog_id": catalog_of(r.anomaly_type)[0],
            "first_action": FIRST_ACTION.get(r.anomaly_type, ""), "merchant_ids": r.merchant_id,
            "period": "monitoring" if monitoring_start and r.date >= monitoring_start else "history"})
    scored = ra.set_index(["merchant_id", "date", "rule"])[["severity_score", "criticality"]]
    alerts = alerts.join(scored, on=["merchant_id", "date", "rule"], rsuffix="_rule")
    alerts["severity"] = alerts["severity_score"].fillna(0.0)
    alerts["criticality"] = alerts["criticality_rule"].where(alerts["criticality_rule"].fillna("") != "", alerts["criticality"])
    alerts["catalog_id"], alerts["catalog_type"] = rule_catalog(alerts["rule"])
    alerts = alerts[["merchant_id", "date", "rule", "n", "criticality", "severity", "catalog_id", "catalog_type", "detail"]]
    findings = pd.DataFrame(findings)

    incidents = pd.DataFrame(incidents)
    if len(incidents):  # triage order = the priority queue over every type, restarting at 1 in each period
        incidents["rank"] = 0
        for per, g in incidents.groupby("period"):
            incidents.loc[g.index, "rank"] = g["id"].map(rank_items(g, "id", "severity", "impact_dzd", "end_date", "merchants"))
        incidents = incidents.sort_values(["period", "rank"], ascending=[False, True]).reset_index(drop=True)

    merchants = tx.groupby("merchant_id").agg(category=("merchant_category", "first"),
                                               first_date=("date", "min"), last_date=("date", "max")).reset_index()
    merchants = merchants.rename(columns={"merchant_id": "id"})
    watch = merchant_watch(pred)   # N3 / N11 life cycle watch list (info only)
    merchants = merchants.merge(watch[["merchant_id", "lifecycle", "lifecycle_status", "lifecycle_detail"]]
                                .rename(columns={"merchant_id": "id"}), on="id", how="left")
    merchants[["lifecycle", "lifecycle_status", "lifecycle_detail"]] = merchants[
        ["lifecycle", "lifecycle_status", "lifecycle_detail"]].fillna("")
    return {"transactions": transactions, "days": days, "episodes": episodes, "merchants": merchants,
            "incidents": incidents, "rule_alerts": alerts, "findings": findings, "monitoring_start": monitoring_start}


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
            for table in (Transaction, MerchantDay, Episode, Merchant, Incident, RuleAlert, NetworkFinding):
                db.execute(delete(table))
            db.execute(insert(Merchant), _records(out["merchants"]))
            db.execute(insert(Transaction), _records(out["transactions"]))
            db.execute(insert(MerchantDay), _records(out["days"]))
            if len(out["episodes"]):
                db.execute(insert(Episode), _records(out["episodes"]))
            for key, table in (("incidents", Incident), ("rule_alerts", RuleAlert), ("findings", NetworkFinding)):
                if len(out[key]):
                    db.execute(insert(table), _records(out[key]))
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
