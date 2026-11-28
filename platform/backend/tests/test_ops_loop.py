"""Operator loop of the recommendations (E3): acknowledge / done / not useful, escalation, recovery stays data-only."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select, update

from app import pipeline
from app.db import SessionLocal
from app.models import MerchantDay, RecommendationAction, RecommendationSeen
from conftest import login

FAILING = ("OPEN", "STILL_FAILING")


@pytest.fixture(autouse=True)
def no_actions():
    """Every test starts and ends with no operator action, so other tests see the data-only status."""
    with SessionLocal() as db:
        db.execute(delete(RecommendationAction)); db.commit()
    yield
    with SessionLocal() as db:
        db.execute(delete(RecommendationAction)); db.commit()


def recs(client, h, **q):
    return client.get("/api/recommendations", headers=h, params=q).json()


def failing_item(client, h, with_deadline=True):
    data = recs(client, h)
    item = next(r for r in data["items"] if r["status"] in FAILING and (r["ack_minutes"] or not with_deadline))
    return item, data["data_end"]


def days_fingerprint():
    with SessionLocal() as db:
        return db.execute(select(func.count(), func.sum(MerchantDay.anomaly_score), func.sum(MerchantDay.is_anomaly),
                                 func.sum(MerchantDay.severity_score))).one()


def test_every_card_starts_new_and_the_pipeline_started_its_clock(client, admin_headers):
    items = recs(client, admin_headers)["items"]
    assert items and all(r["operator_state"] == "NEW" and r["history"] == [] and r["operator"] is None for r in items)
    with SessionLocal() as db:
        seen = set(db.scalars(select(RecommendationSeen.item_id)))
    assert {r["item_id"] for r in items} <= seen


def test_ack_then_done_is_recorded_audited_and_filterable(client, admin_headers):
    h = admin_headers
    item, _ = failing_item(client, h)
    before = days_fingerprint()
    r = client.post(f"/api/recommendations/{item['item_id']}/state", headers=h, json={"state": "ack", "note": "called"})
    assert r.status_code == 200, r.text
    assert r.json()["operator_state"] == "ACKNOWLEDGED" and r.json()["operator"] == "admin"
    r = client.post(f"/api/recommendations/{item['item_id']}/state", headers=h, json={"state": "done"}).json()
    assert r["operator_state"] == "DONE" and [x["state"] for x in r["history"]] == ["DONE", "ACKNOWLEDGED"]
    assert r["history"][1]["note"] == "called"
    assert client.get(f"/api/recommendations/{item['item_id']}", headers=h).json()["operator_state"] == "DONE"
    assert [x["item_id"] for x in recs(client, h, operator_state="DONE")["items"]] == [item["item_id"]]
    audit = client.get("/api/admin/audit", headers=h).json()
    audit = audit["items"] if isinstance(audit, dict) else audit
    assert any(a["action"] == "recommendation_done" and item["item_id"] in a["detail"] for a in audit)
    assert days_fingerprint() == before                       # merchant-days, scores, flags untouched


def test_a_click_never_fakes_recovery(client, admin_headers):
    """'done' while the data still fails on a later complete day -> STILL_FAILING + escalation; before that, the
    data status is kept as it is (done today, the data ends earlier: nothing to judge yet)."""
    h = admin_headers
    item, data_end = failing_item(client, h, with_deadline=False)
    r = client.post(f"/api/recommendations/{item['item_id']}/state", headers=h, json={"state": "done"}).json()
    assert r["status"] == item["status"] and not r["escalate"]["needed"]       # data ends before today
    with SessionLocal() as db:                                                  # done before the last complete day
        db.execute(update(RecommendationAction).values(at=datetime(2026, 11, 1, 9, tzinfo=timezone.utc))); db.commit()
    r = client.get(f"/api/recommendations/{item['item_id']}", headers=h).json()
    assert r["status"] == "STILL_FAILING" and r["escalate"]["needed"] and data_end in r["escalate"]["reason"]
    fr = client.get(f"/api/recommendations/{item['item_id']}", headers={**h, "Accept-Language": "fr"}).json()
    assert "toujours en défaut" in fr["escalate"]["reason"]
    resolved = next((x for x in recs(client, h)["items"] if x["status"] in ("RESOLVED", "RECOVERING")), None)
    if resolved:                                              # a click on a recovered item does not change its status
        r = client.post(f"/api/recommendations/{resolved['item_id']}/state", headers=h, json={"state": "reopen"}).json()
        assert r["status"] == resolved["status"]


def test_untouched_item_escalates_after_its_acknowledgement_deadline(client, admin_headers):
    h = admin_headers
    item, _ = failing_item(client, h)
    assert not item["escalate"]["needed"] or item["escalate"]["overdue_minutes"]
    late = datetime.now(timezone.utc) - timedelta(minutes=item["ack_minutes"] + 30)
    with SessionLocal() as db:
        old = db.get(RecommendationSeen, item["item_id"]).first_seen_at
        db.execute(update(RecommendationSeen).where(RecommendationSeen.item_id == item["item_id"])
                   .values(first_seen_at=late)); db.commit()
    try:
        r = client.get(f"/api/recommendations/{item['item_id']}", headers=h).json()
        assert r["escalate"]["needed"] and r["escalate"]["overdue_minutes"] >= 29
        r = client.post(f"/api/recommendations/{item['item_id']}/state", headers=h, json={"state": "ack"}).json()
        assert not r["escalate"]["needed"]                    # acknowledged: the act deadline starts now
        r = client.post(f"/api/recommendations/{item['item_id']}/state", headers=h, json={"state": "not_useful"}).json()
        assert r["operator_state"] == "NOT_USEFUL" and not r["escalate"]["needed"]
    finally:
        with SessionLocal() as db:
            db.execute(update(RecommendationSeen).where(RecommendationSeen.item_id == item["item_id"])
                       .values(first_seen_at=old)); db.commit()


def test_inputs_are_checked(client, admin_headers):
    h = admin_headers
    item, _ = failing_item(client, h)
    url = f"/api/recommendations/{item['item_id']}/state"
    assert client.post(url, json={"state": "ack"}).status_code == 401
    assert client.post(url, headers=h, json={"state": "resolved"}).status_code == 422      # recovery is data-only
    assert client.post(url, headers=h, json={"state": "ack", "note": "x" * 501}).status_code == 422
    assert client.post("/api/recommendations/MER-0000-E9/state", headers=h, json={"state": "ack"}).status_code == 404
    assert client.post("/api/recommendations/drop table/state", headers=h, json={"state": "ack"}).status_code in (404, 422)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(RecommendationAction)) == 0


def test_an_analyst_can_act(client, analyst):
    h = login(client, *analyst)
    item, _ = failing_item(client, h)
    r = client.post(f"/api/recommendations/{item['item_id']}/state", headers=h, json={"state": "ack"}).json()
    assert r["operator"] == analyst[0]


def test_actions_and_clocks_survive_a_full_re_run(client, admin_headers):
    h = admin_headers
    item, _ = failing_item(client, h)
    client.post(f"/api/recommendations/{item['item_id']}/state", headers=h, json={"state": "ack", "note": "kept"})
    with SessionLocal() as db:
        seen = db.get(RecommendationSeen, item["item_id"]).first_seen_at
    pipeline.run_pipeline("tests")
    r = client.get(f"/api/recommendations/{item['item_id']}", headers=h).json()
    assert r["operator_state"] == "ACKNOWLEDGED" and r["history"][0]["note"] == "kept"
    with SessionLocal() as db:
        assert db.get(RecommendationSeen, item["item_id"]).first_seen_at == seen


def test_the_queue_speaks_french(client, admin_headers):
    from app import i18n
    items = client.get("/api/queue?page_size=200", headers={**admin_headers, "Accept-Language": "fr"}).json()["items"]
    typed = [i for i in items if i["anomaly_type"] in i18n.TYPES["fr"]]
    assert typed and all(i["type_label"] == i18n.TYPES["fr"][i["anomaly_type"]] for i in typed)


def test_the_queue_splits_without_changing_ranks(client, admin_headers):
    h = admin_headers
    every = client.get("/api/queue?page_size=1000", headers=h).json()
    rank = {i["id"]: i["rank"] for i in every["items"]}
    assert [i["rank"] for i in every["items"]] == list(range(1, every["total"] + 1))
    found = client.get("/api/queue?page_size=1000&rule=false", headers=h).json()
    rules = client.get("/api/queue?page_size=1000&rule=true", headers=h).json()
    assert found["total"] + rules["total"] == every["total"] and rules["total"] > 0
    assert all(not i["rule"] for i in found["items"]) and all(i["rule"] for i in rules["items"])
    assert all(i["rank"] == rank[i["id"]] for i in found["items"] + rules["items"])


def test_grouped_cards_take_actions_on_every_id_they_answer_to(client, admin_headers):
    """A contactless group card (and the NET- decision) can be acknowledged; the ack shows on its day rows too."""
    h = admin_headers
    items = recs(client, h)["items"]
    group = next((r for r in items if r["item_id"].startswith("RULE-") and r.get("covers")), None)
    if group is None:
        pytest.skip("no grouped rule card in this data")
    r = client.post(f"/api/recommendations/{group['item_id']}/state", headers=h, json={"state": "ack"})
    assert r.status_code == 200, r.text
    day = group["covers"][0]
    assert client.get(f"/api/recommendations/{day}", headers=h).json()["operator_state"] == "ACKNOWLEDGED"
    net = next((x for x in items if x["item_id"].startswith("NET-")), None)
    if net:
        assert client.post(f"/api/recommendations/{net['item_id']}/state", headers=h, json={"state": "ack"}).status_code == 200
