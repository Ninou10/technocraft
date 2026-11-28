"""FR-13 incidents (grouped anomalies) and FR-14 bank reports."""
import io
import json

import openpyxl
import pandas as pd

from app.incidents import find_incidents

BANNED = ["fraud", "fraude", "suspicious", "masked_pan", "card_token", "card_bin"]


def test_nov5_ecommerce_is_one_incident(client, admin_headers):
    r = client.get("/api/incidents", headers=admin_headers).json()
    items = r["items"]
    assert items and items[0]["kind"] == "channel" and items[0]["channel_key"] == "ecom" and items[0]["mode"] == "declines"
    top = items[0]
    assert top["start"] == "2026-11-05" and top["n_merchants"] >= 10 and top["owner"] == "Technical operations"
    assert top["evidence"]["chance"] < 1e-6
    assert sum(i["kind"] == "channel" and i["start"] == "2026-11-05" for i in items) == 1


def test_every_anomaly_in_exactly_one_incident(client, admin_headers):
    pred = client.get("/api/predictions", headers=admin_headers).json()
    items = client.get("/api/incidents", headers=admin_headers).json()["items"]
    assert sum(i["n_merchant_days"] for i in items) == pred["anomalous_days"] == 61  # round-3 engine
    keys = [(m, d) for i in items for m in i["merchant_ids"] for d in i["dates"] if i["n_merchants"] == 1]
    assert len(keys) == len(set(keys))


def test_incident_detail_has_timeline_and_near_misses(client, admin_headers):
    top = client.get("/api/incidents", headers=admin_headers).json()["items"][0]
    d = client.get(f"/api/incidents/{top['id']}", headers=admin_headers).json()
    tl = d["timeline"]
    assert tl["days"][0]["rejection_rate"] > 5 * tl["usual"]["rejection_rate"]
    assert len(d["merchants"]) == top["n_merchants"]
    assert all(n["merchant_id"] not in {m["merchant_id"] for m in d["merchants"]} for n in d["near_misses"])
    assert client.get("/api/incidents/INC-20261105-CHA-nothing", headers=admin_headers).status_code == 404
    assert client.get("/api/incidents/drop table", headers=admin_headers).status_code == 422


def test_chance_coincidences_are_not_grouped():
    rows = [{"id": i, "merchant_id": f"M{i}", "date": "2026-01-01", "category": "A", "is_anomaly": i < 3,
             "anomaly_type": "DROP_VOLUME", "criticality": "MEDIUM", "anomaly_score": 0.96, "impact_dzd": 100.0,
             "episode_id": "", "explanation": "x", "failing_channel": "pos" if i < 3 else "", "failing_mode": "volume" if i < 3 else "",
             "channel_evidence": 2.1 if i < 3 else 0.0, "channels_used": "pos,ecom", "tx_count": 10} for i in range(12)]
    res = find_incidents(pd.DataFrame(rows))
    assert all(not i["grouped"] for i in res["incidents"]) and len(res["incidents"]) == 3


def test_period_report_snapshot_and_exports(client, admin_headers):
    r = client.post("/api/reports", headers=admin_headers, json={"kind": "period"})
    assert r.status_code == 201
    rid = r.json()["id"]
    rep = client.get(f"/api/reports/{rid}", headers=admin_headers).json()
    assert rep["summary"] and rep["key_figures"]["merchant_days"] == 711 and rep["incidents"] and rep["method"]
    text = json.dumps(rep).lower()
    assert not any(b in text for b in BANNED)
    assert rep["incidents"][0]["text"]["pattern"].startswith("Shared factor")
    x = client.get(f"/api/reports/{rid}/excel", headers=admin_headers)
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert x.status_code == 200 and wb.sheetnames == ["Key figures", "Incidents", "Merchants"]
    assert any(i["id"] == rid for i in client.get("/api/reports", headers=admin_headers).json())


def test_incident_report_and_permissions(client, admin_headers, analyst):
    from tests.conftest import login
    top = client.get("/api/incidents", headers=admin_headers).json()["items"][0]
    ah = login(client, *analyst)
    r = client.post("/api/reports", headers=ah, json={"kind": "incident", "incident_id": top["id"]})
    assert r.status_code == 201
    assert client.post("/api/reports", headers=ah, json={"kind": "incident"}).status_code == 422
    assert client.post("/api/reports", headers=ah, json={"kind": "other"}).status_code == 422
    assert client.post(f"/api/reports/{r.json()['id']}/delete", headers=ah).status_code == 403
    assert client.post(f"/api/reports/{r.json()['id']}/delete", headers=admin_headers).status_code == 204
    assert client.get(f"/api/reports/{r.json()['id']}", headers=admin_headers).status_code == 404
    assert client.get("/api/reports").status_code == 401


def test_french_report_same_facts(client, admin_headers):
    ids = {lang: client.post("/api/reports", headers=admin_headers, json={"kind": "period", "lang": lang}).json()["id"]
           for lang in ("en", "fr")}
    en, fr = (client.get(f"/api/reports/{ids[k]}", headers=admin_headers).json() for k in ("en", "fr"))
    assert en["lang"] == "en" and fr["lang"] == "fr"
    assert en["key_figures"] == fr["key_figures"]
    assert [(i["id"], i["payments_at_risk"]) for i in en["incidents"] + en["isolated"]] == \
           [(i["id"], i["payments_at_risk"]) for i in fr["incidents"] + fr["isolated"]]
    assert fr["title"].startswith("Rapport") and fr["incidents"][0]["text"]["pattern"].startswith("Facteur commun")
    assert "Opérations techniques" == fr["incidents"][0]["owner"] and "nov." in fr["summary"][0]
    text = json.dumps(fr, ensure_ascii=False).lower()
    assert not any(b in text for b in BANNED + ["suspect", "frauduleu", "blanchiment"])
    x = client.get(f"/api/reports/{ids['fr']}/excel", headers=admin_headers)
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Chiffres clés", "Incidents", "Commerçants"] and wb["Incidents"]["L1"].value == "premiere_action"
    lst = {r["id"]: r["lang"] for r in client.get("/api/reports", headers=admin_headers).json()}
    assert lst[ids["fr"]] == "fr" and lst[ids["en"]] == "en"
    assert client.post("/api/reports", headers=admin_headers, json={"kind": "period", "lang": "de"}).status_code == 422
