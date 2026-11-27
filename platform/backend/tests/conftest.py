"""Test app on a temporary database with the real data loaded once."""
import os
import secrets
import tempfile
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp(prefix="satim_platform_test_"))
os.environ.update({
    "DATABASE_URL": f"sqlite:///{(_tmp / 'test.db').as_posix()}",
    "SECRET_KEY": secrets.token_urlsafe(48),
    "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "Admin-Password-123",
    "AUTO_INGEST": "false", "LIVE_WORKER": "false", "CORS_ORIGINS": '["http://localhost:5173"]',
})

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.pipeline import run_pipeline  # noqa: E402

XHR = {"X-Requested-With": "XMLHttpRequest"}


@pytest.fixture(scope="session")
def app():
    get_settings.cache_clear()
    application = create_app()
    run_pipeline("tests")
    return application


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


def login(client, username="admin", password="Admin-Password-123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin_headers(client):
    return login(client)


@pytest.fixture(scope="session")
def analyst(app):
    with TestClient(app) as c:
        h = login(c)
        r = c.post("/api/admin/users", headers=h, json={"username": "analyst1", "password": "Analyst-Pass-1", "role": "analyst"})
        assert r.status_code in (201, 409)
    return ("analyst1", "Analyst-Pass-1")
