"""NFR-01 / FR-11: authentication, refresh rotation, reuse detection, rate limiting, roles, headers."""
import jwt

from app.config import get_settings
from conftest import XHR, login


def test_login_sets_secure_refresh_cookie(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "Admin-Password-123"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 15 * 60 and body["user"]["role"] == "admin"
    cookie = r.headers["set-cookie"].lower()
    assert "rt=" in cookie and "httponly" in cookie and "samesite=strict" in cookie and "path=/api/auth" in cookie
    assert "rt" not in body and "refresh" not in str(body).lower()


def test_wrong_password_and_unknown_user_give_same_401(client):
    a = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    b = client.post("/api/auth/login", json={"username": "nobody", "password": "wrong"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_login_rate_limit(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "victim", "password": "x"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "victim", "password": "x"}).status_code == 429


def test_protected_routes_need_a_valid_access_token(client, admin_headers):
    assert client.get("/api/overview").status_code == 401
    assert client.get("/api/overview", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    forged = jwt.encode({"sub": "1", "type": "access", "jti": "x", "iat": 0, "exp": 9999999999}, "wrong-key" * 5,
                        algorithm="HS256")
    assert client.get("/api/overview", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    assert client.get("/api/overview", headers=admin_headers).status_code == 200


def test_refresh_token_cannot_be_used_as_access_token(client):
    client.post("/api/auth/login", json={"username": "admin", "password": "Admin-Password-123"})
    rt = client.cookies.get("rt")
    assert client.get("/api/overview", headers={"Authorization": f"Bearer {rt}"}).status_code == 401


def test_refresh_requires_xhr_header(client):
    login(client)
    assert client.post("/api/auth/refresh").status_code == 403


def test_refresh_rotation_and_reuse_detection(client):
    login(client)
    first = client.cookies.get("rt")
    r = client.post("/api/auth/refresh", headers=XHR)
    assert r.status_code == 200 and "access_token" in r.json()
    second = client.cookies.get("rt")
    assert second and second != first
    client.cookies.set("rt", first, path="/api/auth")
    assert client.post("/api/auth/refresh", headers=XHR).status_code == 401
    client.cookies.set("rt", second, path="/api/auth")
    assert client.post("/api/auth/refresh", headers=XHR).status_code == 401


def test_logout_revokes_session(client):
    login(client)
    rt = client.cookies.get("rt")
    assert client.post("/api/auth/logout", headers=XHR).status_code == 204
    client.cookies.set("rt", rt, path="/api/auth")
    assert client.post("/api/auth/refresh", headers=XHR).status_code == 401


def test_access_token_claims(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "Admin-Password-123"})
    claims = jwt.decode(r.json()["access_token"], get_settings().secret_key, algorithms=["HS256"])
    assert claims["type"] == "access" and claims["exp"] - claims["iat"] == 15 * 60


def test_analyst_cannot_use_admin_routes(client, analyst):
    h = login(client, *analyst)
    assert client.get("/api/overview", headers=h).status_code == 200
    for method, path in (("get", "/api/admin/runs"), ("post", "/api/admin/runs"), ("get", "/api/admin/users"),
                         ("get", "/api/admin/submission"), ("get", "/api/admin/audit")):
        assert getattr(client, method)(path, headers=h).status_code == 403


def test_user_creation_validates_input(client, admin_headers):
    assert client.post("/api/admin/users", headers=admin_headers,
                       json={"username": "u1", "password": "short", "role": "analyst"}).status_code == 422
    assert client.post("/api/admin/users", headers=admin_headers,
                       json={"username": "user_ok", "password": "Long-enough-1", "role": "root"}).status_code == 422


def test_deactivated_user_loses_access(client, admin_headers):
    r = client.post("/api/admin/users", headers=admin_headers,
                    json={"username": "temp_user", "password": "Temp-Password-1", "role": "analyst"})
    uid = r.json()["id"]
    h = login(client, "temp_user", "Temp-Password-1")
    assert client.patch(f"/api/admin/users/{uid}", headers=admin_headers, json={"is_active": False}).status_code == 200
    assert client.get("/api/overview", headers=h).status_code == 401


def test_security_headers(client, admin_headers):
    r = client.get("/api/overview", headers=admin_headers)
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


def test_cors_only_allows_configured_origin(client):
    ok = client.options("/api/overview", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    bad = client.options("/api/overview", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in bad.headers
