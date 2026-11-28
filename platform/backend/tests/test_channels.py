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
