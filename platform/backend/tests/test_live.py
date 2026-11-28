"""Real-time analysis (FR-16): bank database -> clean -> append -> re-score only what changed -> change log."""
import hashlib
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import func, select, update

from app import live, pipeline
from app.config import get_settings
from app.db import SessionLocal
from app.models import Dataset, Episode, Incident, LiveSource, MerchantDay, RuleAlert, Transaction
from conftest import login

PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLATFORM / "tools"))
import live_feed as feed  # noqa: E402

DEMO = PLATFORM / "test_data" / "live_demo.xlsx"
TEST3 = PLATFORM / "test_data" / "test3.xlsx"
OFFICIAL_TX = 8723  # round-3 cleaning: near duplicates merged, zero / missing amounts kept (D-27)


@pytest.fixture(scope="module")
def bank(app, tmp_path_factory):
    path = tmp_path_factory.mktemp("bank") / "bank.db"
    feed.create(path)
    yield path, feed.read_source(DEMO)
    with SessionLocal() as db:  # back to the official data only, for the other test files
        db.execute(update(Dataset).values(is_active=False))
        cfg = live.get_source(db)
        if cfg is not None:
            cfg.enabled = False
        live.reset_state(db, cfg)
        db.commit()
    pipeline.run_pipeline("tests")


def day(src: pd.DataFrame, d: str) -> pd.DataFrame:
    return src[src["transaction_date"].str[:10] == d]


def configure(client, h, path, **kw):
    r = client.post("/api/live/config", headers=h, json={"driver": "sqlite", "sqlite_path": str(path), "enabled": True,
                                                          "interval_seconds": 10, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def snapshot():
    with SessionLocal() as db:
        days = pd.DataFrame(db.execute(select(MerchantDay.merchant_id, MerchantDay.date, MerchantDay.anomaly_score,
                                              MerchantDay.is_anomaly, MerchantDay.episode_id)).all(),
                            columns=["merchant_id", "date", "score", "flag", "episode"])
        eps = pd.DataFrame(db.execute(select(Episode.id, Episode.merchant_id, Episode.start_date, Episode.end_date)).all(),
                           columns=["id", "merchant_id", "start", "end"])
        tx = db.scalar(select(func.count(Transaction.id)))
    return days.sort_values(["merchant_id", "date"]).reset_index(drop=True), eps.sort_values("id").reset_index(drop=True), tx


def last_change(client, h):
    return client.get("/api/live/status", headers=h).json()["changes"][-1]


def test_live_settings_are_for_admins(client, analyst, bank):
    h = login(client, *analyst)
    assert client.get("/api/live/status", headers=h).status_code == 200
    for method, url in [("get", "/api/live/config"), ("post", "/api/live/config"), ("post", "/api/live/test"),
                        ("post", "/api/live/fetch"), ("post", "/api/live/reset"), ("get", "/api/live/fetches")]:
        assert getattr(client, method)(url, headers=h, **({"json": {}} if method == "post" else {})).status_code == 403


def test_password_is_encrypted_and_never_returned(client, admin_headers):
    r = client.post("/api/live/config", headers=admin_headers, json={
        "driver": "postgresql", "host": "db.bank.local", "port": 5432, "database": "payments", "username": "reader",
        "password": "S3cret-Bank-Pw", "table_name": "core.transactions", "enabled": False})
    assert r.status_code == 200 and "S3cret" not in r.text and r.json()["has_password"] is True
    got = client.get("/api/live/config", headers=admin_headers)
    assert "S3cret" not in got.text and got.json()["host"] == "db.bank.local"
    with SessionLocal() as db:
        stored = db.get(LiveSource, 1).password_enc
    assert "S3cret" not in stored and live.decrypt(stored) == "S3cret-Bank-Pw"
    test = client.post("/api/live/test", headers=admin_headers, json={
        "driver": "postgresql", "host": "db.bank.local", "database": "payments", "table_name": "transactions"}).json()
    assert test["ok"] is False and "S3cret" not in test["message"]


def test_connection_problems_are_explained(client, admin_headers, bank, tmp_path):
    def check(**kw):
        return client.post("/api/live/test", headers=admin_headers, json={"driver": "sqlite", **kw}).json()

    own = get_settings().database_url.removeprefix("sqlite:///")
    assert "platform's own database" in check(sqlite_path=own)["message"]
    assert "not found" in check(sqlite_path=str(tmp_path / "nope.db"))["message"]
    partial = tmp_path / "partial.db"
    with sqlite3.connect(partial) as con:
        con.execute("CREATE TABLE transactions (id INTEGER PRIMARY KEY, merchant_id TEXT)")
    assert "Missing column(s)" in check(sqlite_path=str(partial))["message"]
    bad = client.post("/api/live/test", headers=admin_headers, json={"driver": "sqlite", "sqlite_path": str(partial),
                                                                     "table_name": "x; DROP TABLE users"})
    assert bad.status_code == 422
    fr = client.post("/api/live/test", headers={**admin_headers, "Accept-Language": "fr"},
                     json={"driver": "sqlite", "sqlite_path": str(partial)}).json()
    assert fr["message"].startswith("Colonne(s) manquante(s) dans transactions")
    ok = check(sqlite_path=str(bank[0]))
    assert ok["ok"] is True and ok["rows"] == 0


def test_feed_appends_and_rescores_only_what_changed(client, admin_headers, bank):
    path, src = bank
    with SessionLocal() as db:
        file_ids = db.scalars(select(Transaction.id).where(Transaction.source == "file").order_by(Transaction.id)).all()
    days0, eps0, _ = snapshot()

    first = pd.concat([day(src, d) for d in ("2026-11-14", "2026-11-15", "2026-11-16")])
    feed.insert(path, first)
    configure(client, admin_headers, path)
    r = live.refresh("timer")
    assert r["status"] == "ok" and r["new_tx"] == len(first)
    assert client.get("/api/transactions?start=2026-09-01", headers=admin_headers).json()["total"] == OFFICIAL_TX + len(first)

    with SessionLocal() as db:  # nothing already shown was removed or changed
        assert db.scalars(select(Transaction.id).where(Transaction.source == "file").order_by(Transaction.id)).all() == file_ids
    days1, eps1, _ = snapshot()
    shown = days0[days0["date"] >= "2026-10-25"]  # the loaded period (history is hidden; its scores may move by 1e-4:
    before = shown.merge(days1, on=["merchant_id", "date"], suffixes=("", "_now"))  # autoencoder float noise)
    assert len(before) == len(shown) == 711
    assert (before["flag"] == before["flag_now"]).all() and (before["score"] - before["score_now"]).abs().max() < 1e-3
    assert (before["episode"] == before["episode_now"]).all()  # episode ids are stable
    assert set(eps0["id"]) <= set(eps1["id"])
    with SessionLocal() as db:  # the queue follows the refresh: every episode is a queue item, live days included
        queue = set(db.scalars(select(Incident.id)))
        assert set(db.scalars(select(Episode.incident_id))) <= queue
        last_rule = db.scalar(select(func.max(RuleAlert.date)))
        assert last_rule >= "2026-11-14" and db.scalar(select(func.max(Incident.end_date))) >= "2026-11-14"

    st = client.get("/api/live/status", headers=admin_headers).json()
    assert st["open_day"] == "2026-11-16" and st["open_day_transactions"] == len(day(src, "2026-11-16"))
    assert set(days1.loc[days1["date"] >= "2026-11-14", "date"]) == {"2026-11-14", "2026-11-15"}  # the open day is not scored
    assert client.get("/api/meta", headers=admin_headers).json()["date_max"] == "2026-11-16"
    change = st["changes"][-1]
    assert {"tx", "scores", "meta"} <= set(change["topics"]) and change["dates"] == ["2026-11-14", "2026-11-16"]

    version = st["version"]
    assert live.refresh("timer")["status"] == "no-change"
    assert client.get("/api/live/status", headers=admin_headers).json()["version"] == version

    feed.insert(path, day(src, "2026-11-17"))
    r = live.refresh("timer")
    assert r["new_tx"] == len(day(src, "2026-11-17"))
    assert last_change(client, admin_headers)["dates"] == ["2026-11-16", "2026-11-17"]  # the day that closed + the new one

    assert client.post("/api/live/close-day", headers=admin_headers).json()["day"] == "2026-11-17"
    r = live.refresh("day closed")
    assert r["status"] == "ok" and r["new_tx"] == 0 and r["topics"] == ["scores"]
    st = client.get("/api/live/status", headers=admin_headers).json()
    assert st["open_day"] is None and st["rows_total"] == len(first) + len(day(src, "2026-11-17"))
    assert client.post("/api/live/close-day", headers=admin_headers).status_code == 409
    fetches = client.get("/api/live/fetches", headers=admin_headers).json()
    assert [f["new_rows"] for f in fetches[:3]] == [0, len(day(src, "2026-11-17")), len(first)]


def test_incremental_result_equals_a_full_run(bank):
    days, eps, tx = snapshot()
    pipeline.run_pipeline("tests")  # re-scores everything from scratch, live rows included
    days2, eps2, tx2 = snapshot()
    assert tx2 == tx
    pd.testing.assert_frame_equal(days, days2)
    pd.testing.assert_frame_equal(eps, eps2)


def test_failed_refresh_changes_nothing(client, admin_headers, bank, monkeypatch):
    path, src = bank
    new = day(src, "2026-11-18")
    feed.insert(path, new)
    with SessionLocal() as db:
        cursor = live.get_state(db).cursor
    _, _, tx = snapshot()

    def broken(*a, **k):
        raise RuntimeError("model unavailable")
    monkeypatch.setattr(pipeline, "compute", broken)
    r = live.refresh("timer")
    assert r["status"] == "error" and "model unavailable" in r["message"]
    with SessionLocal() as db:
        assert live.get_state(db).cursor == cursor
    assert snapshot()[2] == tx
    assert "model unavailable" in client.get("/api/live/status", headers=admin_headers).json()["last_error"]

    monkeypatch.undo()
    r = live.refresh("timer")
    assert r["status"] == "ok" and r["new_tx"] == len(new)  # read again, added exactly once
    assert snapshot()[2] == tx + len(new)
    assert client.get("/api/live/status", headers=admin_headers).json()["last_error"] == ""


def test_bad_rows_are_removed_by_cleaning(client, admin_headers, bank):
    path, src = bank
    good = day(src, "2026-11-19").head(5)
    bad = pd.DataFrame([
        {**good.iloc[0].to_dict(), "merchant_id": "XYZ"},                       # not a merchant id
        {**good.iloc[0].to_dict(), "transaction_date": "not a date"},           # unreadable date
        {**good.iloc[0].to_dict(), "amount": 0, "transaction_status": "Accepted",
         "transaction_date": "2026-11-19 12:00:01"},                             # accepted payment of 0 DZD: kept for
                                                                                  # counts, amount left out (D-27)
        good.iloc[1].to_dict()])                                                 # the same payment twice
    rejected0 = client.get("/api/live/status", headers=admin_headers).json()["rejected_total"]
    feed.insert(path, pd.concat([good, bad]))
    r = live.refresh("timer")
    assert r["status"] == "ok" and r["new_tx"] == len(good) + 1
    assert client.get("/api/live/status", headers=admin_headers).json()["rejected_total"] == rejected0 + 3


def test_no_card_data_reaches_the_platform_database(bank):
    _, src = bank
    pans = src["masked_pan"].drop_duplicates().head(200).tolist()
    tokens = [hashlib.sha256(("satim-technocraft-2026" + p).encode()).hexdigest()[:12] for p in pans]
    db_file = Path(get_settings().database_url.removeprefix("sqlite:///"))
    data = b"".join(f.read_bytes() for f in (db_file, db_file.with_name(db_file.name + "-wal")) if f.exists())
    assert not [p for p in pans if p.encode() in data]
    assert not [t for t in tokens if t.encode() in data]


def wait_for_run():
    time.sleep(0.5)
    for _ in range(600):
        if not pipeline.is_running():
            return
        time.sleep(0.5)
    raise AssertionError("pipeline run did not finish")


def tx_by_source():
    with SessionLocal() as db:
        return dict(db.execute(select(Transaction.source, func.count()).where(Transaction.period == "monitoring")
                               .group_by(Transaction.source)).all())


def test_live_off_tests_a_file_alone_and_on_returns_to_the_live_view(client, admin_headers, bank):
    h = admin_headers
    read = client.get("/api/live/status", headers=h).json()["rows_total"]
    assert tx_by_source() == {"file": OFFICIAL_TX, "live": read}

    # Off: nothing changes on screen, the bank is no longer read
    assert client.post("/api/live/switch", headers=h, json={"on": False}).json()["enabled"] is False
    assert tx_by_source() == {"file": OFFICIAL_TX, "live": read}
    assert live.refresh("manual")["status"] == "off"
    assert client.post("/api/live/fetch", headers=h).status_code == 409

    # a file loaded now is analysed on its own: no bank rows, no official rows
    with TEST3.open("rb") as fh:
        r = client.post("/api/admin/datasets", headers=h, files={"file": ("test3.xlsx", fh, "application/octet-stream")})
    assert r.status_code == 201 and r.json()["live_switched_off"] is False  # it was already off
    wait_for_run()
    alone = tx_by_source()
    assert set(alone) == {"file"} and 800 < alone["file"] < 900
    meta = client.get("/api/meta", headers=h).json()
    assert meta["dataset"] == "test3.xlsx" and len(meta["merchants"]) == 3
    st = client.get("/api/live/status", headers=h).json()
    assert st["live_rows_shown"] is False and st["base_dataset"] == "official test file"

    # On: back to the live view (official file + every bank row read), the tested file stays in the list
    r = client.post("/api/live/switch", headers=h, json={"on": True}).json()
    assert r["enabled"] is True and r["rerun"] is True and r["base_dataset"] == "official test file"
    wait_for_run()
    assert tx_by_source() == {"file": OFFICIAL_TX, "live": read}
    assert client.get("/api/admin/datasets", headers=h).json()["official_active"] is True
    assert client.get("/api/live/status", headers=h).json()["live_rows_shown"] is True

    # uploading a file while live is on switches it off, so the file is still tested alone
    with TEST3.open("rb") as fh:
        r = client.post("/api/admin/datasets", headers=h, files={"file": ("test3.xlsx", fh, "application/octet-stream")})
    assert r.json()["live_switched_off"] is True
    wait_for_run()
    assert set(tx_by_source()) == {"file"}
    assert client.get("/api/live/status", headers=h).json()["enabled"] is False
    actions = [a["action"] for a in client.get("/api/admin/audit?limit=10", headers=h).json()]
    assert "live_switched_off" in actions and "live_switched_on" in actions