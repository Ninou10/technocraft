"""Clusters of anomalies (GET /api/clusters) and cluster reports (POST /api/reports kind=cluster), on the official data."""
from conftest import XHR


def test_clusters_list_official_data(client, admin_headers):
    r = client.get("/api/clusters", headers=admin_headers)
    assert r.status_code == 200, r.text
    d = r.json()
    s = d["summary"]
    assert s["clusters"] == len(d["items"]) >= 1
    assert s["clustered"] + s["single"] == s["anomalies"]
    top = d["items"][0]
    # the 5 Nov e-commerce event is one cluster sharing the e-commerce channel, not separate anomalies
    assert top["start"] == top["end"] == "2026-11-05"
    assert top["n_merchants"] >= 15
    assert any(x["value"].startswith("E-commerce") for x in top["shared"])
    assert "fraud" not in r.text.lower()


def test_cluster_report_sections_follow_the_pattern(client, admin_headers):
    cid = client.get("/api/clusters", headers=admin_headers).json()["items"][0]["id"]
    for lang in ("en", "fr"):
        r = client.post("/api/reports", headers={**admin_headers, **XHR}, json={"kind": "cluster", "cluster_id": cid, "lang": lang})
        assert r.status_code == 201, r.text
        rep = client.get(f"/api/reports/{r.json()['id']}", headers=admin_headers).json()
        keys = [s["key"] for s in rep["sections"]]
        # a one-day channel outage gets the channel, refusals and same-day sections; never the category / network ones
        assert {"summary", "shared", "channel", "declines", "timing_day", "action", "merchants"} <= set(keys)
        assert not {"category", "network", "timing_spread"} & set(keys)
        table = next(s["table"] for s in rep["sections"] if s["key"] == "merchants")
        assert len(table["rows"]) >= 15
        x = client.get(f"/api/reports/{r.json()['id']}/excel", headers=admin_headers)
        assert x.status_code == 200 and x.content[:2] == b"PK"


def test_unknown_cluster_is_404(client, admin_headers):
    r = client.post("/api/reports", headers={**admin_headers, **XHR}, json={"kind": "cluster", "cluster_id": "CL-19990101-x"})
    assert r.status_code == 404
