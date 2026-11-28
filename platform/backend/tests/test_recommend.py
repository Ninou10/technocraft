"""Next best action (E3): pure-logic tests, no data file needed."""
from app import recommend as rec


def day(d, anomaly=False, tx=20, exp=20.0, dec=0.03, ref=0.03, holiday=False, source="own_history"):
    return {"date": d, "is_anomaly": anomaly, "tx_count": tx, "expected_count": exp, "declined_rate": dec,
            "ref_declined_rate": ref, "is_holiday": holiday, "reference_source": source}


def network(members=29):
    ids = [f"MER-{1000 + i}" for i in range(members)]
    item = {"id": "INC-2026-11-05-ECOM", "start_date": "2026-11-05", "end_date": "2026-11-05", "merchants": members,
            "days": members, "anomaly_type": "CHANNEL_OUTAGE", "criticality": "CRITICAL", "severity": 100.0,
            "impact_dzd": 678_000.0, "root_cause": "43% of E-commerce payments declined vs 3% usually",
            "merchant_ids": ids, "network_channel": "ecom"}
    return item, ids


def test_network_incident_is_one_satim_ticket_not_n_calls():
    item, ids = network()
    days = {m: [day("2026-11-05", anomaly=True, dec=0.4)] for m in ids}
    r = rec.recommend(item, days_by_merchant=days, data_end="2026-11-05")
    assert r["kind"] == "network" and r["action_id"] == "A01" and r["owner"] == "satim_ops"
    assert "E-commerce" in r["action"] and any("one ticket instead of 29 calls" in x for x in r["reasons"])
    assert r["level"] == "CRITICAL" and r["ack_minutes"] == 15 and r["act_minutes"] <= 60
    assert r["status"] == "OPEN"
    assert r["dzd_per_hour"] == round(678_000 / 24)


def test_network_recovery_needs_80_percent_of_members():
    item, ids = network(10)
    after = ["2026-11-06", "2026-11-07"]
    days = {m: [day("2026-11-05", anomaly=True, dec=0.4)] + [day(d) for d in after] for m in ids[:8]}
    days.update({m: [day("2026-11-05", anomaly=True, dec=0.4)] + [day(d, dec=0.4) for d in after] for m in ids[8:]})
    assert rec.recommend(item, days_by_merchant=days, data_end="2026-11-07")["status"] == "RESOLVED"
    days.update({m: [day("2026-11-05", anomaly=True)] + [day(d, dec=0.4) for d in after] for m in ids[6:8]})
    assert rec.recommend(item, days_by_merchant=days, data_end="2026-11-07")["status"] == "STILL_FAILING"


def merchant_item(typ="INTERRUPTION", crit="HIGH", start="2026-11-01", end="2026-11-03", impact=50_000.0):
    return {"id": "MER-7175-E2", "start_date": start, "end_date": end, "merchants": 1, "days": 3,
            "anomaly_type": typ, "criticality": crit, "severity": 70.0, "impact_dzd": impact, "root_cause": "",
            "merchant_ids": ["MER-7175"]}


def test_recovery_statuses_for_a_drop():
    item = merchant_item()
    base = [day(d, anomaly=True, tx=0) for d in ("2026-11-01", "2026-11-02", "2026-11-03")]
    r = lambda extra, end: rec.recommend(item, days_by_merchant={"MER-7175": base + extra}, data_end=end)["status"]
    assert r([], "2026-11-03") == "OPEN"
    assert r([day("2026-11-04", tx=19)], "2026-11-04") == "RECOVERING"
    assert r([day("2026-11-04", tx=19), day("2026-11-05", tx=22)], "2026-11-05") == "RESOLVED"
    assert r([day("2026-11-04", tx=5)], "2026-11-04") == "STILL_FAILING"   # not flagged, but under 80% of usual


def test_ongoing_high_alert_means_phone_and_shorter_deadline():
    item = merchant_item(crit="HIGH")
    days = {"MER-7175": [day(d, anomaly=True, tx=0) for d in ("2026-11-01", "2026-11-02", "2026-11-03")]}
    r = rec.recommend(item, days_by_merchant=days, data_end="2026-11-03")
    assert r["contact"] == "phone" and r["act_minutes"] == 120
    assert any("No payments for 3 days" in x for x in r["reasons"])


def test_recurring_terminal_problem_steps_up_to_technician():
    r = rec.recommend(merchant_item(typ="DROP_VOLUME"), earlier_episodes=2, data_end="2026-11-10")
    assert r["action_id"] == "A13" and "technician" in r["action"]
    assert rec.recommend(merchant_item(typ="DROP_VOLUME"), earlier_episodes=1)["action_id"] == "A03"


def test_low_trust_alert_says_verify_first():
    days = {"MER-7175": [day("2026-11-01", anomaly=True, holiday=True, source="category_peers")]}
    r = rec.recommend(merchant_item(start="2026-11-01", end="2026-11-01"), days_by_merchant=days)
    assert r["verify_first"] and any("Verify first" in x for x in r["reasons"])


def test_low_level_goes_to_digest_without_deadline():
    r = rec.recommend(merchant_item(typ="UNUSUAL_HOURS", crit="LOW", impact=0.0))
    assert r["ack_minutes"] is None and r["act_minutes"] is None and r["contact"] == "digest"
    assert r["owner"] == "analyst"


def test_action_reuses_first_action_wording():
    from app.pipeline import FIRST_ACTION
    for typ, (_, _, en, _) in rec.PLAYBOOK.items():
        if typ in FIRST_ACTION and "{channel}" not in en:
            assert en == FIRST_ACTION[typ], typ


def test_rule_item_and_lifecycle_items():
    item = {"id": "RULE-CONTACTLESS-MER-1234-20261105", "start_date": "2026-11-05", "end_date": "2026-11-05",
            "merchants": 1, "days": 1, "anomaly_type": "CONTACTLESS_OVER_LIMIT", "criticality": "CRITICAL",
            "severity": 100.0, "impact_dzd": 1500.0, "root_cause": "1 contactless payment above 2,500 DZD",
            "merchant_ids": ["MER-1234"]}
    days = {"MER-1234": [day("2026-11-05"), day("2026-11-06"), day("2026-11-07")]}
    r = rec.recommend(item, days_by_merchant=days, data_end="2026-11-07", rule_dates={"MER-1234": {"2026-11-05"}})
    assert r["kind"] == "rule" and r["action_id"] == "A20" and r["status"] == "RESOLVED" and r["dzd_per_hour"] == 0
    life = {"id": "LIFE-MER-6434", "merchant_ids": ["MER-6434"]}
    churn = rec.recommend(life, lifecycle={"lifecycle": "CHURN_RISK", "lifecycle_status": "STOPPED",
                                           "lifecycle_detail": "no payment for 4 days"})
    assert churn["kind"] == "churn" and churn["owner"] == "merchant_relations" and churn["level"] == "HIGH"
    new = rec.recommend(life, lifecycle={"lifecycle": "NEW_MERCHANT_PROFILE", "lifecycle_status": "NEW",
                                         "lifecycle_detail": "new merchant: 5 days of activity"})
    assert new["kind"] == "onboarding" and new["level"] == "LOW"


def test_french_texts_and_no_forbidden_wording():
    item, ids = network(5)
    r = rec.recommend(item, lang="fr", days_by_merchant={m: [day("2026-11-05", anomaly=True)] for m in ids},
                      data_end="2026-11-05")
    assert r["action"].startswith("Opérations SATIM") and r["owner_label"] == "Opérations SATIM"
    assert "Priorité" in r["reasons"][0]
    for lang in ("en", "fr"):
        for typ in rec.PLAYBOOK:
            out = rec.recommend(merchant_item(typ=typ), lang=lang)
            text = " ".join([out["action"], out["message"], out["resolved_when"], out["escalation"], *out["reasons"]])
            assert not any(w in text.lower() for w in rec.FORBIDDEN)


def test_sort_open_first_resolved_last_life_after_queue():
    mk = lambda iid, kind, status, rank: {"item_id": iid, "kind": kind, "status": status, "rank": rank}
    items = [mk("a", "merchant", "RESOLVED", 1), mk("b", "merchant", "OPEN", 2), mk("c", "churn", "OPEN", None),
             mk("d", "network", "STILL_FAILING", 3)]
    assert [x["item_id"] for x in sorted(items, key=rec.sort_key)] == ["b", "d", "c", "a"]


# ---- API (synthetic rows, removed afterwards, so it runs with or without the official data) ----

def test_recommendations_api(app, client, admin_headers):
    from sqlalchemy import delete

    from app.db import SessionLocal
    from app.models import Incident, Merchant, MerchantDay

    ids = ["MER-99991", "MER-99992", "MER-99993"]
    dates = ["2030-01-01", "2030-01-02", "2030-01-03"]

    def md(m, d, anomaly):
        return MerchantDay(merchant_id=m, date=d, category="Retail", period="monitoring", tx_count=0 if anomaly else 20,
                           n_declined=0, n_cancelled=0, n_refunded=0, value_accepted=0.0, expected_count=20.0,
                           anomaly_score=0.99 if anomaly else 0.1, is_anomaly=anomaly, reference_source="own_history")

    with SessionLocal() as db:
        db.add_all([md(m, d, d == dates[0]) for m in ids for d in dates])
        db.add(Incident(id="INC-2030-01-01-POS", rank=1, start_date=dates[0], end_date=dates[0], merchants=3, days=3,
                        anomaly_type="CHANNEL_OUTAGE", criticality="CRITICAL", severity=100.0, impact_dzd=900_000.0,
                        root_cause="", merchant_ids=",".join(ids), period="monitoring"))
        db.add(Merchant(id="MER-99994", category="Retail", first_date=dates[0], last_date=dates[2],
                        lifecycle="CHURN_RISK", lifecycle_status="STOPPED", lifecycle_detail="no payment for 4 days"))
        db.commit()
    try:
        r = client.get("/api/recommendations/INC-2030-01-01-POS", headers=admin_headers)
        assert r.status_code == 200, r.text
        rec_ = r.json()
        assert rec_["kind"] == "network" and rec_["owner"] == "satim_ops" and rec_["status"] == "RESOLVED"
        assert "POS terminal" in rec_["action"]
        fr = client.get("/api/recommendations/INC-2030-01-01-POS", headers={**admin_headers, "Accept-Language": "fr"})
        assert fr.json()["action"].startswith("Opérations SATIM")
        lst = client.get("/api/recommendations", params={"start": dates[0], "end": dates[2], "merchant_id": ids[0]},
                         headers=admin_headers).json()
        assert [x["item_id"] for x in lst["items"]] == ["INC-2030-01-01-POS"]
        life = client.get("/api/recommendations/LIFE-MER-99994", headers=admin_headers).json()
        assert life["kind"] == "churn" and life["level"] == "HIGH"
        assert client.get("/api/recommendations/LIFE-MER-99991", headers=admin_headers).status_code == 404
        assert client.get("/api/recommendations/bad-id", headers=admin_headers).status_code == 422
        assert client.get("/api/recommendations/INC-2030-01-01-POS").status_code == 401
    finally:
        with SessionLocal() as db:
            db.execute(delete(MerchantDay).where(MerchantDay.merchant_id.in_(ids)))
            db.execute(delete(Incident).where(Incident.id == "INC-2030-01-01-POS"))
            db.execute(delete(Merchant).where(Merchant.id == "MER-99994"))
            db.commit()


def test_contactless_days_become_one_card_per_merchant_and_one_network_decision():
    def rule_day(m, d):
        item = {"id": f"RULE-CONTACTLESS-{m}-{d.replace('-', '')}", "start_date": d, "end_date": d, "merchants": 1,
                "days": 1, "anomaly_type": "CONTACTLESS_OVER_LIMIT", "criticality": "CRITICAL", "severity": 100.0,
                "impact_dzd": 900.0, "root_cause": "1 contactless payment above 2,500 DZD", "merchant_ids": [m]}
        return rec.recommend(item, days_by_merchant={m: [day(d)]}, data_end="2026-11-13", rank=2)
    outage = rec.recommend(merchant_item(), data_end="2026-11-03", rank=40)
    recs = [rule_day(m, d) for m in ("MER-1", "MER-2") for d in ("2026-11-05", "2026-11-06", "2026-11-07")] + [outage]
    assert all(r["contact"] == "daily_list" and r["ack_minutes"] is None for r in recs[:6])   # not a 15-min call
    out = rec.group_rule_items(recs, {"CONTACTLESS": {"share": 0.78, "payments": 1914, "merchants": 35}})
    ids = [r["item_id"] for r in out]
    assert ids.count("RULE-CONTACTLESS-MER-1") == 1 and "NET-CONTACTLESS" in ids and len(out) == 4
    card = next(r for r in out if r["item_id"] == "RULE-CONTACTLESS-MER-1")
    assert len(card["covers"]) == 3 and card["start_date"] == "2026-11-05" and card["contact"] == "digest"
    assert any("Fired on 3 days" in x for x in card["reasons"]) and any("NET-CONTACTLESS" in x for x in card["reasons"])
    net = next(r for r in out if r["item_id"] == "NET-CONTACTLESS")
    assert net["owner"] == "satim_ops" and "78%" in net["action"] and net["covers"] == ["RULE-CONTACTLESS-MER-1",
                                                                                      "RULE-CONTACTLESS-MER-2"]
    assert [r["item_id"] for r in sorted(out, key=rec.sort_key)][0] == "MER-7175-E2"   # the real outage comes first
    assert rec.canonical_id("RULE-CONTACTLESS-MER-1-20261106") == "RULE-CONTACTLESS-MER-1"
    assert rec.canonical_id("MER-7175-E2") == "MER-7175-E2"
    fr = rec.group_rule_items([rule_day("MER-1", "2026-11-05")], {"CONTACTLESS": {"share": 0.78, "merchants": 35}}, "fr")
    assert any(r["item_id"] == "NET-CONTACTLESS" and r["action"].startswith("SATIM :") for r in fr)


def test_rule_card_api(app, client, admin_headers):
    from sqlalchemy import delete

    from app.db import SessionLocal
    from app.models import Incident, MerchantDay, NetworkFinding

    days = ["2030-02-01", "2030-02-02"]
    with SessionLocal() as db:
        db.add_all([MerchantDay(merchant_id="MER-99995", date=d, category="Retail", period="monitoring", tx_count=20,
                                n_declined=0, n_cancelled=0, n_refunded=0, value_accepted=0.0, expected_count=20.0,
                                anomaly_score=0.1, is_anomaly=False, reference_source="own_history") for d in days])
        db.add_all([Incident(id=f"RULE-CONTACTLESS-MER-99995-{d.replace('-', '')}", rank=900 + n, start_date=d,
                             end_date=d, merchants=1, days=1, anomaly_type="CONTACTLESS_OVER_LIMIT",
                             criticality="CRITICAL", severity=100.0, impact_dzd=500.0, root_cause="",
                             merchant_ids="MER-99995", period="monitoring") for n, d in enumerate(days)])
        db.add(NetworkFinding(rule="CONTACTLESS_CAP", share=0.78, payments=1914, merchants=35, text=""))
        db.commit()
    try:
        r = client.get("/api/recommendations/RULE-CONTACTLESS-MER-99995-20300202", headers=admin_headers)
        assert r.status_code == 200, r.text
        assert r.json()["item_id"] == "RULE-CONTACTLESS-MER-99995" and len(r.json()["covers"]) == 2
        net = client.get("/api/recommendations/NET-CONTACTLESS", headers=admin_headers)
        assert net.status_code == 200 and "RULE-CONTACTLESS-MER-99995" in net.json()["covers"]
        lst = client.get("/api/recommendations", params={"start": days[0], "end": days[1], "merchant_id": "MER-99995"},
                         headers=admin_headers).json()
        assert [x["item_id"] for x in lst["items"]] == ["NET-CONTACTLESS", "RULE-CONTACTLESS-MER-99995"]  # decision first
    finally:
        with SessionLocal() as db:
            db.execute(delete(MerchantDay).where(MerchantDay.merchant_id == "MER-99995"))
            db.execute(delete(Incident).where(Incident.id.like("RULE-CONTACTLESS-MER-99995-%")))
            db.execute(delete(NetworkFinding).where(NetworkFinding.rule == "CONTACTLESS_CAP", NetworkFinding.payments == 1914,
                                                    NetworkFinding.text == ""))
            db.commit()


def test_cards_carry_the_stored_numbers_of_the_worst_day():
    days = {"MER-7175": [dict(day("2026-11-01", anomaly=True, tx=4, exp=42.0), category="Grocery"),
                         dict(day("2026-11-02", anomaly=True, tx=0, exp=40.0), category="Grocery")]}
    r = rec.recommend(merchant_item(start="2026-11-01", end="2026-11-02"), days_by_merchant=days, data_end="2026-11-02")
    assert r["reasons"][1] == "On 2026-11-02, MER-7175 (Grocery) took 0 payments vs about 40 usually (0% of its usual level)."
    assert "MER-7175 (Grocery)" in r["message"] and "took 0 payments" in r["message"]
    dec = {"MER-1": [dict(day("2026-11-05", anomaly=True, tx=40, dec=0.375, ref=0.03), n_declined=15, category="Retail")]}
    item = dict(merchant_item(typ="SPIKE_DECLINED", start="2026-11-05", end="2026-11-05"), merchant_ids=["MER-1"])
    assert "38% of its payments rejected vs 3% usually (15 of 40 payments)" in rec.recommend(item, days_by_merchant=dec)["reasons"][1]
    fr = rec.recommend(item, days_by_merchant=dec, lang="fr")["reasons"][1]
    assert fr.startswith("Le 2026-11-05, 38 % des paiements de MER-1 (Retail) ont été refusés")
    net, ids = network(12)
    r = rec.recommend(net, days_by_merchant={m: [day("2026-11-05", anomaly=True)] for m in ids})
    assert any(x.startswith("Merchants concerned: MER-1000, MER-1001") and x.endswith("and 4 more.") for x in r["reasons"])
    assert rec.evidence("DROP_VOLUME", "MER-9", [], "en") == ""                      # no stored numbers -> no line


def test_card_wording_polish():
    one = {"MER-8410": [dict(day("2026-11-01", anomaly=True, tx=1, exp=30.0), category="Retail")]}
    item = dict(merchant_item(typ="DROP_VOLUME", start="2026-11-01", end="2026-11-01"), merchant_ids=["MER-8410"])
    assert "took 1 payment vs" in rec.recommend(item, days_by_merchant=one)["reasons"][1]
    assert "a reçu 1 paiement contre" in rec.recommend(item, days_by_merchant=one, lang="fr")["reasons"][1]
    big = rec.recommend(merchant_item(impact=2_000_000.0), data_end="2026-11-10")
    assert any("27 800 DZD" in x for x in big["reasons"])        # same thousands format as the engine (76 372 DZD)
