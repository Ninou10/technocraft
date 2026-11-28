"""Next best action for the priority queue (E3): GET /api/recommendations, GET /api/recommendations/{item_id}.

Read-only: builds each recommendation from the queue rows (Incident), the merchant-days, the episodes, the rule alerts
and the merchants' life-cycle watch. Logic and wording: app/recommend.py, docs/business/E3_next_best_action.md.
"""
from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import smart_recs
from .. import recommend as rec
from ..db import get_db
from ..models import Episode, Incident, Merchant, MerchantDay, NetworkFinding, RuleAlert, User
from ..security import get_current_user
from .common import resolve_period

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])
ITEM_ID = (r"^(INC-\d{4}-\d{2}-\d{2}-[A-Z]{2,12}|MER-\d{1,8}-E\d{1,6}|RULE-[A-Z]{3,12}-MER-\d{1,8}(-\d{8})?"
           r"|LIFE-MER-\d{1,8}|NET-[A-Z]{3,12})$")
MERCHANT_ID = r"^MER-\d{1,8}$"
STATUSES = r"^(OPEN|RECOVERING|RESOLVED|STILL_FAILING)$"
OPERATOR_STATES = r"^(NEW|ACKNOWLEDGED|DONE|NOT_USEFUL)$"
DAY_FIELDS = ("date", "is_anomaly", "tx_count", "expected_count", "declined_rate", "ref_declined_rate", "is_holiday",
              "reference_source", "category", "n_declined", "cancelled_rate", "ref_cancelled_rate", "refunded_rate",
              "ref_refunded_rate", "amount_median", "ref_amount_median", "max_gap_hours", "ref_max_gap_hours")


def request_lang(request: Request) -> str:
    try:                                    # main's i18n (EN/FR platform) when present
        from ..i18n import get_lang
        return get_lang(request)
    except ImportError:
        header = (request.headers.get("accept-language") or "en").lower()
        return "fr" if header.startswith("fr") else "en"


def type_label(typ: str, lang: str) -> str:
    try:
        from .. import i18n
        labels = getattr(i18n, "TYPES", {})
        if isinstance(labels.get(lang), dict) and typ in labels[lang]:
            return labels[lang][typ]
        if isinstance(labels.get(typ), dict) and lang in labels[typ]:
            return labels[typ][lang]
    except ImportError:
        pass
    from ..pipeline import TYPE_LABEL
    return TYPE_LABEL.get(typ, typ.replace("_", " ").capitalize())


class Context:
    """Every row the recommendations read, loaded once per request."""

    def __init__(self, db: Session):
        self.days: dict[str, list[dict]] = defaultdict(list)
        for d in db.scalars(select(MerchantDay)):
            self.days[d.merchant_id].append({f: getattr(d, f) for f in DAY_FIELDS})
        self.data_end = max((d["date"] for ds in self.days.values() for d in ds), default=None)
        self.episodes = db.scalars(select(Episode)).all()
        self.durations: dict[str, list[int]] = defaultdict(list)
        for e in self.episodes:
            self.durations[e.anomaly_type].append(e.n_days)
        self.rule_dates: dict[tuple[str, str], set[str]] = defaultdict(set)
        for r in db.scalars(select(RuleAlert)):
            self.rule_dates[(r.rule.split("_")[0], r.merchant_id)].add(r.date)
        self.merchants = {m.id: m for m in db.scalars(select(Merchant))}

    def earlier_episodes(self, item_id: str, merchant_id: str, start: str) -> int:
        lo = (date.fromisoformat(start) - timedelta(days=rec.RECURRENCE_DAYS)).isoformat()
        return sum(1 for e in self.episodes
                   if e.merchant_id == merchant_id and e.id != item_id and lo <= e.start_date < start)

    def lifecycle(self, merchant_id: str) -> dict:
        m = self.merchants.get(merchant_id)
        if m is None:
            return {}
        return {k: getattr(m, k, "") or "" for k in ("lifecycle", "lifecycle_status", "lifecycle_detail")}


def build(inc: Incident, ctx: Context, lang: str, rank: int | None) -> dict:
    merchants = [m for m in inc.merchant_ids.split(",") if m]
    item = {"id": inc.id, "start_date": inc.start_date, "end_date": inc.end_date, "merchants": inc.merchants,
            "days": inc.days, "anomaly_type": inc.anomaly_type, "criticality": inc.criticality,
            "severity": inc.severity, "impact_dzd": inc.impact_dzd, "root_cause": inc.root_cause,
            "merchant_ids": merchants,
            "network_channel": inc.id.rsplit("-", 1)[-1].lower() if inc.id.startswith("INC-") else ""}
    one = merchants[0] if len(merchants) == 1 else ""
    rule_dates = None
    if inc.id.startswith("RULE-"):
        prefix = inc.id.split("-")[1]
        rule_dates = {m: ctx.rule_dates.get((prefix, m), set()) for m in merchants}
    return rec.recommend(
        item, lang=lang, days_by_merchant={m: ctx.days.get(m, []) for m in merchants}, data_end=ctx.data_end,
        earlier_episodes=ctx.earlier_episodes(inc.id, one, inc.start_date) if inc.id.startswith("MER-") and one else 0,
        lifecycle=ctx.lifecycle(one) if one else None, rule_dates=rule_dates,
        similar=rec.similar_cases([n for n in ctx.durations.get(inc.anomaly_type, [])]) if not inc.id.startswith("RULE-") else None,
        type_label=type_label(inc.anomaly_type, lang), rank=rank)


def findings(db: Session) -> dict[str, dict]:
    """Rules that fire network-wide (rule prefix -> share, payments, merchants)."""
    return {f.rule.split("_")[0]: {"share": f.share, "payments": f.payments, "merchants": f.merchants}
            for f in db.scalars(select(NetworkFinding))}


def build_life(m: Merchant, ctx: Context, lang: str) -> dict:
    item = {"id": f"LIFE-{m.id}", "merchant_ids": [m.id], "start_date": "", "end_date": ""}
    return rec.recommend(item, lang=lang, days_by_merchant={m.id: ctx.days.get(m.id, [])}, data_end=ctx.data_end,
                         lifecycle=ctx.lifecycle(m.id), rank=None)


@router.get("")
def list_recommendations(request: Request, start: date | None = None, end: date | None = None,
                         status: str | None = Query(None, pattern=STATUSES),
                         merchant_id: str | None = Query(None, pattern=MERCHANT_ID),
                         operator_state: str | None = Query(None, pattern=OPERATOR_STATES),
                         db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Every queue item of the period with its next best action: open items first (queue order), resolved last."""
    lang = request_lang(request)
    s, e = resolve_period(db, start, end)
    ctx = Context(db)
    cond = [Incident.start_date <= e, Incident.end_date >= s]
    rows = db.scalars(select(Incident).where(*cond).order_by(Incident.period.desc(), Incident.rank)).all()
    items = [build(inc, ctx, lang, n) for n, inc in enumerate(rows, 1)]
    items = rec.group_rule_items(items, findings(db), lang)        # one card per merchant + rule, NET- decisions
    items += [build_life(m, ctx, lang) for m in ctx.merchants.values() if getattr(m, "lifecycle", "")]
    if merchant_id:
        items = [r for r in items if merchant_id in r["merchant_ids"]]
    items = smart_recs.attach(db, items, lang, ctx.data_end)    # operator loop: state, history, escalation
    if status:
        items = [r for r in items if r["status"] == status]
    if operator_state:
        items = [r for r in items if r["operator_state"] == operator_state]
    items.sort(key=smart_recs.sort_key)
    return {"period": {"start": s, "end": e}, "data_end": ctx.data_end, "total": len(items), "items": items}


@router.get("/{item_id}")
def recommendation_detail(request: Request, item_id: str = Path(pattern=ITEM_ID), db: Session = Depends(get_db),
                          _: User = Depends(get_current_user)):
    """The next best action of one queue item (INC- / MER-...-E / RULE-) or one life-cycle watch item (LIFE-)."""
    lang = request_lang(request)
    ctx = Context(db)
    if item_id.startswith("LIFE-"):
        m = ctx.merchants.get(item_id[len("LIFE-"):])
        if m is None or not getattr(m, "lifecycle", ""):
            raise HTTPException(404, "Not found")
        return smart_recs.attach(db, [build_life(m, ctx, lang)], lang, ctx.data_end)[0]
    if item_id.startswith(("RULE-", "NET-")):                       # a rule card covers several queue rows
        cid = rec.canonical_id(item_id)
        rows = db.scalars(select(Incident).where(Incident.id.like("RULE-%")).order_by(Incident.rank)).all()
        cards = rec.group_rule_items([build(i, ctx, lang, i.rank) for i in rows], findings(db), lang)
        card = next((c for c in cards if c["item_id"] == cid), None)
        if card is None:
            raise HTTPException(404, "Not found")
        return smart_recs.attach(db, [card], lang, ctx.data_end)[0]
    inc = db.get(Incident, item_id)
    if inc is None:
        raise HTTPException(404, "Not found")
    return smart_recs.attach(db, [build(inc, ctx, lang, inc.rank)], lang, ctx.data_end)[0]
