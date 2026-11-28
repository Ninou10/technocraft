"""Look ahead (E1): forecast logic on synthetic data (no data file needed) + the API."""
import numpy as np
import pandas as pd
import pytest

from app import forecast as fc

WEEK = np.array([1.25, 0.95, 0.9, 0.9, 0.95, 1.05, 1.0])   # Monday..Sunday


def synthetic(days=70, merchants=12, seed=1, outage=None):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2026-09-01", periods=days)
    rows = []
    for k in range(merchants):
        level = 8 + 2 * k
        for d in dates:
            lam = level * WEEK[d.weekday()]
            n = int(rng.poisson(lam))
            anomaly = False
            if outage and k == 0 and d >= dates[-outage]:
                n, anomaly = 0, True
            rows.append((f"MER-{1000 + k}", d.strftime("%Y-%m-%d"), "Retail" if k % 2 else "Grocery", n, n * 900.0,
                         anomaly, False))
    return pd.DataFrame(rows, columns=fc.COLUMNS)


def test_recovers_the_weekday_pattern_and_level():
    d = fc.prepare(synthetic(merchants=20))
    m = fc.fit(d, d["d"].max(), "tx_count")
    f = np.array([np.mean([m["factors"][(c, wd)] for c in ("Retail", "Grocery")]) for wd in range(7)])
    assert np.allclose(f, WEEK / WEEK.mean(), atol=0.06)
    level = m["levels"]["level"]["MER-1005"]
    assert abs(level / (18 * WEEK.mean()) - 1) < 0.12


def test_uses_no_future_data():
    raw = synthetic()
    d = fc.prepare(raw)
    origin = d["d"].min() + pd.Timedelta(days=40)
    before = fc.fit(d, origin, "tx_count")
    changed = raw.copy()
    changed.loc[pd.to_datetime(changed["date"]) > origin, "tx_count"] *= 10
    after = fc.fit(fc.prepare(changed), origin, "tx_count")
    pd.testing.assert_frame_equal(before["levels"], after["levels"])
    assert before["factors"] == after["factors"]


def test_outage_days_do_not_drag_the_forecast_down():
    with_outage = fc.prepare(synthetic(outage=5))
    clean = fc.prepare(synthetic())
    o = clean["d"].max()
    a = fc.fit(with_outage, o, "tx_count")["levels"]["level"]["MER-1000"]
    b = fc.fit(clean, o, "tx_count")["levels"]["level"]["MER-1000"]
    assert abs(a / b - 1) < 0.15                      # the 5 zero days (anomalies) are left out


def test_backtest_beats_naive_baselines_and_ranges_are_honest():
    out = fc.look_ahead(synthetic(days=84, merchants=16), "tx_count")
    b = out["backtest"]
    for lvl in ("merchant", "network"):
        assert b[lvl]["forecast"] < b[lvl]["same_weekday_last_week"]
        assert b[lvl]["forecast"] < b[lvl]["last_7_days_average"]
    assert 0.65 <= b["coverage_80"]["merchant"] <= 0.95
    assert len(out["network"]["forecast"]) == fc.HORIZON
    assert all(x["lo"] <= x["forecast"] <= x["hi"] for x in out["network"]["forecast"])


def test_holiday_factor_and_short_history_and_targets():
    raw = synthetic(days=70)
    hol = "2026-10-15"
    raw.loc[raw["date"] == hol, "tx_count"] = (raw.loc[raw["date"] == hol, "tx_count"] * 0.6).round()
    out = fc.look_ahead(raw, "tx_count", holidays={hol, "2026-11-11"})
    assert 0.45 <= out["method"]["holiday_factor"] <= 0.8 and out["method"]["holiday_days_measured"] == 1
    assert any(n["kind"] == "holiday" and n["date"] == "2026-11-11" for n in out["notable_days"])
    young = pd.concat([raw, synthetic(days=5, merchants=1, seed=9).assign(merchant_id="MER-9999",
                       date=lambda x: pd.to_datetime(x["date"]).add(pd.Timedelta(days=65)).dt.strftime("%Y-%m-%d"))])
    out = fc.look_ahead(young, "value_accepted")
    m = next(x for x in out["merchants"] if x["merchant_id"] == "MER-9999")
    assert m["short_history"]
    with pytest.raises(ValueError):
        fc.look_ahead(raw, "bad_target")


def test_forecast_api(app, client, admin_headers):
    r = client.get("/api/forecast", headers=admin_headers)
    if r.status_code == 503:
        pytest.skip("no data loaded on this machine")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["network"]["forecast"]) == 7 and body["backtest"]["origins"] > 0
    assert client.get("/api/forecast", params={"target": "nope"}, headers=admin_headers).status_code == 422
    assert client.get("/api/forecast").status_code == 401
