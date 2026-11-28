"""Share of each anomaly type above the Anomalies list (GET /api/anomalies -> by_type)."""


def test_type_shares_add_up_to_100_and_match_the_list(client, admin_headers):
    d = client.get("/api/anomalies", headers=admin_headers, params={"page_size": 200}).json()
    shares = d["by_type"]
    assert shares and round(sum(s["share_pct"] for s in shares), 1) == 100.0
    assert sum(s["count"] for s in shares) == d["total"]
    counts = {}
    for e in d["items"]:
        counts[e["anomaly_type"]] = counts.get(e["anomaly_type"], 0) + 1
    assert {s["anomaly_type"]: s["count"] for s in shares} == counts
    assert [s["count"] for s in shares] == sorted((s["count"] for s in shares), reverse=True)
    by_count = {}
    for s in shares:                                        # same count -> same percentage shown
        by_count.setdefault(s["count"], set()).add(s["share_pct"])
    assert all(len(v) == 1 for v in by_count.values())


def test_selecting_a_type_keeps_every_card(client, admin_headers):
    all_types = client.get("/api/anomalies", headers=admin_headers).json()["by_type"]
    one = all_types[-1]["anomaly_type"]
    d = client.get("/api/anomalies", headers=admin_headers, params={"anomaly_type": one}).json()
    assert d["by_type"] == all_types                       # the cards do not change when one is picked
    assert d["total"] == all_types[-1]["count"]           # the list does
    assert all(e["anomaly_type"] == one for e in d["items"])
