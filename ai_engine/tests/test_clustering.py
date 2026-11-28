"""Checks of the anomaly clustering model (clustering/). Run: python -m pytest tests/test_clustering.py  (or python tests/test_clustering.py)

Synthetic merchant-days, so the expected answer is known:
  - a channel outage at 6 merchants on one day must form ONE cluster sharing that channel;
  - unrelated single-merchant problems spread over the month must stay single (no cluster);
  - clustering never changes the input (is_anomaly / anomaly_score) and is deterministic.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clustering import cluster_anomalies  # noqa: E402

DATES = pd.date_range("2026-11-01", "2026-11-30").strftime("%Y-%m-%d").tolist()
MERCHANTS = [f"MER-{1000 + i}" for i in range(30)]
CATS = ["Food & Dining", "Retail & Apparel", "Electronics & Tech"]


def base_days() -> pd.DataFrame:
    rows = []
    for k, m in enumerate(MERCHANTS):
        for d in DATES:
            rows.append({"merchant_id": m, "date": d, "category": CATS[k % 3], "is_anomaly": False, "anomaly_type": "NORMAL",
                         "anomaly_score": 0.1, "episode_id": "", "impact_dzd": 0.0, "criticality": "", "failing_channel": "",
                         "failing_mode": "", "channels_used": "ecom,pos", "tx_count": 12, "expected_count": 12.0,
                         "declined_rate": 0.03, "ref_declined_rate": 0.03, "explanation": ""})
    return pd.DataFrame(rows)


def flag(df, merchant, day, typ, **kw):
    i = df.index[(df["merchant_id"] == merchant) & (df["date"] == day)][0]
    df.loc[i, ["is_anomaly", "anomaly_type", "anomaly_score", "criticality", "episode_id"]] = [
        True, typ, 0.9, "HIGH", f"{merchant}-{typ}-{day}"]
    for k, v in kw.items():
        df.loc[i, k] = v


def test_channel_outage_is_one_cluster():
    df = base_days()
    for m in MERCHANTS[:6]:
        flag(df, m, "2026-11-12", "CHANNEL_OUTAGE", failing_channel="ecom", failing_mode="declines",
             declined_rate=0.4, impact_dzd=5000.0)
    res = cluster_anomalies(df)
    assert res["summary"]["clusters"] == 1
    c = res["clusters"][0]
    assert c["n_merchants"] == 6 and c["family"] == "declines" and c["channel"] == "ecom"
    assert {s["feature"] for s in c["shared"]} >= {"family", "channel", "day"}
    assert c["test"]["chance"] < 1e-3


def test_unrelated_problems_stay_single():
    df = base_days()
    singles = [("MER-1000", "2026-11-02", "INTERRUPTION"), ("MER-1005", "2026-11-09", "ATYPICAL_SURGE"),
               ("MER-1011", "2026-11-16", "SPIKE_AMOUNT"), ("MER-1017", "2026-11-23", "SPIKE_DECLINED"),
               ("MER-1023", "2026-11-29", "DROP_VOLUME")]
    for m, d, typ in singles:
        flag(df, m, d, typ)
    res = cluster_anomalies(df)
    assert res["summary"]["clusters"] == 0 and res["summary"]["single"] == len(singles)


def test_input_unchanged_and_deterministic():
    df = base_days()
    for m in MERCHANTS[:5]:
        flag(df, m, "2026-11-20", "CHANNEL_OUTAGE", failing_channel="pos", failing_mode="volume", tx_count=2)
    before = df[["is_anomaly", "anomaly_score"]].copy()
    a, b = cluster_anomalies(df), cluster_anomalies(df)
    pd.testing.assert_frame_equal(df[["is_anomaly", "anomaly_score"]], before)
    assert [c["id"] for c in a["clusters"]] == [c["id"] for c in b["clusters"]]
    assert [c["merchants"] for c in a["clusters"]] == [c["merchants"] for c in b["clusters"]]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
