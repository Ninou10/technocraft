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
from datetime import date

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
TXT = {"en": {"continues": "Continues {prev} (same merchant, same kind of problem, still not fixed).",
              "network": "network rule: the same channel failed at {n} merchants the same day",
              "learned": "learned from {n} injected training episodes (held-out accuracy {acc:.0%})",
              "feedback": "action chosen from {n} operator outcome(s) for this cause",
              "rule": "network rule (scope), not a model guess",
              "uncertain": "Cause unclear: check the day's payments before acting on it."},
       "fr": {"continues": "Suite de {prev} (même commerçant, même type de problème, toujours pas réglé).",
              "network": "règle réseau : le même canal a échoué chez {n} commerçants le même jour",
              "learned": "appris sur {n} épisodes d'entraînement injectés (précision hors échantillon {acc:.0%})",
              "feedback": "action choisie d'après {n} retour(s) d'opérateurs pour cette cause",
              "rule": "règle réseau (périmètre), pas une estimation du modèle",
              "uncertain": "Cause incertaine : vérifier les paiements du jour avant d'agir."}}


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
    types = {k: L.worst(days).anomaly_type for k, days in L.days_by_incident.items() if days}
    for cards in by_merchant.values():
        link_continuations(cards, types, lang)
    return recs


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
    """recommend.sort_key, with open cards of the same urgency group ordered by the cost of waiting."""
    base = rec.sort_key(r)
    return base[:3] + (-(r.get("wait_cost_dzd") or 0),) + base[3:]
