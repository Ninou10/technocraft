"""Loading new data: validation, upload -> pipeline -> dashboard, switching back to the official file."""
import io
import time

import pandas as pd

from app.config import get_settings


def wait_for_pipeline(client, headers, timeout=120):
    t = time.time()
    while time.time() - t < timeout:
        runs = client.get("/api/admin/runs", headers=headers).json()
        if runs and runs[0]["status"] != "running" and not client.get("/api/health").json()["pipeline_running"]:
            return runs[0]
        time.sleep(0.5)
    raise AssertionError("pipeline did not finish")


def upload(client, headers, content: bytes, name="data.csv"):
    return client.post("/api/admin/datasets", headers=headers, files={"file": (name, content, "text/csv")})


def test_rejects_invalid_files(client, admin_headers):
    h = admin_headers
    assert upload(client, h, b"a,b\n1,2\n").status_code == 422
    r = upload(client, h, b"merchant_id,transaction_date\nMER-1,2026-11-20 10:00:00\n")
    assert r.status_code == 422 and "Missing column" in r.json()["detail"]
    assert upload(client, h, b"x", name="data.xlsx").status_code == 422
    bad_status = ("merchant_id,masked_pan,transaction_date,amount,payment_channel,transaction_status,merchant_category\n"
                  "MER-1,1234,2026-11-20 10:00:00,10,Mobile App,Hacked,Food & Dining\n").encode()
    assert "Unknown transaction_status" in upload(client, h, bad_status).json()["detail"]


def test_analyst_cannot_upload(client, analyst):
    from conftest import login
    h = login(client, *analyst)
    assert upload(client, h, b"a\n1\n").status_code == 403


def test_upload_scores_new_data_and_feeds_dashboard(client, admin_headers):
    h = admin_headers
    raw = (get_settings().raw_dir / "X_test_transactions.csv").read_bytes()
    r = upload(client, h, raw, name="my_new_week.csv")
    assert r.status_code == 201, r.text
    assert r.json()["rows"] == 8790 and r.json()["date_min"] == "2026-10-25"
    run = wait_for_pipeline(client, h)
    assert run["status"] == "success" and run["dataset"] == "my_new_week.csv"
    meta = client.get("/api/meta", headers=h).json()
    assert meta["dataset"] == "my_new_week.csv" and meta["monitoring_start"] == "2026-10-25"
    assert client.get("/api/overview", headers=h).json()["kpis"]["transactions"] == 8693

    sub = pd.read_csv(io.StringIO(client.get("/api/admin/submission", headers=h).text))
    engine = pd.read_csv(get_settings().ai_engine_dir / "y_pred_anomalies.csv")
    merged = engine.merge(sub, on=["merchant_id", "date"], suffixes=("_engine", "_platform"))
    assert len(merged) == len(engine)
    assert (merged["is_anomaly_engine"] == merged["is_anomaly_platform"]).all()

    listed = client.get("/api/admin/datasets", headers=h).json()
    assert not listed["official_active"] and listed["items"][0]["is_active"]
    assert client.post("/api/admin/datasets/0/activate", headers=h).status_code == 200
    run = wait_for_pipeline(client, h)
    assert run["status"] == "success" and run["dataset"] == "official test file"
    assert client.get("/api/admin/datasets", headers=h).json()["official_active"]


def test_excel_upload_gives_same_predictions_as_csv(client, admin_headers):
    h = admin_headers
    raw = pd.read_csv(get_settings().raw_dir / "X_test_transactions.csv", dtype=str, keep_default_na=False)
    buf = io.BytesIO()
    raw.to_excel(buf, index=False, engine="openpyxl")
    r = client.post("/api/admin/datasets", headers=h, files={"file": (
        "new_week.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 201, r.text
    assert r.json()["rows"] == 8790
    run = wait_for_pipeline(client, h)
    assert run["status"] == "success" and run["dataset"] == "new_week.xlsx"
    sub = pd.read_csv(io.StringIO(client.get("/api/admin/submission", headers=h).text))
    engine = pd.read_csv(get_settings().ai_engine_dir / "y_pred_anomalies.csv")
    merged = engine.merge(sub, on=["merchant_id", "date"], suffixes=("_engine", "_platform"))
    assert len(merged) == len(engine) and (merged["is_anomaly_engine"] == merged["is_anomaly_platform"]).all()
    assert client.post("/api/admin/datasets/0/activate", headers=h).status_code == 200
    assert wait_for_pipeline(client, h)["dataset"] == "official test file"


def test_rejects_corrupted_or_legacy_excel(client, admin_headers):
    h = admin_headers
    bad = client.post("/api/admin/datasets", headers=h, files={"file": ("broken.xlsx", b"not a workbook", "application/octet-stream")})
    assert bad.status_code == 422 and "Excel" in bad.json()["detail"]
    old = client.post("/api/admin/datasets", headers=h, files={"file": ("old.xls", b"x", "application/vnd.ms-excel")})
    assert old.status_code == 422 and ".xlsx" in old.json()["detail"]
