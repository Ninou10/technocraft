"""Backend pipeline: official CSV files (+ live rows from the bank database) -> AI engine -> database.

Two ways to store a result:
- full run (`run_pipeline`): a dataset was loaded / activated or an admin re-ran it -> every table is replaced;
- live refresh (`apply_changes`, called by app/live.py): new rows arrived -> new transactions are APPENDED and only the
  merchant-days / episodes / merchants whose values changed are updated. Nothing already shown is removed.
Both are serialized by `_lock` so the stored tables are never written by two threads at once.
"""
import sys
import threading
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import delete, func, insert, select, update

from . import ops_loop
from .config import get_settings
from .db import SessionLocal
from .models import (ActiveData, AuditLog, Dataset, Episode, Incident, Merchant, MerchantDay, NetworkFinding,
                     PipelineRun, RecommendationAction, RecommendationSeen, Report, RuleAlert, Transaction)

_lock = threading.Lock()          # held while the analysed data is computed and written (full run or live refresh)
_full_pending = 0                 # full runs queued or running (shown as "data refresh in progress")
_pending_lock = threading.Lock()
TYPE_LABEL: dict[str, str] = {}
CLOSE_GRACE = timedelta(minutes=30)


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
    """True while a full run is queued or in progress (live refreshes are not counted: they are short)."""
    return _full_pending > 0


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


CHANNEL_KEYS = ("ecom", "pos", "app", "nfc")


def channel_columns(pred: pd.DataFrame) -> dict:
    """Return failing channel / mode / evidence and the channels each merchant normally uses (>= 5% of payments)."""
    dec = pred["surprise_channel_declined_max"].fillna(0.0)
    low = pred["surprise_channel_low_max"].fillna(0.0)
    empty = pred["tx_count"].fillna(0).eq(0)
    conds = [empty, dec >= 2, low >= 2, dec >= 1, low >= 1]
    mode = np.select(conds, ["silent", "declines", "volume", "declines_weak", "volume_weak"], default="")
    worst_dec, worst_low = pred["worst_channel_declined"].astype(str), pred["worst_channel_low"].astype(str)
    channel = np.select(conds, ["all", worst_dec, worst_low, worst_dec, worst_low], default="")
    evidence = np.where(np.char.startswith(mode.astype(str), "declines"), dec,
                        np.where(np.char.startswith(mode.astype(str), "volume"), low, np.maximum(dec, low)))
    shares = pd.DataFrame({c: pred.get(f"ref_ch_{c}_share", pd.Series(0.0, index=pred.index)).fillna(0.0)
                           for c in CHANNEL_KEYS})
    used = shares.apply(lambda r: ",".join(c for c in CHANNEL_KEYS if r[c] >= 0.05), axis=1)
    return {"failing_channel": channel, "failing_mode": mode, "channel_evidence": np.round(evidence, 3),
            "channels_used": used}


def open_day_for(file_last: str | None, live_last: str | None, closed_through: str | None,
                 now: datetime | None = None) -> str | None:
    """Return the live day still in progress (its transactions are shown, it is not scored yet), or None.

    Only the last day can be open. It is closed (complete) when: a loaded file already covers it, an administrator
    closed it, or - for a real-time feed whose dates are around today - the clock passed midnight + 30 min.
    A later day arriving closes it too, because then it is no longer the last day.
    """
    if not live_last or (file_last and file_last >= live_last) or (closed_through and closed_through >= live_last):
        return None
    now = now or datetime.now()
    day = date.fromisoformat(live_last)
    if day >= now.date() - timedelta(days=1) and now >= datetime.combine(day + timedelta(days=1), dtime()) + CLOSE_GRACE:
        return None
    return live_last


def stable_episode_ids(pred: pd.DataFrame) -> pd.DataFrame:
    """Number each merchant's episodes in date order: MER-1234-E001, E002, ...

    The engine numbers episodes with one counter across all merchants, so a single new episode would rename every
    later merchant's episodes (and change the links to them). Numbered per merchant, days added later never rename
    an existing episode.
    """
    ep = pred.loc[pred["episode_id"].fillna("").ne(""), ["merchant_id", "date", "episode_id"]]
    if ep.empty:
        return pred
    first = ep.groupby("episode_id").agg(merchant_id=("merchant_id", "first"), start=("date", "min"))
    first = first.sort_values(["merchant_id", "start"])
    number = first.groupby("merchant_id").cumcount() + 1
    names = first["merchant_id"] + "-E" + number.map("{:03d}".format)
    pred["episode_id"] = pred["episode_id"].map(names).fillna(pred["episode_id"])
    return pred


def merge_loaded(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Join the loaded file and the live rows (all cleaned): the same payment read twice is kept once, and a
    category unknown in one batch is taken from the merchant's other rows (the cleaning rule, across batches)."""
    tx = pd.concat(frames, ignore_index=True)
    tx = tx.drop_duplicates(subset=["merchant_id", "card_token", "transaction_date"], keep="first")
    imputed = tx["category_imputed"].fillna(False).astype(bool)
    unknown = imputed & tx["merchant_category"].eq("Unknown")
    if unknown.any():
        known = tx[~imputed].groupby("merchant_id")["merchant_category"].agg(lambda s: s.mode().iloc[0])
        tx.loc[unknown, "merchant_category"] = tx.loc[unknown, "merchant_id"].map(known).fillna("Unknown")
    return tx.sort_values(["transaction_date", "merchant_id"], kind="stable").reset_index(drop=True)


def compute(raw_dir: Path, monitoring_path: Path | None, template_path: Path | None,
            live: pd.DataFrame | None = None, closed_through: str | None = None) -> dict:
    """Run the AI engine: official history + monitoring file + live rows -> tables to store (no card data).

    `live` = cleaned rows read from the bank database (with a `live_seq` number). The live day still in progress is
    not scored (see open_day_for); its transactions are returned so they can be shown.
    """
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
    tx_hist["period"], tx_hist["source"] = "history", "file"
    loaded, file_last = [], None
    if monitoring_path is not None:
        tx_file, _ = clean(pd.read_csv(monitoring_path))
        if tx_file.empty:
            raise ValueError("the monitoring file has no valid transaction after cleaning")
        tx_file["source"] = "file"
        file_last = tx_file["date"].max()
        loaded.append(tx_file)
    if live is not None and len(live):
        loaded.append(live.assign(source="live"))
    open_day = open_day_for(file_last, live["date"].max() if live is not None and len(live) else None, closed_through)

    monitoring_start = None
    frames = [tx_hist]
    if loaded:
        tx_new = loaded[0] if len(loaded) == 1 else merge_loaded(loaded)
        tx_new["period"] = "monitoring"
        monitoring_start = tx_new["date"].min()
        monitored = set(tx_new["merchant_id"])
        frames = [tx_hist[(tx_hist["date"] < monitoring_start) & tx_hist["merchant_id"].isin(monitored)], tx_new]
    tx = pd.concat(frames, ignore_index=True)
    tx["live_seq"] = tx["live_seq"].fillna(-1).astype(int) if "live_seq" in tx else -1
    scored = tx[tx["date"] < open_day] if open_day else tx

    daily = build_daily(scored.drop(columns=["period", "source", "live_seq"]), str(template_path) if template_path else None,
                        dispersion=getattr(model, "dispersion", 1.0))
    pred = stable_episode_ids(model.predict(daily))      # detection: is_anomaly is decided here, and only here
    pred = joblib.load(priority_path).apply(pred)        # then the priority score (never changes a flag)
    diagnosis_path = priority_path.with_name("diagnosis.joblib")
    if diagnosis_path.exists():                          # then the learned cause of each flagged day (E3 diagnosis)
        pred = joblib.load(diagnosis_path).apply(pred)
    pred["period"] = np.where(monitoring_start is not None and pred["date"] >= (monitoring_start or ""), "monitoring", "history")

    transactions = pd.DataFrame({
        "merchant_id": tx["merchant_id"], "ts": tx["transaction_date"].astype(str).str[:19], "date": tx["date"],
        "hour": tx["hour"].astype(int), "amount": tx["amount"].where(tx["amount_valid"].astype(bool)),
        "amount_valid": tx["amount_valid"].astype(bool), "channel": tx["payment_channel"].fillna("Unknown"),
        "status": tx["transaction_status"], "category": tx["merchant_category"], "period": tx["period"],
        "source": tx["source"], "live_seq": tx["live_seq"]})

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
        "incident_id": pred.get("incident_id", pd.Series("", index=pred.index)).fillna("").astype(str),
        **{c: pred.get(c, pd.Series("", index=pred.index)).fillna("").astype(str)
           for c in ("diag_cause", "diag_alt", "diag_evidence")},
        "diag_conf": pred.get("diag_conf", pd.Series(0.0, index=pred.index)).fillna(0.0).astype(float),
        **channel_columns(pred)})

    flagged = pred[pred["is_anomaly"] == 1].sort_values(["episode_id", "date"])
    episodes = []
    for eid, g in flagged.groupby("episode_id"):
        if monitoring_start and g["date"].max() >= monitoring_start:
            g = g[g["date"] >= monitoring_start]  # the platform shows only the loaded part of an episode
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
            "incidents": incidents, "rule_alerts": alerts, "findings": findings,
            "monitoring_start": monitoring_start, "open_day": open_day}


def store_all(db, out: dict) -> None:
    """Replace every analysed table with `out` (full run)."""
    for table in (Transaction, MerchantDay, Episode, Merchant, Incident, RuleAlert, NetworkFinding):
        db.execute(delete(table))
    db.execute(insert(Merchant), _records(out["merchants"]))
    db.execute(insert(Transaction), _records(out["transactions"].drop(columns="live_seq")))
    db.execute(insert(MerchantDay), _records(out["days"]))
    if len(out["episodes"]):
        db.execute(insert(Episode), _records(out["episodes"]))
    for key, table in (("incidents", Incident), ("rule_alerts", RuleAlert), ("findings", NetworkFinding)):
        if len(out[key]):
            db.execute(insert(table), _records(out[key]))
    ops_loop.mark_seen(db, ops_loop.item_ids(out))   # starts the acknowledgement clock of new queue items


def set_run_counters(run: PipelineRun, out: dict) -> None:
    """Count what the platform shows (the monitored period only)."""
    shown = out["days"]["period"] == "monitoring"
    eps = out["episodes"]
    run.n_transactions = int((out["transactions"]["period"] == "monitoring").sum())
    run.n_merchant_days = int(shown.sum())
    run.n_anomaly_days = int(out["days"].loc[shown, "is_anomaly"].sum())
    run.n_episodes = int((eps["period"] == "monitoring").sum()) if len(eps) else 0
    run.monitoring_start = out["monitoring_start"]


# ---- live refresh: write only the difference ----------------------------------------------------------------------

def _norm(s: pd.Series, numeric: bool) -> pd.Series:
    if numeric:
        return pd.to_numeric(s, errors="coerce").astype(float).round(6)
    return s.astype(object).where(s.notna(), "").astype(str)


def _diff(db, model, new: pd.DataFrame, key: list[str]):
    """Compare the stored table with `new` on `key`: return (rows to add, changed rows with old values, removed rows)."""
    table = model.__table__
    pk = table.primary_key.columns[0].name
    old = pd.read_sql(select(*table.columns), db.connection())
    cols = list(new.columns)
    if old.empty:
        return new, new.iloc[0:0], old
    m = new.merge(old, on=key, how="outer", suffixes=("", "__old"), indicator=True)
    added = m.loc[m["_merge"] == "left_only", cols]
    removed = m.loc[m["_merge"] == "right_only"]
    both = m.loc[m["_merge"] == "both"]
    numeric = {c.name: c.type.python_type in (int, float, bool) for c in table.columns}
    changed = pd.Series(False, index=both.index)
    for c in cols:
        if c in key:
            continue
        a, b = _norm(both[c], numeric[c]), _norm(both[f"{c}__old"], numeric[c])
        changed |= ~((a == b) | (a.isna() & b.isna()))
    values = [c for c in cols if c not in key]
    removed = removed[list(dict.fromkeys(key + [pk] + [f"{c}__old" for c in values]))]
    return added, both.loc[changed], removed.rename(columns={f"{c}__old": c for c in values})


def _write(db, model, added: pd.DataFrame, changed: pd.DataFrame, removed: pd.DataFrame, cols: list[str]) -> None:
    pk_col = model.__table__.primary_key.columns[0]
    if len(added):
        db.execute(insert(model), _records(added[cols]))
    if len(changed):
        rows = changed[list(dict.fromkeys(cols + [pk_col.name]))].copy()
        if pk_col.type.python_type is int:
            rows[pk_col.name] = rows[pk_col.name].astype(int)
        db.execute(update(model), _records(rows))
    if len(removed):
        ids = removed[pk_col.name].tolist()
        ids = [int(i) for i in ids] if pk_col.type.python_type is int else ids
        db.execute(delete(model).where(pk_col.in_(ids)))


def meta_snapshot(db) -> tuple:
    """What the filter bar shows (dates, categories, channels, merchants): when it changes, the 'meta' topic changes."""
    from .routers.common import data_bounds
    return (data_bounds(db), tuple(db.scalars(select(Merchant.category).distinct().order_by(Merchant.category))),
            tuple(db.scalars(select(Transaction.channel).distinct().order_by(Transaction.channel))),
            db.scalar(select(func.count()).select_from(Merchant)))


def apply_changes(db, out: dict, stored_seq: int) -> dict:
    """Store a live refresh: append the new live transactions, update only the rows that changed.

    Return what changed: {new_tx, changed_days, new_anomalies, topics, dates, merchants, categories}.
    """
    before = meta_snapshot(db)
    tx = out["transactions"]
    new_tx = tx[(tx["source"] == "live") & (tx["live_seq"] >= stored_seq)].drop(columns="live_seq")
    if len(new_tx):
        db.execute(insert(Transaction), _records(new_tx))

    d_add, d_chg, d_del = _diff(db, MerchantDay, out["days"], ["merchant_id", "date"])
    _write(db, MerchantDay, d_add, d_chg, d_del, list(out["days"].columns))
    eps = out["episodes"]
    if len(eps):
        e_add, e_chg, e_del = _diff(db, Episode, eps, ["id"])
    else:
        e_add = e_chg = eps
        e_del = pd.read_sql(select(*Episode.__table__.columns), db.connection())
    _write(db, Episode, e_add, e_chg, e_del, list(eps.columns) or ["id"])
    m_add, m_chg, m_del = _diff(db, Merchant, out["merchants"], ["id"])
    _write(db, Merchant, m_add, m_chg, m_del.iloc[0:0], list(out["merchants"].columns))  # merchants are never removed
    # the queue tables are derived from the days and episodes above, small, with ids that do not depend on the run:
    # rebuilt so the queue, rule anomalies and recommendations follow every live refresh
    for key, table in (("incidents", Incident), ("rule_alerts", RuleAlert), ("findings", NetworkFinding)):
        db.execute(delete(table))
        if len(out[key]):
            db.execute(insert(table), _records(out[key]))
    ops_loop.mark_seen(db, ops_loop.item_ids(out))
    db.flush()

    where = ["merchant_id", "date", "category"]
    join = lambda frames, cols: (pd.concat([f[cols] for f in frames if len(f)]) if any(len(f) for f in frames)  # noqa: E731
                                 else pd.DataFrame(columns=cols))
    days = join([d_add, d_chg, d_del], where)
    days = days[days["date"] >= (out["monitoring_start"] or "")]
    mon = lambda df: df["date"] >= (out["monitoring_start"] or "")  # noqa: E731
    new_anomalies = int(d_add.loc[mon(d_add), "is_anomaly"].sum()) if len(d_add) else 0
    if len(d_chg):
        was = pd.to_numeric(d_chg["is_anomaly__old"], errors="coerce").fillna(0).astype(bool)
        new_anomalies += int((d_chg["is_anomaly"].astype(bool) & ~was & mon(d_chg)).sum())

    touched = join([new_tx, days], where)
    ep_rows = join([e_add, e_chg, e_del], ["merchant_id", "category", "start_date", "end_date"])
    dates = list(touched["date"])
    merchants = set(touched["merchant_id"])
    categories = set(touched["category"])
    if len(ep_rows):
        dates += list(ep_rows["start_date"].dropna()) + list(ep_rows["end_date"].dropna())
        merchants |= set(ep_rows["merchant_id"].dropna())
        categories |= set(ep_rows["category"].dropna())
    topics = (["tx"] if len(new_tx) else []) + (["scores"] if len(days) or len(ep_rows) else [])
    if meta_snapshot(db) != before:
        topics.append("meta")
    return {"new_tx": int(len(new_tx)), "changed_days": int(len(days)), "new_anomalies": new_anomalies,
            "topics": topics, "dates": [min(dates), max(dates)] if dates else None,
            "merchants": sorted(merchants), "categories": sorted(categories)}


# ---- full run --------------------------------------------------------------------------------------------------------

def run_pipeline(triggered_by: str = "system") -> int:
    """Run the pipeline once (waits for a live refresh to finish); replace the stored data atomically; return the run id."""
    global _full_pending
    with _pending_lock:
        _full_pending += 1
    try:
        with _lock:
            return _run(triggered_by)
    finally:
        with _pending_lock:
            _full_pending -= 1


def source_key(monitoring_path: Path | None) -> str:
    """Identity of the data being analysed: the stored file (each upload has its own), or the official test file."""
    return str(Path(monitoring_path).resolve()) if monitoring_path is not None else "none"


def reset_for_new_data(db, key: str, label: str) -> dict | None:
    """The active data changed (another file uploaded or activated): remove what belonged to the previous data, so
    nothing of it is shown with the new data. Removed: saved reports, operator statuses and their history, the
    acknowledgement clocks. Kept: accounts, the audit trail, the uploaded files (they can be activated again), the
    live connection. Operator actions are archived, not deleted: the screens no longer show them, the audit of who did
    what stays, and the learned action choice (app/smart_recs.py) keeps learning from them. Same data re-run or live
    refresh: nothing removed. Returns the counts removed, or None."""
    current = db.get(ActiveData, 1)
    if current is None:                          # first run on this database: nothing to compare with
        db.add(ActiveData(id=1, source_key=key, label=label))
        return None
    if current.source_key == key:
        return None
    removed = {"reports": db.execute(delete(Report)).rowcount,
               "statuses": db.execute(update(RecommendationAction).where(RecommendationAction.archived.is_(False))
                                      .values(archived=True)).rowcount,
               "clocks": db.execute(delete(RecommendationSeen)).rowcount}
    db.add(AuditLog(action="previous_data_cleared", detail=(
        f"{current.label or 'previous data'} -> {label}: {removed['reports']} report(s), "
        f"{removed['clocks']} clock(s) removed, {removed['statuses']} status record(s) archived")[:500]))
    current.source_key, current.label, current.loaded_at = key, label, datetime.now(timezone.utc)
    return removed


def remember_active_data() -> None:
    """At start-up, on a database that has data but no record of which (created before this check existed): record
    the active source, so the next change of file is detected and cleaned."""
    db = SessionLocal()
    try:
        if db.get(ActiveData, 1) is None and db.scalar(select(func.count()).select_from(PipelineRun).where(
                PipelineRun.status == "success")):
            path, _, label = active_source(db)
            db.add(ActiveData(id=1, source_key=source_key(path), label=label))
            db.commit()
    finally:
        db.close()


def _run(triggered_by: str) -> int:
    from . import live
    db = SessionLocal()
    monitoring_path, template_path, label = active_source(db)
    run = PipelineRun(triggered_by=triggered_by, dataset=label)
    db.add(run)
    db.commit()
    try:
        rows, closed_through = live.rows_for_run(db)
        out = compute(get_settings().raw_dir, monitoring_path, template_path, live=rows, closed_through=closed_through)
        with db.begin_nested():                  # all or nothing: a failed run removes nothing
            reset_for_new_data(db, source_key(monitoring_path), label)   # before store_all: it starts the new clocks
            store_all(db, out)
            live.after_full_run(db, out, rows)
        run.status = "success"
        set_run_counters(run, out)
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
    return rid


def start_background(triggered_by: str) -> None:
    """Start a pipeline run in a daemon thread (counted as running at once, so the UI shows it immediately)."""
    global _full_pending
    with _pending_lock:
        _full_pending += 1

    def target():
        global _full_pending
        try:
            run_pipeline(triggered_by)
        finally:
            with _pending_lock:
                _full_pending -= 1

    threading.Thread(target=target, daemon=True).start()
