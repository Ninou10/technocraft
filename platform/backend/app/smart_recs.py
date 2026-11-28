"""Smarter recommendations (E3): learned cause, learned action choice, cost of waiting, continuation.

Added to every card after app/recommend.py built it and app/ops_loop.py added the operator state:
* diagnosis: the learned cause of the card's most urgent day (ai_engine/models/diagnosis.py, stored by the pipeline as
  diag_* on the merchant-day), its confidence, evidence and the other possible causes; owner and action follow the cause.
* action choice learned from operators: each cause has candidate actions; every 'done' counts as a success and every
  'not useful' / 'reopen' as a failure of the action shown at the time (Beta prior, the first action starts ahead).
  An action that keeps failing is replaced by the next one.
* expected_days / wait_cost_dzd: remaining duration learned from the episodes already stored (same cause, already
  lasted as long), times the money at risk per hour. Open cards are ranked by it inside the same urgency group.
* continues: a card that starts within 2 days after an unresolved card of the same merchant and the same kind of
  problem is marked as its continuation and keeps the higher level (no "new LOW card" during a long outage).
Never changes flags, scores, priority or raw data.
"""
import json
import sys
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ops_loop
from . import recommend as rec
from .config import get_settings
from .models import Episode, MerchantDay, RecommendationAction

FAILING = {"OPEN", "STILL_FAILING"}
LEVEL_ORDER = {lvl: i for i, lvl in enumerate(rec.LEVELS)}          # CRITICAL first
FAMILY = {**{t: "drop" for t in rec.DROP_FAMILY}, **{t: "decline" for t in rec.DECLINE_FAMILY},
          "SPIKE_AMOUNT": "amount", "AMOUNT_DROP": "amount", "ATYPICAL_SURGE": "surge"}
PRIOR_FIRST, PRIOR_OTHER = (4.0, 1.0), (3.0, 1.5)   # two 'not useful' in a row switch the action
CONTINUE_DAYS = 2
UNCERTAIN = 0.5      # below: the cause is shown as a possibility, check before acting
# business side (E3 / B3): money at stake decides how far a card rises. The thresholds are multiples of the MEASURED
# median value of a merchant-day; the fee rates are ASSUMED (to confirm with SATIM) and only split the amount by party.
HIGH_AT_DAYS, CRITICAL_AT_DAYS = 0.5, 2.0        # money at stake >= x median merchant-days -> at least HIGH / CRITICAL
NETWORK_FEE, MERCHANT_FEE = 0.005, 0.010         # ASSUMED: network fee and merchant service charge, share of value
MAX_CATCH_UP = 0.9
TXT = {"en": {"continues": "Continues {prev} (same merchant, same kind of problem, still not fixed).",
              "network": "network rule: the same channel failed at {n} merchants the same day",
              "learned": "learned from {n} injected training episodes (held-out accuracy {acc:.0%})",
              "feedback": "action chosen from {n} operator outcome(s) for this cause",
              "rule": "network rule (scope), not a model guess",
              "uncertain": "Cause unclear: check the day's payments before acting on it.",
              "money": "Money at stake if nothing is done: about {v} over the next {d} day(s){cu}. For SATIM and the "
                       "bank: about {net} of network fees and {msc} of merchant service charges (assumed rates).",
              "catch_up": " ({p}% of missing payments usually come back later, learned from past outages)",
              "raised": "Raised to {lvl}: the money at stake is {x} times a typical merchant-day ({day})."},
       "fr": {"continues": "Suite de {prev} (même commerçant, même type de problème, toujours pas réglé).",
              "network": "règle réseau : le même canal a échoué chez {n} commerçants le même jour",
              "learned": "appris sur {n} épisodes d'entraînement injectés (précision hors échantillon {acc:.0%})",
              "feedback": "action choisie d'après {n} retour(s) d'opérateurs pour cette cause",
              "rule": "règle réseau (périmètre), pas une estimation du modèle",
              "uncertain": "Cause incertaine : vérifier les paiements du jour avant d'agir.",
              "money": "Montant en jeu si rien n'est fait : environ {v} sur les {d} prochain(s) jour(s){cu}. Pour la "
                       "SATIM et la banque : environ {net} de frais réseau et {msc} de commissions commerçant (taux supposés).",
              "catch_up": " ({p} % des paiements manquants reviennent d'habitude plus tard, appris sur les pannes passées)",
              "raised": "Relevé à {lvl} : le montant en jeu vaut {x} fois une journée type d'un commerçant ({day})."}}


def _engine():
    path = str(get_settings().ai_engine_dir)
    if path not in sys.path:
        sys.path.insert(0, path)
    from models import diagnosis
    return diagnosis


def _eval() -> dict:
    try:
        p = get_settings().ai_engine_dir / "outputs" / "diagnosis_eval.json"
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def action_stats(db: Session) -> dict[tuple[str, str], list[int]]:
    """{(cause, action_id): [successes, failures]} from what operators did on the action shown to them."""
    stats: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in db.scalars(select(RecommendationAction).where(RecommendationAction.cause != "")):
        if r.state == "DONE":
            stats[(r.cause, r.action_id)][0] += 1
        elif r.state in ("NOT_USEFUL", "NEW"):            # 'not useful' or reopened
            stats[(r.cause, r.action_id)][1] += 1
    return stats


def choose_action(cause: str, candidates: list[str], stats) -> tuple[str, int]:
    """The candidate with the best posterior mean success (Beta prior); returns (action_id, outcomes seen)."""
    best, best_mean, seen = candidates[0], -1.0, 0
    for i, a in enumerate(candidates):
        s, f = stats.get((cause, a), (0, 0))
        seen += s + f
        pa, pb = PRIOR_FIRST if i == 0 else PRIOR_OTHER
        mean = (pa + s) / (pa + pb + s + f)
        if mean > best_mean:
            best, best_mean = a, mean
    return best, seen


class Learned:
    """What the stored data teaches, loaded once per request: worst day of each card, durations by cause."""

    def __init__(self, db: Session):
        self.days_by_episode: dict[str, list[MerchantDay]] = defaultdict(list)
        self.days_by_incident: dict[str, list[MerchantDay]] = defaultdict(list)
        for d in db.scalars(select(MerchantDay).where(MerchantDay.is_anomaly == 1)):
            if d.episode_id:
                self.days_by_episode[d.episode_id].append(d)
            if d.incident_id:
                self.days_by_incident[d.incident_id].append(d)
        self.episodes = {e.id: e for e in db.scalars(select(Episode))}
        self.durations: dict[str, list[int]] = defaultdict(list)
        for eid, e in self.episodes.items():
            worst = self.worst(self.days_by_episode.get(eid, []))
            self.durations[worst.diag_cause if worst is not None and worst.diag_cause else ""].append(e.n_days)
            self.durations["*"].append(e.n_days)
        self.stats = action_stats(db)
        # business side, learned from the stored days: value of a typical merchant-day, and how much of the payments
        # missing during a past outage came back in the 2 days after it (customers who paid later)
        every = db.execute(select(MerchantDay.merchant_id, MerchantDay.date, MerchantDay.tx_count,
                                  MerchantDay.expected_count, MerchantDay.value_accepted)).all()
        values = sorted(v for _, _, n, _, v in every if n and v)
        self.median_day_value = values[len(values) // 2] if values else 0.0
        by_day = {(m, d): (n or 0, e) for m, d, n, e, _ in every}
        missing = back = 0.0
        for eid, e in self.episodes.items():
            if FAMILY.get(e.anomaly_type) != "drop":
                continue
            ep_days = self.days_by_episode.get(eid, [])
            missing += sum(max(0.0, (d.expected_count or 0) - d.tx_count) for d in ep_days)
            end = date.fromisoformat(e.end_date)
            for k in (1, 2):
                n, exp = by_day.get((e.merchant_id, (end + timedelta(days=k)).isoformat()), (0, None))
                if exp:
                    back += max(0.0, n - exp)
        self.catch_up = round(min(MAX_CATCH_UP, back / missing), 3) if missing else 0.0

    @staticmethod
    def worst(days: list[MerchantDay]):
        return max(days, key=lambda d: (d.severity_score or 0, d.date)) if days else None

    def expected_remaining(self, cause: str, elapsed: int) -> float:
        for key in (cause, "*"):
            longer = [n - elapsed for n in self.durations.get(key, []) if n > elapsed]
            if len(longer) >= 3:
                return round(sum(longer) / len(longer), 1)
        return 1.0


def diagnosis_for(r: dict, L: Learned, lang: str, D, ev: dict) -> dict | None:
    iid = r["item_id"]
    if iid.startswith("INC-"):
        cause, conf = "channel_failure", 1.0
        days = L.days_by_incident.get(iid, [])
        votes = defaultdict(int)
        for d in days:
            if d.diag_cause:
                votes[d.diag_cause] += 1
        alt = sorted(((c, n / max(1, len(days))) for c, n in votes.items() if c != cause), key=lambda x: -x[1])[:2]
        evidence = [TXT[lang]["network"].format(n=len({d.merchant_id for d in days}) or len(r.get("merchant_ids") or []))]
        source = "network"
    elif iid.startswith("MER-"):
        d = L.worst(L.days_by_incident.get(iid) or L.days_by_episode.get(iid, []))   # card id = the days' incident_id
        if d is None or not d.diag_cause:
            return None
        cause, conf = d.diag_cause, float(d.diag_conf or 0)
        alt = json.loads(d.diag_alt or "[]")
        evidence = D.evidence_text(json.loads(d.diag_evidence or "[]"), lang)
        source = "model"
    else:
        return None                                       # rule cards and the life-cycle watch are rules, not guesses
    owner, candidates, labels = D.CAUSES[cause]
    action_id, seen = choose_action(cause, candidates, L.stats)
    fit = ev.get("fit_on", {}).get("episodes", 0)
    acc = ev.get("injected_test", {}).get("top1", 0.0)
    learned = TXT[lang]["rule"] if source == "network" else TXT[lang]["learned"].format(n=fit, acc=acc)
    if seen:
        learned += "; " + TXT[lang]["feedback"].format(n=seen)
    rec.check_wording([labels[lang], D.ACTIONS[action_id][lang], learned, *evidence])
    return {"cause": cause, "cause_label": labels[lang], "confidence": round(conf, 2), "evidence": evidence,
            "uncertain": conf < UNCERTAIN, "uncertain_label": TXT[lang]["uncertain"] if conf < UNCERTAIN else None,
            "alternatives": [{"cause": c, "cause_label": D.CAUSES[c][2][lang], "confidence": round(float(p), 2)}
                             for c, p in alt if c in D.CAUSES],
            "suggested_action_id": action_id, "suggested_action": D.ACTIONS[action_id][lang],
            "suggested_owner": owner, "suggested_owner_label": rec.OWNER_LABEL[lang].get(owner, owner),
            "learned_from": learned}


def attach(db: Session, recs: list[dict], lang: str, data_end: str | None) -> list[dict]:
    """Operator state (app/ops_loop.py), then diagnosis, learned action, cost of waiting and continuation."""
    recs = ops_loop.attach(db, recs, lang, data_end)
    lang = "fr" if lang == "fr" else "en"
    D, ev, L = _engine(), _eval(), Learned(db)
    by_merchant: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        diag = diagnosis_for(r, L, lang, D, ev)
        r["diagnosis"] = diag
        elapsed = 0
        if r.get("start_date") and r.get("end_date"):
            elapsed = (date.fromisoformat(r["end_date"]) - date.fromisoformat(r["start_date"])).days + 1
        if r["status"] in FAILING and diag:
            r["expected_days"] = L.expected_remaining(diag["cause"], elapsed)
            r["wait_cost_dzd"] = round(float(r.get("dzd_per_hour") or 0) * 24 * r["expected_days"])
        else:
            r["expected_days"], r["wait_cost_dzd"] = 0.0, 0
        r["continues"] = None
        if r["item_id"].startswith("MER-") and len(r.get("merchant_ids") or []) == 1:
            by_merchant[r["merchant_ids"][0]].append(r)
    for r in recs:
        r["business"] = business(r, L, lang, types_of(L).get(r["item_id"], ""))
    types = types_of(L)
    for cards in by_merchant.values():
        link_continuations(cards, types, lang)
    return recs


def types_of(L: Learned) -> dict[str, str]:
    return {k: L.worst(days).anomaly_type for k, days in L.days_by_incident.items() if days}


def business(r: dict, L: Learned, lang: str, anomaly_type: str) -> dict:
    """Money at stake if nothing is done (open cards): P(real problem) x money at risk per hour x expected hours left x
    share really lost (missing payments that do not come back later). A large amount raises the card's level."""
    T = TXT[lang]
    out = {"at_stake_dzd": 0, "p_real": 1.0, "lost_share": 1.0, "catch_up_learned": L.catch_up, "hours": 0.0,
           "network_fees_dzd": 0, "merchant_fees_dzd": 0, "median_day_dzd": round(L.median_day_value),
           "level_raised": False, "assumed": {"network_fee": NETWORK_FEE, "merchant_service_charge": MERCHANT_FEE}}
    diag = r.get("diagnosis")
    if r["status"] not in FAILING or not diag or not r.get("dzd_per_hour"):
        return out
    if diag["cause"] == "normal_variation":
        p_real = 1 - diag["confidence"]
    else:
        p_real = 1 - next((a["confidence"] for a in diag["alternatives"] if a["cause"] == "normal_variation"), 0.0)
    drop = FAMILY.get(anomaly_type) == "drop" or diag["cause"] in ("merchant_offline", "stopped_midday", "partial_loss")
    lost = 1 - (L.catch_up if drop else 0.0)
    hours = 24 * float(r.get("expected_days") or 0)
    at_stake = p_real * float(r["dzd_per_hour"]) * hours * lost
    out.update(at_stake_dzd=round(at_stake), p_real=round(p_real, 2), lost_share=round(lost, 2), hours=round(hours, 1),
               network_fees_dzd=round(at_stake * NETWORK_FEE), merchant_fees_dzd=round(at_stake * MERCHANT_FEE))
    if at_stake <= 0:
        return out
    fmt = lambda x: rec._fmt_dzd(x, lang) + " DZD"  # noqa: E731
    days = str(r["expected_days"]).replace(".", ",") if lang == "fr" else str(r["expected_days"])
    cu = T["catch_up"].format(p=round(L.catch_up * 100)) if drop and L.catch_up else ""
    line = T["money"].format(v=fmt(round(at_stake, -2)), d=days, cu=cu,
                             net=fmt(round(at_stake * NETWORK_FEE)), msc=fmt(round(at_stake * MERCHANT_FEE)))
    reasons = [line]
    day = L.median_day_value
    target = ("CRITICAL" if at_stake >= CRITICAL_AT_DAYS * day else "HIGH" if at_stake >= HIGH_AT_DAYS * day else None) if day else None
    if target and LEVEL_ORDER[target] < LEVEL_ORDER.get(r["level"], 9):
        r["level"], out["level_raised"] = target, True
        reasons.append(T["raised"].format(lvl=rec.LEVEL_LABEL[lang][target], x=round(at_stake / day, 1), day=fmt(round(day))))
    rec.check_wording(reasons)
    head = list(r["reasons"])[:1]                        # money right after the priority line
    r["reasons"] = head + reasons + list(r["reasons"])[1:]
    return out


def link_continuations(cards: list[dict], types: dict[str, str], lang: str) -> None:
    """One merchant's cards: a card starting within CONTINUE_DAYS after an unresolved card of the same kind of
    problem is its continuation and keeps the higher level."""
    cards.sort(key=lambda c: c["start_date"])
    for prev, cur in zip(cards, cards[1:]):
        tp, tc = types.get(prev["item_id"], ""), types.get(cur["item_id"], "")
        if not tp or FAMILY.get(tp, tp) != FAMILY.get(tc, tc):
            continue
        gap = (date.fromisoformat(cur["start_date"]) - date.fromisoformat(prev["end_date"])).days
        if 0 < gap <= CONTINUE_DAYS and prev["status"] in FAILING | {"RECOVERING"}:
            cur["continues"] = prev["item_id"]
            if LEVEL_ORDER.get(prev["level"], 9) < LEVEL_ORDER.get(cur["level"], 9):
                cur["level"] = prev["level"]
            cur["reasons"] = [TXT[lang]["continues"].format(prev=prev["item_id"])] + list(cur["reasons"])


def sort_key(r: dict) -> tuple:
    """recommend.sort_key, with open cards of the same urgency group ordered by the money at stake."""
    base = rec.sort_key(r)
    return base[:3] + (-((r.get("business") or {}).get("at_stake_dzd") or 0),) + base[3:]
