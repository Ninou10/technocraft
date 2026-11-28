"""Operator loop of the recommendations (E3): who acknowledged / did what, and when it must escalate.

Recovery stays data-only: an operator action can never make an item RECOVERING or RESOLVED. 'done' only turns the
status to STILL_FAILING when the data still fails on a complete day after it. Deadlines are the recommendation's own
ack_minutes / act_minutes, counted on the wall clock from when the pipeline first produced the item.
"""
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import RecommendationAction, RecommendationSeen

ACTIONS = {"ack": "ACKNOWLEDGED", "done": "DONE", "not_useful": "NOT_USEFUL", "reopen": "NEW"}
STATES = ("NEW", "ACKNOWLEDGED", "DONE", "NOT_USEFUL")
FAILING = {"OPEN", "STILL_FAILING"}

TXT = {
    "en": {"not_acked": "not acknowledged {late} after its deadline ({limit} to acknowledge)",
           "not_acted": "acknowledged but not done {late} after its deadline ({limit} to act)",
           "still_failing": "marked done on {done}, but the data still fails on {day}"},
    "fr": {"not_acked": "non pris en charge {late} après l'échéance ({limit} pour la prise en charge)",
           "not_acted": "pris en charge mais non traité {late} après l'échéance ({limit} pour agir)",
           "still_failing": "marqué traité le {done}, mais les données sont toujours en défaut le {day}"},
}


def canonical(item_id: str) -> str:
    """The id actions are stored under (a day of a grouped recommendation -> its group), from app/recommend.py."""
    from . import recommend
    fn = getattr(recommend, "canonical_id", None)
    return fn(item_id) if fn else item_id


def _aware(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def _minutes(n: float, lang: str) -> str:
    n = int(n)
    if n < 60:
        return f"{n} min"
    h, m = divmod(n, 60)
    return f"{h} h" + (f" {m:02d}" if m else "")


def mark_seen(db: Session, item_ids, now: datetime | None = None) -> int:
    """Record the first time the pipeline produced each queue item (ids already seen keep their time)."""
    ids = {i for i in item_ids if i}
    if not ids:
        return 0
    known = set(db.scalars(select(RecommendationSeen.item_id)))
    new = ids - known
    now = now or datetime.now(timezone.utc)
    db.add_all(RecommendationSeen(item_id=i, first_seen_at=now) for i in sorted(new))
    return len(new)


def item_ids(out: dict) -> list[str]:
    """Every recommendation id a pipeline output produces: queue items (grouped ids too) and life-cycle watch items."""
    ids = list(out["incidents"]["id"]) if len(out.get("incidents", [])) else []
    m = out.get("merchants")
    if m is not None and "lifecycle" in m:
        ids += [f"LIFE-{i}" for i in m.loc[m["lifecycle"].fillna("") != "", "id"]]
    nets = {f"NET-{i.split('-')[1]}" for i in ids if i.startswith("RULE-")}   # network-wide decision cards
    return sorted({canonical(i) for i in ids} | set(ids) | nets)


def history(db: Session, item_ids) -> dict[str, list[dict]]:
    """Return {item_id: [{state, user, at, note}, ...] newest first}."""
    out: dict[str, list[dict]] = {}
    rows = db.scalars(select(RecommendationAction).where(RecommendationAction.item_id.in_(list(item_ids)),
                                                          RecommendationAction.archived.is_(False))
                      .order_by(RecommendationAction.at.desc(), RecommendationAction.id.desc()))
    for r in rows:
        out.setdefault(r.item_id, []).append({"state": r.state, "user": r.username, "at": _aware(r.at).isoformat(),
                                              "note": r.note})
    return out


def attach(db: Session, recs: list[dict], lang: str, data_end: str | None, now: datetime | None = None) -> list[dict]:
    """Add operator_state, operator, operator_at, operator_note, history and escalate to each recommendation."""
    lang = "fr" if lang == "fr" else "en"
    now = now or datetime.now(timezone.utc)
    ids = {r["item_id"] for r in recs}
    hist = history(db, ids)
    seen = {s.item_id: _aware(s.first_seen_at) for s in
            db.scalars(select(RecommendationSeen).where(RecommendationSeen.item_id.in_(list(ids))))}
    for r in recs:
        h = hist.get(r["item_id"], [])
        last = h[0] if h else None
        state = last["state"] if last else "NEW"
        r.update(operator_state=state, operator=last["user"] if last else None,
                 operator_at=last["at"] if last else None, operator_note=last["note"] if last else "", history=h)
        r["escalate"] = escalation(r, state, last, seen.get(r["item_id"]), data_end, now, lang)
        if r["escalate"]["needed"] and state == "DONE":
            r["status"] = "STILL_FAILING"
    return recs


def escalation(r: dict, state: str, last: dict | None, first_seen: datetime | None, data_end: str | None,
               now: datetime, lang: str) -> dict:
    """Return {needed, reason, overdue_minutes}: a missed deadline, or 'done' while the data still fails."""
    T = TXT[lang]
    no = {"needed": False, "reason": None, "overdue_minutes": None}
    if state == "NOT_USEFUL":
        return no
    if state == "DONE":
        done_day = date.fromisoformat(last["at"][:10])
        if r.get("status") in FAILING and data_end and date.fromisoformat(data_end) > done_day:
            return {"needed": True, "overdue_minutes": None,
                    "reason": T["still_failing"].format(done=done_day.isoformat(), day=data_end)}
        return no
    if state == "NEW":
        limit, since, key = r.get("ack_minutes"), first_seen, "not_acked"
    else:  # ACKNOWLEDGED
        limit, since, key = r.get("act_minutes"), datetime.fromisoformat(last["at"]), "not_acted"
    if not limit or since is None or r.get("status") not in FAILING:
        return no
    over = (now - since).total_seconds() / 60 - limit
    if over <= 0:
        return no
    return {"needed": True, "overdue_minutes": int(over),
            "reason": T[key].format(late=_minutes(over, lang), limit=_minutes(limit, lang))}
