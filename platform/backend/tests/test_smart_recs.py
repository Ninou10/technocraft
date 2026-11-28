"""Smarter recommendations: learned cause, action learned from operators, cost of waiting, continuation."""
import pytest
from sqlalchemy import delete

from app import smart_recs
from app.db import SessionLocal
from app.models import RecommendationAction


@pytest.fixture(autouse=True)
def no_actions():
    with SessionLocal() as db:
        db.execute(delete(RecommendationAction)); db.commit()
    yield
    with SessionLocal() as db:
        db.execute(delete(RecommendationAction)); db.commit()


def cards(client, h, lang="en"):
    return client.get("/api/recommendations", headers={**h, "Accept-Language": lang}).json()["items"]


def test_every_anomaly_card_gets_a_learned_cause_with_its_evidence(client, admin_headers):
    items = cards(client, admin_headers)
    mer = [c for c in items if c["item_id"].startswith("MER-")]
    assert mer and all(c["diagnosis"] for c in mer)
    for c in mer:
        d = c["diagnosis"]
        assert d["cause"] in smart_recs._engine().CAUSES and 0 < d["confidence"] <= 1
        assert (d["evidence"] or d["uncertain"]) and d["suggested_action"] and d["suggested_owner_label"] and "learned" in d["learned_from"]
        assert all(a["confidence"] <= d["confidence"] for a in d["alternatives"])
    owners = {c["diagnosis"]["suggested_owner"] for c in items if c["diagnosis"]}
    assert len(owners) >= 2                                   # the owner follows the cause, not one owner for all
    inc = next(c for c in items if c["item_id"].startswith("INC-"))
    assert inc["diagnosis"]["cause"] == "channel_failure" and inc["diagnosis"]["suggested_owner"] == "satim_ops"
    assert all(c["diagnosis"] is None for c in items if c["item_id"].startswith(("RULE-", "NET-", "LIFE-")))
    fr = next(c for c in cards(client, admin_headers, "fr") if c["item_id"] == mer[0]["item_id"])
    assert fr["diagnosis"]["cause_label"] != mer[0]["diagnosis"]["cause_label"]


def test_the_action_is_learned_from_operator_feedback(client, admin_headers):
    """Two 'not useful' on the action shown for a cause replace it by the next candidate; 'done' keeps it."""
    h = admin_headers
    card = next(c for c in cards(client, h) if c["item_id"].startswith("MER-"))
    first = card["diagnosis"]["suggested_action_id"]
    url = f"/api/recommendations/{card['item_id']}/state"
    r = client.post(url, headers=h, json={"state": "not_useful", "note": "wrong action"}).json()
    assert r["diagnosis"]["suggested_action_id"] == first                    # one bad outcome is not enough
    r = client.post(url, headers=h, json={"state": "not_useful", "note": "wrong again"}).json()
    second = r["diagnosis"]["suggested_action_id"]
    assert second != first and "operator outcome" in r["diagnosis"]["learned_from"]
    for _ in range(3):                                                       # the new action works three times
        r = client.post(url, headers=h, json={"state": "done"}).json()
    assert r["diagnosis"]["suggested_action_id"] == second


def test_open_cards_carry_the_cost_of_waiting_and_are_ranked_by_it(client, admin_headers):
    items = cards(client, admin_headers)
    open_mer = [c for c in items if c["item_id"].startswith("MER-") and c["status"] in ("OPEN", "STILL_FAILING")]
    assert open_mer and all(c["expected_days"] > 0 for c in open_mer)
    assert all(c["wait_cost_dzd"] == 0 for c in items if c["status"] in ("RESOLVED", "RECOVERING"))
    keys = [smart_recs.sort_key(c) for c in items]
    assert keys == sorted(keys)


def test_a_card_right_after_an_unfixed_card_of_the_same_kind_continues_it():
    prev = {"item_id": "MER-9151-E001", "start_date": "2026-10-17", "end_date": "2026-10-22", "status": "STILL_FAILING",
            "level": "CRITICAL", "reasons": []}
    cur = {"item_id": "MER-9151-E002", "start_date": "2026-10-24", "end_date": "2026-10-24", "status": "OPEN",
           "level": "LOW", "reasons": ["Priority 20/100 (LOW)."], "continues": None}
    other = {"item_id": "MER-9151-E003", "start_date": "2026-10-25", "end_date": "2026-10-25", "status": "OPEN",
             "level": "LOW", "reasons": [], "continues": None}
    smart_recs.link_continuations([cur, prev, other], {"MER-9151-E001": "DROP_VOLUME", "MER-9151-E002": "INTERRUPTION",
                                                       "MER-9151-E003": "SPIKE_AMOUNT"}, "en")
    assert cur["continues"] == "MER-9151-E001" and cur["level"] == "CRITICAL" and "Continues" in cur["reasons"][0]
    assert other["continues"] is None                         # a different kind of problem is a new card
