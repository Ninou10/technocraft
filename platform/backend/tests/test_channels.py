"""Payment channels radar: scale, holidays not flagged, categories, plain-language conclusions."""
from app import channels


def test_the_scale_puts_the_alert_level_at_0_9_and_never_reaches_1():
    assert channels.radius(0) == 0 and channels.radius(channels.ALERT) == 0.9
    r = [channels.radius(s) for s in (1, 2, 3.5, 6, 12, 50)]
    assert r == sorted(r) and all(x < 1 for x in r)


def test_a_day_when_every_channel_moves_together_is_not_unusual():
    usual = [0.4, 0.42, 0.38, 0.41, 0.39, 0.4, 0.43, 0.37]
    assert channels.rarity(channels.robust_z(0.4, usual)) < 1            # holiday: all channels down, same share
    assert channels.rarity(channels.robust_z(0.1, usual)) >= channels.ALERT  # one channel's share collapses


def test_radar_for_the_network_and_each_category(client, admin_headers):
    h = admin_headers
    r = client.get("/api/channels/radar?days=14", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["days"]) == 14 and d["alert_radius"] == 0.9 and d["insights"]
    keys = {s["channel"] for s in d["channels"]}
    assert {"ecom", "pos", "app", "nfc"} <= keys
    for s in d["channels"]:
        assert len(s["points"]) == 14 and all(0 <= p["radius"] < 1 for p in s["points"])
        assert all(p["unusual"] == (p["radius"] >= 0.9) for p in s["points"])
    holiday = [x["date"] for x in d["days"] if x["holiday"]]
    for s in d["channels"]:                                   # a public holiday moves every channel together
        assert all(p["radius"] < 0.9 for p in s["points"] if p["date"] in holiday)
    inc = [(s["channel"], p) for s in d["channels"] for p in s["points"] if p["incident"]]
    assert inc and all(p["radius"] >= 0.9 and p["unusual"] for _, p in inc)    # engine incidents are on the ring
    assert ("ecom", "2026-11-05") in {(c, p["date"]) for c, p in inc}
    assert any("INC-2026-11-05-ECOM" in i for i in d["insights"])
    cats = d["categories"]
    assert cats and all(c["merchants"] >= channels.MIN_MERCHANTS or c["key"] == "Other" for c in cats)
    one = client.get("/api/channels/radar", params={"days": 14, "category": cats[0]["key"]}, headers=h).json()
    assert one["scope"] == cats[0]["key"] and one["channels"]
    fr = client.get("/api/channels/radar?days=14", headers={**h, "Accept-Language": "fr"}).json()
    assert fr["insights"][0] != d["insights"][0]
    assert client.get("/api/channels/radar?category=nope", headers=h).status_code == 404
    assert client.get("/api/channels/radar").status_code == 401


def test_a_category_channel_shift_is_judged_against_its_own_day_to_day_variation():
    steady = [(30, 100)] * 20                                            # 30% every day: little natural variation
    assert channels.rarity(channels.shift_z(0.31, 0.30, 1000, steady)) < 1          # one point more: normal
    assert channels.rarity(channels.shift_z(0.45, 0.30, 1000, steady)) >= channels.ALERT  # 45% vs 30%: unusual
    noisy = [(10, 100), (50, 100)] * 10                                  # same 30% on average, swinging 10-50%
    assert channels.shift_z(0.45, 0.30, 1000, noisy) < channels.shift_z(0.45, 0.30, 1000, steady)
    assert channels.shift_z(0.5, 0.0, 1000, steady) == 0                 # no usual share: no judgement


def test_period_choice_shows_loaded_days_only(client, admin_headers):
    h = admin_headers
    loaded = client.get("/api/channels/radar?days=0", headers=h).json()["window"]
    assert loaded["shown"] == loaded["available"] >= 14            # whole period = every loaded day
    for d in (14, 21, 28):
        w = client.get(f"/api/channels/radar?days={d}", headers=h).json()
        assert w["window"]["shown"] == min(d, loaded["available"]) == len(w["days"])
        assert all(len(c["points"]) == len(w["days"]) for c in w["channels"])
        assert w["window"]["end"] == loaded["end"]                 # always ends on the last loaded day
    assert client.get("/api/channels/radar?days=3", headers=h).status_code == 422


def test_categories_by_channel(client, admin_headers):
    h = admin_headers
    d = client.get("/api/channels/categories?days=14", headers=h)
    assert d.status_code == 200, d.text
    d = d.json()
    cats = [c["key"] for c in d["categories"]]
    assert cats and d["channels"] and d["insights"] and d["window"]["shown"] == 14
    for c in d["channels"]:
        assert [p["category"] for p in c["points"]] == cats       # one point per category, same order
    for cat in cats:                                                # each category's channel shares add up to 100%
        assert abs(sum(p["share"] for c in d["channels"] for p in c["points"] if p["category"] == cat) - 1) < 0.002
    fr = client.get("/api/channels/categories?days=0", headers={**h, "Accept-Language": "fr"}).json()
    assert fr["window"]["shown"] == fr["window"]["available"] and fr["insights"][0] != d["insights"][0]
    assert client.get("/api/channels/categories").status_code == 401
