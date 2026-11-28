"""Share of each criticality level above the Anomalies list (GET /api/anomalies -> by_level)."""
LEVELS = ["CRITICAL", "HIGH", "MEDIUM", "LOW"]


def test_level_shares_add_up_to_100_and_match_the_list(client, admin_headers):
    d = client.get("/api/anomalies", headers=admin_headers, params={"page_size": 200}).json()
    shares = d["by_level"]
    assert [s["level"] for s in shares] == LEVELS                  # always the 4 levels, in this order
    assert round(sum(s["share_pct"] for s in shares), 1) == 100.0
    assert sum(s["count"] for s in shares) == d["total"]
    counts = {lv: 0 for lv in LEVELS}
    for e in d["items"]:
        counts[e["criticality"]] += 1
    assert {s["level"]: s["count"] for s in shares} == counts
    for a in shares:                                                # equal counts -> equal shares shown
        for b in shares:
            if a["count"] == b["count"]:
                assert a["share_pct"] == b["share_pct"]


def test_selecting_a_level_keeps_every_card(client, admin_headers):
    all_levels = client.get("/api/anomalies", headers=admin_headers).json()["by_level"]
    picked = next(s for s in all_levels if s["count"])
    d = client.get("/api/anomalies", headers=admin_headers, params={"criticality": picked["level"]}).json()
    assert d["by_level"] == all_levels                       # the cards do not change when one is picked
    assert d["total"] == picked["count"]                     # the list does
    assert all(e["criticality"] == picked["level"] for e in d["items"])
