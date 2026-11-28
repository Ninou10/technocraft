"""Operator feedback on the priority: worth more / less re-adjusts the type's weights; rules stay fixed; reset."""
from conftest import XHR


def _ep(client, h, eid):
    return client.get(f"/api/anomalies/{eid}", headers=h).json()


def test_feedback_moves_the_type_and_rules_stay_fixed(client, admin_headers):
    h = {**admin_headers, **XHR}
    items = client.get("/api/anomalies", headers=h, params={"page_size": 200}).json()["items"]
    learned = next(e for e in items if e["adjustable"] and e["priority_reason"] == "learned")
    fixed = next((e for e in items if not e["adjustable"]), None)
    same_type = [e["id"] for e in items if e["anomaly_type"] == learned["anomaly_type"] and e["adjustable"]]
    base = {i: _ep(client, h, i)["severity"] for i in same_type}
    try:
        r = client.post(f"/api/anomalies/{learned['id']}/feedback", headers=h, json={"verdict": "more"})
        assert r.status_code == 200 and r.json()["adjustment"] > 0
        for i in same_type:                                   # the whole type is re-weighted, never above 99.9
            s = _ep(client, h, i)["severity"]
            assert s >= base[i] and s <= 99.9
        client.post(f"/api/anomalies/{learned['id']}/feedback", headers=h, json={"verdict": "less"})
        assert _ep(client, h, learned["id"])["severity"] == base[learned["id"]]    # one more, one less: back
        right = client.post(f"/api/anomalies/{learned['id']}/feedback", headers=h, json={"verdict": "right"}).json()
        assert right["adjustment"] == 0 and right["feedback_n"] == 3                 # "about right" moves nothing
        if fixed:
            assert client.post(f"/api/anomalies/{fixed['id']}/feedback", headers=h, json={"verdict": "less"}).status_code == 409
        assert client.post(f"/api/anomalies/{learned['id']}/feedback", headers=h, json={"verdict": "x"}).status_code == 422
    finally:
        assert client.post("/api/anomalies/feedback/reset", headers=h).status_code == 200
    assert _ep(client, h, learned["id"])["severity"] == base[learned["id"]]
