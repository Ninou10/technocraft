"""Operator feedback on the priority score: "worth less / about right / worth more" re-adjusts the scoring function.

The priority score (ai_engine/models/priority.py) is x = b + w . z per anomaly type, mapped to 0-100. Each answer is a
reward signal on one anomaly: +1 (worth more), 0 (about right), -1 (worth less). It moves the weights of THAT type on
the factors that drove the anomaly's score (its two main factors, saved with the answer), expressed in score points:

    delta[type][factor] += STEP * reward          for each driving factor of the anomaly
    delta[type][base]   += BASE_STEP * reward      (the type as a whole)

bounded (MAX_FACTOR per factor, MAX_TOTAL per anomaly) so a few clicks cannot overturn the trained model. "About right"
moves nothing: it confirms the current score and is counted. The adjustment is replayed from every saved answer, in
order, so it is deterministic and survives restarts; Reset removes the answers.

Never changed by feedback:
  - detection (is_anomaly, anomaly_score, the submission): this only re-ranks detected anomalies;
  - the anomaly line: an adjusted score never goes below 20 (the detector decided it is an anomaly);
  - scores set by a rule or always critical (contactless above 2,500 DZD, food limit, network channel incident).
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import PriorityFeedback

STEP = 4.0            # score points per answer on each driving factor
BASE_STEP = 2.0       # score points per answer on the type as a whole
MAX_FACTOR = 15.0     # bound per (type, factor)
MAX_TOTAL = 25.0      # bound on one anomaly's total adjustment
FLOOR, CAP = 20.0, 99.9
FIXED_REASONS = {"contactless_cap", "food_limit", "channel_outage"}    # rule / always-critical scores: untouched
REWARD = {"less": -1, "right": 0, "more": 1}
LEVELS = ((80.0, "CRITICAL"), (60.0, "HIGH"), (40.0, "MEDIUM"), (20.0, "LOW"))


def level_of(score: float) -> str:
    return next((name for low, name in LEVELS if score >= low), "")


def weights(db: Session) -> tuple[dict, dict]:
    """Replay every answer: ({type: {factor | 'base': delta}}, {type: number of answers})."""
    delta: dict = defaultdict(lambda: defaultdict(float))
    count: dict = defaultdict(int)
    for f in db.scalars(select(PriorityFeedback).order_by(PriorityFeedback.id)):
        r = REWARD.get(f.verdict, 0)
        count[f.anomaly_type] += 1
        if not r:
            continue
        d = delta[f.anomaly_type]
        d["base"] = max(-MAX_FACTOR, min(MAX_FACTOR, d["base"] + BASE_STEP * r))
        for factor in [x for x in (f.drivers or "").split(",") if x]:
            d[factor] = max(-MAX_FACTOR, min(MAX_FACTOR, d[factor] + STEP * r))
    return {t: dict(v) for t, v in delta.items()}, dict(count)


def adjust(ep: dict, delta: dict, count: dict) -> dict:
    """Adjusted priority of one anomaly (API dict with severity, anomaly_type, priority_reason, priority_drivers)."""
    base = float(ep.get("severity") or 0.0)
    out = {"severity_base": round(base, 1), "adjustment": 0.0, "feedback_n": count.get(ep["anomaly_type"], 0),
           "adjustable": ep.get("priority_reason") not in FIXED_REASONS}
    if out["adjustable"] and ep["anomaly_type"] in delta:
        d = delta[ep["anomaly_type"]]
        drivers = ep.get("priority_drivers") or []
        if isinstance(drivers, str):
            drivers = [x for x in drivers.split(",") if x]
        a = d.get("base", 0.0) + sum(d.get(x, 0.0) for x in drivers)
        a = max(-MAX_TOTAL, min(MAX_TOTAL, a))
        new = max(FLOOR, min(CAP, base + a))
        out["adjustment"] = round(new - base, 1)
        ep = {**ep, "severity": round(new, 1), "criticality": level_of(new)}
    return {**ep, **out}


def record(db: Session, ep, verdict: str, username: str) -> None:
    db.add(PriorityFeedback(episode_id=ep.id, anomaly_type=ep.anomaly_type, drivers=ep.priority_drivers or "",
                            verdict=verdict, score=float(ep.severity or 0.0), username=username))


def reset(db: Session) -> int:
    return db.execute(delete(PriorityFeedback)).rowcount


def summary(db: Session) -> dict:
    delta, count = weights(db)
    return {"answers": sum(count.values()), "by_type": count,
            "weights": {t: {k: round(v, 1) for k, v in d.items() if v} for t, d in delta.items()},
            "step": STEP, "max_factor": MAX_FACTOR, "max_total": MAX_TOTAL}
