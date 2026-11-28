"""Look ahead (spec E1): 7-day activity forecast per merchant, per category and network-wide, with calibrated ranges
and a rolling backtest against simple baselines.

Why this design (the data is short: 74 days, ~12 payments per merchant-day):
- Almost nothing is fitted, so there is nothing to overfit. Forecast = merchant's usual level x weekday factor
  (x holiday factor on a public holiday).
    * usual level   = mean of the merchant's last LEVEL_DAYS normal days, de-seasonalised (anomalous days and
                      public holidays are left out, so an outage does not drag the forecast down);
    * weekday factor = shared by all merchants of the same category, shrunk towards the network-wide factor
                      (each merchant has only ~8 Mondays; a category has ~40);
    * holiday factor = measured on past holidays (one in this data), else an assumed 0.75 (the engine's
                      QUIET_NETWORK_FACTOR), and said so.
  One number per merchant plus a few shared factors: the same "usual level" logic the detection uses.
- Ranges are calibrated, not assumed: the 80% range comes from the forecast errors of the backtest (standardised
  residual quantiles); coverage is measured on origins that were NOT used to set the range.
- The backtest forecasts 7 days ahead from every possible origin (rolling origin, past data only) and compares with
  two baselines anyone would try first: "same weekday last week" and "average of the last 7 days". If a baseline
  wins, the numbers say so.
Reads the stored merchant-days only (history is used as the reference, like the detection); writes nothing.
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

HORIZON = 7
LEVEL_DAYS = 28          # merchant level: last 4 weeks
FACTOR_DAYS = 56         # weekday factors: last 8 weeks
MIN_LEVEL_DAYS = 7       # fewer normal days -> forecast flagged "short history"
MIN_ANY_DAYS = 3         # fewer -> no forecast for that merchant
MIN_HISTORY = 28         # first backtest origin: 4 weeks of data
SHRINK = 20.0            # category weekday factor pulled to the network one, like 20 extra observations
COVERAGE = 0.80
NOTABLE_DAY = 0.12       # a day ahead >= 12% above / below the week's average is shown as a peak / quiet day
ASSUMED_HOLIDAY = 0.75   # engine QUIET_NETWORK_FACTOR, used only when no past holiday can be measured
TARGETS = ("tx_count", "value_accepted")
COLUMNS = ["merchant_id", "date", "category", "tx_count", "value_accepted", "is_anomaly", "is_holiday"]


def prepare(df: pd.DataFrame, holidays: set[str] | None = None) -> pd.DataFrame:
    """Stored merchant-days -> working frame (one row per merchant per day, days without payments included)."""
    d = df[COLUMNS].copy()
    d["d"] = pd.to_datetime(d["date"])
    d["wd"] = d["d"].dt.weekday
    d["is_anomaly"] = d["is_anomaly"].astype(bool)
    d["is_holiday"] = d["is_holiday"].astype(bool) | d["date"].isin(holidays or set())
    d["tx_count"] = d["tx_count"].astype(float)
    d["value_accepted"] = d["value_accepted"].astype(float).fillna(0.0)
    return d.sort_values(["merchant_id", "d"]).reset_index(drop=True)


def _scale(target: str, f):
    """Residual scale: counts behave like Poisson (spread ~ sqrt(level)), amounts like a share of the level."""
    f = np.asarray(f, dtype=float)
    return np.sqrt(np.maximum(f, 1.0)) if target == "tx_count" else np.maximum(f, 1.0)


def fit(d: pd.DataFrame, origin: pd.Timestamp, target: str) -> dict:
    """Levels and factors from the data up to `origin` (included) only."""
    past = d[d["d"] <= origin]
    normal = ~past["is_anomaly"] & ~past["is_holiday"]
    clean = past[target].where(normal)

    win = past["d"] > origin - pd.Timedelta(days=FACTOR_DAYS)
    w = past[win].assign(clean=clean[win])
    mean = w.groupby("merchant_id")["clean"].transform("mean")
    w = w.assign(r=(w["clean"] / mean).where(mean > 0))
    net = w.groupby("wd")["r"].mean().reindex(range(7)).fillna(1.0)
    net = net / net.mean()
    cat = w.groupby(["category", "wd"])["r"].agg(["mean", "count"])
    factors: dict[tuple[str, int], float] = {}
    for c in past["category"].unique():
        raw = []
        for wd in range(7):
            if (c, wd) in cat.index and cat.loc[(c, wd), "count"] > 0:
                m, n = cat.loc[(c, wd), "mean"], cat.loc[(c, wd), "count"]
                raw.append((n * m + SHRINK * net[wd]) / (n + SHRINK))
            else:
                raw.append(net[wd])
        raw = np.array(raw) / np.mean(raw)
        factors.update({(c, wd): float(raw[wd]) for wd in range(7)})

    f_past = np.array([factors.get((c, wd), 1.0) for c, wd in zip(past["category"], past["wd"])])
    lw = past["d"] > origin - pd.Timedelta(days=LEVEL_DAYS)
    des = (clean / f_past)[lw]
    grp = des.groupby(past.loc[lw, "merchant_id"])
    levels = pd.DataFrame({"level": grp.mean(), "n_days": grp.count()})

    hol = past[past["is_holiday"] & ~past["is_anomaly"]]
    holiday_factor, holiday_n = ASSUMED_HOLIDAY, 0
    if len(hol):
        exp = np.array([levels["level"].get(m, np.nan) * factors.get((c, wd), 1.0)
                        for m, c, wd in zip(hol["merchant_id"], hol["category"], hol["wd"])])
        ok = np.isfinite(exp) & (exp > 0)
        if ok.sum():
            holiday_factor = float(np.clip(hol[target].to_numpy()[ok].sum() / exp[ok].sum(), 0.2, 1.5))
            holiday_n = int(hol.loc[ok, "date"].nunique())
    cats = past.groupby("merchant_id")["category"].last()
    return {"origin": origin, "target": target, "factors": factors, "levels": levels, "categories": cats,
            "holiday_factor": holiday_factor, "holiday_days": holiday_n}


def predict(model: dict, dates: list[pd.Timestamp], holidays: set[str]) -> pd.DataFrame:
    """Forecast every merchant with a usable level on `dates`."""
    lv = model["levels"]
    lv = lv[lv["n_days"] >= MIN_ANY_DAYS]
    rows = []
    for m, r in lv.iterrows():
        c = model["categories"].get(m, "")
        for d in dates:
            f = r["level"] * model["factors"].get((c, d.weekday()), 1.0)
            hol = d.strftime("%Y-%m-%d") in holidays
            if hol:
                f *= model["holiday_factor"]
            rows.append((m, c, d, max(float(f), 0.0), hol, int(r["n_days"])))
    return pd.DataFrame(rows, columns=["merchant_id", "category", "d", "forecast", "holiday", "n_days"])


def backtest(d: pd.DataFrame, target: str, holidays: set[str]) -> dict:
    """Rolling origin: from every day with MIN_HISTORY days behind it, forecast the next HORIZON days.
    Scored on days that were not anomalies (the forecast is of normal activity, not of outages)."""
    first, last = d["d"].min(), d["d"].max()
    origins = pd.date_range(first + pd.Timedelta(days=MIN_HISTORY - 1), last - pd.Timedelta(days=1))
    actual = d.set_index(["merchant_id", "d"])
    parts = []
    for o in origins:
        model = fit(d, o, target)
        dates = [o + pd.Timedelta(days=h) for h in range(1, HORIZON + 1) if o + pd.Timedelta(days=h) <= last]
        p = predict(model, dates, holidays)
        if p.empty:
            continue
        past7 = d[(d["d"] > o - pd.Timedelta(days=7)) & (d["d"] <= o)].groupby("merchant_id")[target].mean()
        p["origin"] = o
        p["h"] = (p["d"] - o).dt.days
        key = list(zip(p["merchant_id"], p["d"]))
        p["actual"] = actual[target].reindex(key).to_numpy()
        p["anomaly"] = actual["is_anomaly"].reindex(key).fillna(False).to_numpy().astype(bool)
        p["same_weekday"] = actual[target].reindex(list(zip(p["merchant_id"], p["d"] - pd.Timedelta(days=7)))).to_numpy()
        p["last7_mean"] = p["merchant_id"].map(past7).to_numpy()
        parts.append(p)
    bt = pd.concat(parts, ignore_index=True)
    bt = bt[bt["actual"].notna() & ~bt["anomaly"]].copy()
    return {"rows": bt, "origins": [o for o in origins]}


def _wape(a, f) -> float | None:
    a, f = np.asarray(a, float), np.asarray(f, float)
    ok = np.isfinite(a) & np.isfinite(f)
    return float(np.abs(a[ok] - f[ok]).sum() / a[ok].sum()) if ok.sum() and a[ok].sum() > 0 else None


def calibrate(bt: pd.DataFrame, target: str) -> dict:
    """80% ranges from standardised residual quantiles. Set on the first half of the origins, coverage measured on
    the second half (never used to set them); the ranges used for the live forecast use every origin."""
    q = ((1 - COVERAGE) / 2, 1 - (1 - COVERAGE) / 2)
    origins = sorted(bt["origin"].unique())
    split = origins[len(origins) // 2] if origins else None

    def levels(frame: pd.DataFrame):
        net = frame.groupby(["origin", "d"])[["actual", "forecast"]].sum()
        z_m = (frame["actual"] - frame["forecast"]) / _scale(target, frame["forecast"])
        z_n = (net["actual"] - net["forecast"]) / _scale(target, net["forecast"])
        return z_m, z_n, net

    early, late = bt[bt["origin"] < split], bt[bt["origin"] >= split]
    zm_e, zn_e, _ = levels(early)
    qm, qn = zm_e.quantile(q).to_numpy(), zn_e.quantile(q).to_numpy()
    zm_l, zn_l, _ = levels(late)
    cov_m = float(((zm_l >= qm[0]) & (zm_l <= qm[1])).mean()) if len(zm_l) else None
    cov_n = float(((zn_l >= qn[0]) & (zn_l <= qn[1])).mean()) if len(zn_l) else None
    zm, zn, net = levels(bt)
    return {"merchant_q": zm.quantile(q).to_numpy().tolist(), "network_q": zn.quantile(q).to_numpy().tolist(),
            "coverage_merchant": cov_m, "coverage_network": cov_n, "net": net}


def evaluate(bt: pd.DataFrame, cal: dict) -> dict:
    """WAPE (sum of absolute errors / sum of actuals) of the forecast and of the two baselines, merchant and
    network level, on the same scored days."""
    both = bt[bt["same_weekday"].notna() & bt["last7_mean"].notna()]
    net = both.groupby(["origin", "d"])[["actual", "forecast", "same_weekday", "last7_mean"]].sum()
    res = {}
    for name, frame in (("merchant", both), ("network", net)):
        res[name] = {k: _wape(frame["actual"], frame[col]) for k, col in
                     (("forecast", "forecast"), ("same_weekday_last_week", "same_weekday"), ("last_7_days_average", "last7_mean"))}
    res["scored_days"] = int(len(both))
    res["origins"] = int(both["origin"].nunique())
    res["coverage_80"] = {"merchant": cal["coverage_merchant"], "network": cal["coverage_network"]}
    return res


def interval(target: str, f, q) -> tuple[np.ndarray, np.ndarray]:
    f = np.asarray(f, dtype=float)
    s = _scale(target, f)
    return np.maximum(f + q[0] * s, 0.0), np.maximum(f + q[1] * s, 0.0)


def look_ahead(df: pd.DataFrame, target: str = "tx_count", holidays: set[str] | None = None,
               merchant_id: str | None = None, show_from: str | None = None) -> dict:
    """Everything the Look ahead screen shows: next HORIZON days network-wide, per category and per merchant, with
    80% ranges, notable days, and the backtest that says how far to trust it."""
    if target not in TARGETS:
        raise ValueError(f"unknown target {target}")
    holidays = set(holidays or set())
    d = prepare(df, holidays)
    origin = d["d"].max()
    future = [origin + pd.Timedelta(days=h) for h in range(1, HORIZON + 1)]
    bt = backtest(d, target, holidays)
    cal = calibrate(bt["rows"], target)
    metrics = evaluate(bt["rows"], cal)
    model = fit(d, origin, target)
    p = predict(model, future, holidays)

    lo, hi = interval(target, p["forecast"], cal["merchant_q"])
    p["lo"], p["hi"] = lo, hi
    net = p.groupby("d").agg(forecast=("forecast", "sum"), holiday=("holiday", "max")).reset_index()
    net["lo"], net["hi"] = interval(target, net["forecast"], cal["network_q"])
    hist_from = pd.Timestamp(show_from) if show_from else origin - pd.Timedelta(days=27)
    hist = d[d["d"] >= max(hist_from, origin - pd.Timedelta(days=27))].groupby("d")[target].sum()

    last7 = d[d["d"] > origin - pd.Timedelta(days=7)].groupby("merchant_id")[target].sum()
    usual_week = model["levels"]["level"] * 7
    merchants = []
    for m, g in p.groupby("merchant_id"):
        nxt = float(g["forecast"].sum())
        usual = float(usual_week.get(m, np.nan))
        merchants.append({
            "merchant_id": m, "category": g["category"].iloc[0], "next_7_days": round(nxt, 1),
            "range": [round(float(interval(target, [nxt], cal["network_q"])[0][0]), 1),
                      round(float(interval(target, [nxt], cal["network_q"])[1][0]), 1)],
            "last_7_days": round(float(last7.get(m, 0.0)), 1),
            "usual_week": round(usual, 1) if np.isfinite(usual) else None,
            "change_vs_last_week": round((nxt - float(last7.get(m, 0.0))) / float(last7.get(m)) , 3)
            if last7.get(m, 0) else None,
            "short_history": bool(g["n_days"].iloc[0] < MIN_LEVEL_DAYS),
            "holiday_ahead": bool(g["holiday"].any()),
        })
    no_forecast = sorted(set(d["merchant_id"]) - set(p["merchant_id"]))
    cats = (p.groupby("category")["forecast"].sum().rename("next_7_days").to_frame()
            .join(d[d["d"] > origin - pd.Timedelta(days=7)].groupby("category")[target].sum().rename("last_7_days")))
    week_mean = net["forecast"].mean() if len(net) else 0
    notable = []
    for r in net.itertuples():
        dev = (r.forecast - week_mean) / week_mean if week_mean else 0
        if r.holiday:
            notable.append({"date": r.d.strftime("%Y-%m-%d"), "kind": "holiday", "change": round(float(dev), 3)})
        elif abs(dev) >= NOTABLE_DAY:
            notable.append({"date": r.d.strftime("%Y-%m-%d"), "kind": "peak" if dev > 0 else "quiet",
                            "change": round(float(dev), 3)})

    out = {
        "target": target, "origin": origin.strftime("%Y-%m-%d"), "horizon_days": HORIZON,
        "network": {
            "history": [{"date": k.strftime("%Y-%m-%d"), "actual": round(float(v), 1)} for k, v in hist.items()],
            "forecast": [{"date": r.d.strftime("%Y-%m-%d"), "forecast": round(float(r.forecast), 1),
                          "lo": round(float(r.lo), 1), "hi": round(float(r.hi), 1), "holiday": bool(r.holiday)}
                         for r in net.itertuples()],
        },
        "categories": [{"category": c, "next_7_days": round(float(r.next_7_days), 1),
                        "last_7_days": round(float(r.last_7_days), 1) if pd.notna(r.last_7_days) else None}
                       for c, r in cats.iterrows()],
        "merchants": sorted(merchants, key=lambda x: (x["change_vs_last_week"] is None, x["change_vs_last_week"] or 0)),
        "no_forecast": no_forecast,
        "notable_days": notable,
        "backtest": metrics,
        "method": {"level_days": LEVEL_DAYS, "factor_days": FACTOR_DAYS, "shrink": SHRINK,
                   "holiday_factor": round(model["holiday_factor"], 3), "holiday_days_measured": model["holiday_days"],
                   "coverage_target": COVERAGE, "min_history": MIN_HISTORY},
    }
    if merchant_id:
        g = p[p["merchant_id"] == merchant_id]
        mh = d[(d["merchant_id"] == merchant_id) & (d["d"] >= max(hist_from, origin - pd.Timedelta(days=27)))]
        out["merchant"] = {
            "merchant_id": merchant_id,
            "history": [{"date": r.d.strftime("%Y-%m-%d"), "actual": float(getattr(r, target)), "anomaly": bool(r.is_anomaly)}
                        for r in mh.itertuples()] if len(mh) else [],
            "forecast": [{"date": r.d.strftime("%Y-%m-%d"), "forecast": round(float(r.forecast), 1),
                          "lo": round(float(r.lo), 1), "hi": round(float(r.hi), 1), "holiday": bool(r.holiday)}
                         for r in g.itertuples()],
            "short_history": bool(len(g) and g["n_days"].iloc[0] < MIN_LEVEL_DAYS),
        }
    return out
