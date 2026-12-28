"""Optional access token for the web UI and API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from frostwatch.api.auth import COOKIE_NAME, is_authorized, session_value
from frostwatch.core.config import FrostWatchConfig

TOKEN = "s3cret-token-for-tests-0123456789"


def _client(tmp_path, monkeypatch, token: str = ""):
    config = FrostWatchConfig(data_dir=tmp_path, auth_token=token)
    monkeypatch.setattr("frostwatch.api.app.load_config", lambda: config)
    from frostwatch.api.app import create_app

    return TestClient(create_app())


@pytest.fixture
def locked(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, TOKEN) as client:
        yield client


def test_without_a_token_the_api_stays_open(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        assert client.get("/api/settings").status_code == 200
        assert client.get("/api/auth/status").json() == {
            "auth_required": False,
            "authenticated": True,
            "read_only": False,
        }


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/settings"),
        ("PUT", "/api/settings"),
        ("GET", "/api/dashboard"),
        ("GET", "/api/teams"),
        ("POST", "/api/sync"),
        ("GET", "/api/accounts"),
        ("GET", "/api/openapi.json"),
    ],
)
def test_api_needs_the_token(locked, method, path):
    response = locked.request(method, path, json={})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_bearer_header(locked):
    assert (
        locked.get("/api/settings", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    )
    assert locked.get("/api/settings", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert locked.get("/api/settings", headers={"Authorization": TOKEN}).status_code == 401


def test_browser_sign_in_and_out(locked):
    assert locked.get("/api/auth/status").json() == {
        "auth_required": True,
        "authenticated": False,
        "read_only": False,
    }

    assert locked.post("/api/auth/login", json={"token": "nope"}).status_code == 401
    assert COOKIE_NAME not in locked.cookies

    response = locked.post("/api/auth/login", json={"token": TOKEN})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert TOKEN not in cookie  # the cookie holds an HMAC, not the token
    assert locked.get("/api/settings").status_code == 200
    assert locked.get("/api/auth/status").json()["authenticated"] is True

    locked.post("/api/auth/logout")
    assert locked.get("/api/settings").status_code == 401


def test_a_forged_cookie_is_rejected(locked):
    locked.cookies.set(COOKIE_NAME, session_value("some-other-token-0123456789"))
    assert locked.get("/api/settings").status_code == 401


def test_public_paths(locked):
    assert locked.get("/api/health").json() == {"status": "ok"}
    preflight = locked.options(
        "/api/settings",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert preflight.status_code == 200


def test_is_authorized():
    assert is_authorized("", {})
    assert not is_authorized(TOKEN, {})
    assert is_authorized(TOKEN, {"authorization": f"bearer {TOKEN}"})
    assert is_authorized(TOKEN, {"cookie": f"a=b; {COOKIE_NAME}={session_value(TOKEN)}"})
    assert not is_authorized(TOKEN, {"cookie": "garbage;;=\x00"})


def test_short_tokens_are_refused(tmp_path):
    with pytest.raises(ValidationError):
        FrostWatchConfig(data_dir=tmp_path, auth_token="short")
    assert FrostWatchConfig(data_dir=tmp_path, auth_token="  ").auth_token.get_secret_value() == ""


def test_saving_settings_keeps_the_token(locked):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    assert (
        locked.put("/api/settings", json={"credits_per_dollar": 2.5}, headers=headers).status_code
        == 200
    )
    assert locked.get("/api/settings", headers=headers).status_code == 200
