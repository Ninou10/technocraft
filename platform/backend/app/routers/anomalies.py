"""Detected anomaly episodes: filtered list and full explanation view (FR-05, FR-06)."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import i18n
from ..db import get_db
from ..i18n import get_lang
from ..models import Episode, MerchantDay, User
from ..security import get_current_user
from .common import EPISODE_ID, MERCHANT_ID, data_bounds, resolve_period

router = APIRouter(prefix="/api/anomalies", tags=["anomalies"])

PRIMARY = {"INTERRUPTION": "transactions", "DROP_VOLUME": "transactions", "ATYPICAL_SURGE": "transactions",
           "CHANNEL_DROP": "transactions", "PARTIAL_OUTAGE": "longest_pause", "SPIKE_DECLINED": "rejection_rate",
           "CHANNEL_DECLINED": "rejection_rate", "CHANNEL_OUTAGE": "rejection_rate", "SPIKE_AMOUNT": "median_amount",
           "AMOUNT_DROP": "median_amount", "CANCELLATION_SPIKE": "cancellation_rate", "REFUND_SPIKE": "refund_rate"}


def episode_out(e: Episode, lang: str = "en") -> dict:
    """Return the API representation of an episode, with its labels and explanation in `lang`."""
    return {"id": e.id, "merchant_id": e.merchant_id, "category": e.category, "start_date": e.start_date,
            "end_date": e.end_date, "n_days": e.n_days, "anomaly_type": e.anomaly_type,
            "type_label": i18n.type_name(e.anomaly_type, lang), "criticality": e.criticality,
            "peak_date": e.peak_date, "score": round(e.peak_score, 4), "impact_dzd": round(e.impact_dzd),
            "explanation": i18n.explanation(e.explanation, lang), "network_channel": e.network_channel,
            "network_merchants": e.network_merchants, "period": e.period, "subtype": e.subtype,
            "severity": round(e.severity, 1), "priority_rank": e.priority_rank, "priority_reason": e.priority_reason,
            "catalog_id": e.catalog_id, "catalog_type": e.catalog_type,
            "priority_drivers": [p for p in (e.priority_drivers or "").split(",") if p],
            "recurrence": e.recurrence, "incident_id": e.incident_id}


def indicators(d: MerchantDay, anomaly_type: str, lang: str = "en") -> list[dict]:
    """Return observed vs reference values of the peak day; the indicator behind the alert is flagged primary."""
    rows = [(k, i18n.INDICATORS[lang][k], obs, ref, unit) for k, obs, ref, unit in (
        ("transactions", d.tx_count, d.expected_count, "count"),
        ("rejection_rate", d.declined_rate, d.ref_declined_rate, "rate"),
        ("cancellation_rate", d.cancelled_rate, d.ref_cancelled_rate, "rate"),
        ("refund_rate", d.refunded_rate, d.ref_refunded_rate, "rate"),
        ("median_amount", d.amount_median, d.ref_amount_median, "dzd"),
        ("longest_pause", d.max_gap_hours, d.ref_max_gap_hours, "hours"))]
    primary = PRIMARY.get(anomaly_type, "transactions")
    return [{"key": k, "label": label, "observed": obs, "reference": ref, "unit": unit, "primary": k == primary}
            for k, label, obs, ref, unit in rows]


LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def level_shares(db: Session, cond: list) -> list[dict]:
    """Anomalies (episodes) per criticality level under the list's filters, always the 4 levels in this order, with
    each level's share of the total to one decimal, adding up to exactly 100.0."""
    rows = db.execute(select(Episode.criticality, func.count()).where(*cond).group_by(Episode.criticality)).all()
    found = {lv: int(n) for lv, n in rows}
    counts = {lv: found.get(lv, 0) for lv in LEVELS}
    total = sum(counts.values())
    if not total:
        return [{"level": lv, "count": 0, "share_pct": 0.0} for lv in LEVELS]
    # each level rounded normally to a tenth of a percent (equal counts always show the same share); the rounding
    # difference (at most a few tenths) goes to the largest level so the 4 cards add up to exactly 100.0
    tenths = {lv: int(1000 * n / total + 0.5) for lv, n in counts.items()}
    largest = max(LEVELS, key=lambda x: (counts[x], -LEVELS.index(x)))
    tenths[largest] += 1000 - sum(tenths.values())
    return [{"level": lv, "count": counts[lv], "share_pct": tenths[lv] / 10} for lv in LEVELS]


@router.get("")
def list_anomalies(start: date | None = None, end: date | None = None,
                   merchant_id: str | None = Query(None, pattern=MERCHANT_ID),
                   category: str | None = Query(None, max_length=64), anomaly_type: str | None = Query(None, max_length=32),
                   criticality: str | None = Query(None, pattern=r"^(CRITICAL|HIGH|MEDIUM|LOW)$"),
                   sort: str = Query("severity", pattern=r"^(severity|recent)$"),
                   page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                   db: Session = Depends(get_db), _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Return the episodes overlapping the period, filtered, sorted and paginated."""
    s, e = resolve_period(db, start, end)
    cond = [Episode.start_date <= e, Episode.end_date >= s]
    for col, val in ((Episode.merchant_id, merchant_id), (Episode.category, category), (Episode.anomaly_type, anomaly_type)):
        if val:
            cond.append(col == val)
    by_level = level_shares(db, cond)          # every level, whatever level is selected: the cards above the list
    if criticality:
        cond.append(Episode.criticality == criticality)
    total = db.scalar(select(func.count()).select_from(Episode).where(*cond)) or 0
    order = ((Episode.priority_rank, Episode.id) if sort == "severity"  # the priority queue's order (pipeline.py)
             else (Episode.end_date.desc(), Episode.priority_rank))
    items = db.scalars(select(Episode).where(*cond).order_by(*order)
                       .offset((page - 1) * page_size).limit(page_size)).all()
    return {"period": {"start": s, "end": e}, "total": total, "page": page, "page_size": page_size,
            "by_level": by_level, "items": [episode_out(x, lang) for x in items]}


@router.get("/{episode_id}")
def anomaly_detail(episode_id: str = Path(pattern=EPISODE_ID), db: Session = Depends(get_db),
                   _: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    """Return an episode with its days, peak-day indicators vs reference, factors and the merchant context series."""
    ep = db.get(Episode, episode_id)
    first = data_bounds(db)[0]
    if ep is None or ep.end_date < first:
        raise HTTPException(404, "Anomaly not found")
    days = db.scalars(select(MerchantDay).where(MerchantDay.episode_id == episode_id, MerchantDay.date >= first)
                      .order_by(MerchantDay.date)).all()
    peak = next((d for d in days if d.date == ep.peak_date), days[0])
    lo = max((date.fromisoformat(ep.start_date) - timedelta(days=21)).isoformat(), first)
    hi = (date.fromisoformat(ep.end_date) + timedelta(days=7)).isoformat()
    context = db.scalars(select(MerchantDay).where(MerchantDay.merchant_id == ep.merchant_id,
                                                   MerchantDay.date >= lo, MerchantDay.date <= hi)
                         .order_by(MerchantDay.date)).all()
    return {**episode_out(ep, lang),
            "contributing_factors": [i18n.factor(f, lang) for f in ep.contributing_factors.split(" | ") if f],
            "checks": [c.strip() for c in i18n.checks(peak.trap_checks or "", lang).split("; ") if c.strip()],
            "indicators": indicators(peak, ep.anomaly_type, lang),
            "model": {"statistical": round(peak.rank_statistical, 3), "logistic": round(peak.rank_logistic, 3),
                      "autoencoder": round(peak.rank_autoencoder, 3),
                      "unusual_features": [f.strip() for f in peak.ae_top_features.split(",") if f.strip()],
                      "reference": peak.reference_source},
            "days": [{"date": d.date, "score": round(d.anomaly_score, 4), "severity": round(d.severity_score, 1),
                      "criticality": d.criticality, "anomaly_type": d.anomaly_type,
                      "type_label": i18n.type_name(d.anomaly_type, lang), "explanation": i18n.explanation(d.explanation, lang),
                      "impact_dzd": round(d.impact_dzd)} for d in days],
            "context": [{"date": d.date, "transactions": d.tx_count,
                         "expected": round(d.expected_count, 1) if d.expected_count is not None else None,
                         "rejection_rate": d.declined_rate, "reference_rejection_rate": d.ref_declined_rate,
                         "is_anomaly": d.is_anomaly, "score": round(d.anomaly_score, 4)} for d in context]}
