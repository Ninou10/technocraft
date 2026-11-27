"""Whole-platform language: the Accept-Language header switches labels, explanations, incidents, reports and errors."""
import re

from sqlalchemy import select

from app import i18n
from app.db import SessionLocal
from app.models import Episode, MerchantDay

FR = {"Accept-Language": "fr"}
ENGLISH_LEFT = re.compile(r"\b(usually|instead|Also|would|compared|declined|cancelled|refunded|problems|concentrated|"
                          r"typical|hours|normal days|payments|at all|of|at|on|for|merchants?|vs)\b")


def test_every_engine_explanation_translates_fully(app):
    with SessionLocal() as db:
        rows = db.execute(select(MerchantDay.explanation, MerchantDay.contributing_factors)
                          .where(MerchantDay.explanation != "")).all()
        rows += db.execute(select(Episode.explanation, Episode.contributing_factors)).all()
    assert len(rows) > 50
    for expl, facts in rows:
        for out in (i18n.explanation(expl, "fr"), i18n.factor(facts, "fr")):
            assert not ENGLISH_LEFT.search(out), out
        assert i18n.explanation(expl, "en") == expl


def test_french_platform_responses(client, admin_headers):
    fr = {**admin_headers, **FR}
    meta = client.get("/api/meta", headers=fr).json()
    assert meta["anomaly_types"]["INTERRUPTION"] == "Interruption d'activité"
    ep = client.get("/api/anomalies", headers=fr).json()["items"][0]
    d = client.get(f"/api/anomalies/{ep['id']}", headers=fr).json()
    assert " chez MER-" in d["explanation"] and "Une journée comme celle-ci" in d["explanation"]
    assert d["indicators"][1]["label"] == "Taux de refus"
    en = client.get(f"/api/anomalies/{ep['id']}", headers=admin_headers).json()
    assert en["explanation"].startswith(en["type_label"]) and " at MER-" in en["explanation"]
    inc = client.get("/api/incidents", headers=fr).json()["items"][0]
    assert inc["title"].startswith("Refus sur") and inc["owner"] == "Opérations techniques"
    assert client.get("/api/predictions?only_anomalies=true", headers=fr).json()["items"][0]["type_label"] in i18n.TYPES["fr"].values()


def test_errors_follow_the_language_and_do_not_leak(client, admin_headers):
    assert client.get("/api/reports", headers=FR).json()["detail"] == "Non authentifié"
    assert client.get("/api/reports").json()["detail"] == "Not authenticated"
    r = client.get("/api/merchants/MER-99999999", headers={**admin_headers, **FR})
    assert r.status_code == 404 and r.json()["detail"] == "Commerçant introuvable"
    r = client.post("/api/auth/login", headers=FR, json={"username": "nobody", "password": "wrong-password-1"})
    assert r.json()["detail"] == "Nom d'utilisateur ou mot de passe incorrect"


def test_report_uses_platform_language(client, admin_headers):
    rid = client.post("/api/reports", headers={**admin_headers, **FR}, json={"kind": "period"}).json()["id"]
    rep = client.get(f"/api/reports/{rid}", headers=admin_headers).json()
    assert rep["lang"] == "fr" and rep["title"].startswith("Rapport")
    iso = rep["isolated"][0]["merchants"][0]["explanation"]
    assert " chez MER-" in iso and not ENGLISH_LEFT.search(iso)