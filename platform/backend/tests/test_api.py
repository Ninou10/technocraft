"""Functional requirements, privacy, wording, correctness and performance."""
import time

import pandas as pd
import pytest

from app.config import get_settings

BANNED = ["fraud", "fraude", "suspicious", "masked_pan", "card_token", "card_bin"]


def test_meta_and_health(client, admin_headers):
    assert client.get("/api/health").json()["status"] == "ok"
    m = client.get("/api/meta", headers=admin_headers).json()
    assert m["data_ready"] and m["monitoring_start"] == "2026-10-25" and len(m["merchants"]) == 36
    assert "E-commerce (CIB / Edahabia)" in m["channels"] and len(m["categories"]) == 7


def test_overview_landing(client, admin_headers):
    o = client.get("/api/overview", headers=admin_headers).json()
    assert o["period"] == {"start": "2026-10-25", "end": "2026-11-13"}
    k = o["kpis"]
    assert k["transactions"] > 0 and 0 <= k["rejection_rate"] < 1 and k["active_merchants"] == 36
    assert o["previous_kpis"] is None and o["previous_period"] is None  # the period before is history: never shown
    sub = client.get("/api/overview?start=2026-11-04&end=2026-11-13", headers=admin_headers).json()
    assert sub["previous_period"] == {"start": "2026-10-25", "end": "2026-11-03"} and sub["previous_kpis"]["transactions"] > 0
    assert len(o["trend"]) == 20 and {"transactions", "rejection_rate", "anomalies"} <= set(o["trend"][0])
    assert o["by_channel"] and o["by_category"] and o["priority"]
    assert o["priority"][0]["criticality"] == "CRITICAL"
    tx = client.get("/api/transactions", headers=admin_headers).json()
    assert tx["total"] == k["transactions"]


def test_signals_s1_to_s5_surface(client, admin_headers):
    types = {e["anomaly_type"] for e in client.get("/api/anomalies?start=2026-09-01&end=2026-11-13&page_size=200",
                                                    headers=admin_headers).json()["items"]}
    assert {"DROP_VOLUME", "INTERRUPTION", "SPIKE_DECLINED"} <= types
    assert types & {"ATYPICAL_SURGE", "SPIKE_AMOUNT"}


def test_anomaly_detail_has_full_explanation(client, admin_headers):
    items = client.get("/api/anomalies", headers=admin_headers).json()["items"]
    for e in items[:10]:
        d = client.get(f"/api/anomalies/{e['id']}", headers=admin_headers).json()
        assert d["merchant_id"] and d["start_date"] and d["end_date"] and d["criticality"]
        assert 0 <= d["score"] <= 1 and len(d["explanation"]) > 40
        primary = [i for i in d["indicators"] if i["primary"]]
        assert len(primary) == 1 and primary[0]["observed"] is not None
        assert d["contributing_factors"] and d["context"] and d["days"]


def test_incident_queue_groups_the_network_failure(client, admin_headers):
    h = admin_headers
    items = client.get("/api/queue", headers=h).json()["items"]
    assert [i["rank"] for i in items] == list(range(1, len(items) + 1))
    first = items[0]
    assert first["shared"] and first["merchants"] >= 10 and first["criticality"] == "CRITICAL"
    d = client.get(f"/api/queue/{first['id']}", headers=h).json()
    assert "E-commerce" in d["root_cause"] and "E-commerce" in d["first_action"]
    assert len({m["merchant_id"] for m in d["members"]}) == first["merchants"]
    one = next(i for i in items if not i["shared"])
    assert client.get(f"/api/queue/{one['id']}", headers=h).json()["members"]


def test_anomalies_come_out_of_the_priority_queue(client, admin_headers):
    items = client.get("/api/anomalies?start=2026-09-01&end=2026-11-13&page_size=200", headers=admin_headers).json()["items"]
    sev, ranks = [e["severity"] for e in items], [e["priority_rank"] for e in items]
    assert sev == sorted(sev, reverse=True) and ranks == sorted(ranks)
    level = lambda s: "CRITICAL" if s >= 80 else "HIGH" if s >= 60 else "MEDIUM" if s >= 40 else "LOW"  # noqa: E731
    assert all(e["criticality"] == level(e["severity"]) for e in items)


def test_rule_anomalies_are_ranked_in_the_queue(client, admin_headers):
    items = client.get("/api/queue?page_size=200", headers=admin_headers).json()["items"]
    rule = [i for i in items if i["rule"]]
    assert rule and all(i["anomaly_type"] in ("CONTACTLESS_OVER_LIMIT", "FOOD_AMOUNT_OVER_LIMIT") for i in rule)
    assert all(i["severity"] == 100 and i["criticality"] == "CRITICAL"
               for i in rule if i["anomaly_type"] == "CONTACTLESS_OVER_LIMIT")
    sev = [i["severity"] for i in items]
    assert sev == sorted(sev, reverse=True)      # one queue, every type
    d = client.get(f"/api/queue/{rule[0]['id']}", headers=admin_headers).json()
    assert d["members"] and d["members"][0]["merchant_id"] == rule[0]["merchant_ids"][0]


def test_types_carry_their_list_id_and_merchants_their_life_cycle(client, admin_headers):
    h = admin_headers
    eps = client.get("/api/anomalies?start=2026-09-01&end=2026-11-13&page_size=200", headers=h).json()["items"]
    assert eps and all(e["catalog_id"] for e in eps)
    assert any(e["catalog_type"] == "NETWORK_CHANNEL_OUTAGE" for e in eps)   # N6, CHANNEL_OUTAGE in the code
    rules = client.get("/api/rules?page_size=200", headers=h).json()["items"]
    assert any(a["catalog_id"] == "R1" for a in rules)
    merchants = client.get("/api/merchants", headers=h).json()["items"]
    assert all({"lifecycle", "lifecycle_status", "lifecycle_detail"} <= set(m) for m in merchants)
    assert all(m["lifecycle"] in ("", "CHURN_RISK", "NEW_MERCHANT_PROFILE") for m in merchants)


def test_business_rules_are_kept_apart(client, admin_headers):
    r = client.get("/api/rules", headers=admin_headers).json()
    assert r["by_rule"].get("CONTACTLESS_CAP", 0) > 0
    assert any(f["rule"] == "CONTACTLESS_CAP" for f in r["findings"])
    assert all({"merchant_id", "date", "rule", "detail"} <= set(a) for a in r["items"])


def test_anomaly_shows_severity_subtype_and_checks(client, admin_headers):
    h = admin_headers
    for e in client.get("/api/anomalies", headers=h).json()["items"][:10]:
        # priority score: a detected anomaly scores 20-100 (ai_engine/models/priority.py)
        assert 20 <= e["severity"] <= 100 and e["subtype"] and e["priority_rank"] >= 1
        d = client.get(f"/api/anomalies/{e['id']}", headers=h).json()
        assert isinstance(d["checks"], list)


def test_filters(client, admin_headers):
    h, base = admin_headers, "/api/transactions?start=2026-10-25&end=2026-11-13&page_size=200"
    for q, field, value in (("&channel=Mobile App", "channel", "Mobile App"), ("&status=Declined", "status", "Declined"),
                            ("&merchant_id=MER-1741", "merchant_id", "MER-1741"),
                            ("&category=Food %26 Dining", "category", "Food & Dining")):
        items = client.get(base + q, headers=h).json()["items"]
        assert items and all(i[field] == value for i in items)
    items = client.get("/api/merchants?category=Food %26 Dining", headers=h).json()["items"]
    assert items and all(i["category"] == "Food & Dining" for i in items)
    eps = client.get("/api/anomalies?criticality=CRITICAL", headers=h).json()["items"]
    assert all(e["criticality"] == "CRITICAL" for e in eps)


@pytest.mark.parametrize("path", ["/api/transactions?page_size=500", "/api/transactions?merchant_id=1;DROP",
                                  "/api/overview?start=2026-11-10&end=2026-11-01", "/api/anomalies/not-an-id",
                                  "/api/transactions?status=Hacked"])
def test_input_validation(client, admin_headers, path):
    assert client.get(path, headers=admin_headers).status_code in (404, 422)


def test_navigation_chain(client, admin_headers):
    h = admin_headers
    ep = client.get("/api/overview", headers=h).json()["priority"][0]
    m = client.get(f"/api/merchants/{ep['merchant_id']}", headers=h).json()
    assert any(x["id"] == ep["id"] for x in m["episodes"]) and m["daily"]
    tx = client.get(f"/api/transactions?merchant_id={ep['merchant_id']}&start={ep['start_date']}&end={ep['end_date']}",
                    headers=h).json()
    assert all(t["merchant_id"] == ep["merchant_id"] for t in tx["items"])


def test_no_card_data_and_no_forbidden_wording(client, admin_headers):
    h = admin_headers
    paths = ["/api/meta", "/api/overview", "/api/merchants", "/api/transactions?page_size=200",
             "/api/anomalies?start=2026-09-01&end=2026-11-13&page_size=200", "/api/merchants/MER-1741",
             "/api/incidents", "/api/queue?page_size=200", "/api/rules?page_size=200"]
    paths += [f"/api/queue/{i['id']}" for i in client.get("/api/queue?page_size=200", headers=h).json()["items"]]
    paths += [f"/api/anomalies/{e['id']}" for e in client.get(
        "/api/anomalies?start=2026-09-01&end=2026-11-13&page_size=200", headers=h).json()["items"]]
    for p in paths:
        text = client.get(p, headers=h).text.lower()
        assert not [w for w in BANNED if w in text], p


def test_submission_equals_engine_output(client, admin_headers):
    r = client.get("/api/admin/submission", headers=admin_headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    from io import StringIO
    platform = pd.read_csv(StringIO(r.text))
    engine = pd.read_csv(get_settings().ai_engine_dir / "y_pred_anomalies.csv")
    assert list(platform.columns) == ["merchant_id", "date", "is_anomaly", "anomaly_score"]
    assert platform[["merchant_id", "date", "is_anomaly"]].equals(engine[["merchant_id", "date", "is_anomaly"]])
    assert (platform["anomaly_score"] - engine["anomaly_score"]).abs().max() < 1e-4


def test_pipeline_run_recorded_and_serialized(client, admin_headers):
    runs = client.get("/api/admin/runs", headers=admin_headers).json()
    # round-3 cleaning (27 Nov): near duplicates merged, zero / missing amounts kept -> 8,723 test rows
    assert runs[0]["status"] == "success" and runs[0]["n_transactions"] == 8723 and runs[0]["n_merchant_days"] == 711


@pytest.mark.parametrize("path", ["/api/overview", "/api/merchants", "/api/anomalies", "/api/transactions",
                                  "/api/merchants/MER-1741", "/api/meta"])
def test_performance_under_one_second(client, admin_headers, path):
    t = time.perf_counter()
    assert client.get(path, headers=admin_headers).status_code == 200
    assert time.perf_counter() - t < 1.0


def test_predictions_match_the_711_rows_of_the_submission(client, admin_headers):
    h = admin_headers
    p = client.get("/api/predictions?page_size=200", headers=h).json()
    tpl = pd.read_csv(get_settings().raw_dir / "y_pred_template.csv")
    engine = pd.read_csv(get_settings().ai_engine_dir / "y_pred_anomalies.csv")
    assert p["merchant_days"] == len(tpl) == 711
    assert p["anomalous_days"] == int(engine["is_anomaly"].sum()) == 61
    assert p["transactions"] == client.get("/api/overview", headers=h).json()["kpis"]["transactions"]
    flagged = client.get("/api/predictions?only_anomalies=true&page_size=200", headers=h).json()
    assert flagged["total"] == 61 and all(r["is_anomaly"] for r in flagged["items"])
    o = client.get("/api/overview", headers=h).json()["anomalies"]
    assert o["merchant_days"] == 711 and o["anomalous_days"] == 61


def test_history_is_never_shown(client, admin_headers):
    h, first = admin_headers, "2026-10-25"
    meta = client.get("/api/meta", headers=h).json()
    assert meta["date_min"] == first == meta["monitoring_start"]
    tx = client.get("/api/transactions?start=2026-09-01&end=2026-11-13&page_size=200", headers=h).json()
    assert tx["period"]["start"] == first and tx["total"] == 8723
    september = client.get("/api/transactions?start=2026-09-01&end=2026-09-30", headers=h).json()["items"]
    assert all(t["ts"] >= first for t in september)
    eps = client.get("/api/anomalies?start=2026-09-01&page_size=200", headers=h).json()["items"]
    assert eps and all(e["start_date"] >= first for e in eps)
    crossing = next(e for e in eps if e["merchant_id"] == "MER-8410" and e["start_date"] == first)  # 24 -> 29 Oct
    assert crossing["start_date"] == first and crossing["n_days"] == 5
    d = client.get(f"/api/anomalies/{eps[0]['id']}", headers=h).json()
    assert all(x["date"] >= first for x in d["context"] + d["days"])
    m = client.get("/api/merchants/MER-1741?start=2026-09-01", headers=h).json()
    assert m["merchant"]["first_date"] >= first and all(x["date"] >= first for x in m["daily"])
    assert all(e["start_date"] >= first for e in m["episodes"])
    assert client.get("/api/predictions/history", headers=h).status_code in (404, 422)
    row = client.get("/api/predictions?merchant_id=MER-1741&page_size=1", headers=h).json()["items"][0]
    assert row["date"] >= first and {"expected", "usual_rejection_rate", "usual_median_amount"} <= set(row)