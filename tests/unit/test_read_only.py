"""Read-only viewer mode."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from frostwatch.core.config import FrostWatchConfig

TOKEN = "s3cret-token-for-tests-0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

# Every write the API offers. A new one must be added here (see the test below).
WRITES = [
    ("PUT", "/api/settings", {"credits_per_dollar": 9.0}),
    ("POST", "/api/settings/test-snowflake", None),
    ("POST", "/api/settings/test-email", None),
    ("POST", "/api/sync", None),
    ("POST", "/api/accounts/sync", None),
    ("POST", "/api/scheduler/trigger", None),
    ("POST", "/api/reports/generate", None),
    ("POST", "/api/advisor/run", None),
    ("POST", "/api/advisor/explain", None),
    ("POST", "/api/insights/rewrites", {"query_text": "select 1"}),
    ("POST", "/api/dbt/sync-cloud", None),
    ("POST", "/api/dbt/manifest", {}),
]


def _client(tmp_path, monkeypatch, *, read_only: bool, token: str = ""):
    config = FrostWatchConfig(data_dir=tmp_path, read_only=read_only, auth_token=token)
    monkeypatch.setattr("frostwatch.api.app.load_config", lambda: config)
    from frostwatch.api.app import create_app

    return TestClient(create_app())


@pytest.fixture
def viewer(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, read_only=True) as client:
        yield client


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_every_write_is_refused(viewer, method, path, body):
    response = viewer.request(method, path, json=body)
    assert response.status_code == 403
    assert "read-only mode" in response.json()["detail"]


def test_writes_list_covers_every_route(viewer):
    """Fails when a new write route is added without a read-only test above."""
    listed = {(m, p) for m, p, _ in WRITES}
    found = set()
    for route in viewer.app.routes:
        path = getattr(route, "path", "")
        for method in getattr(route, "methods", set()) or set():
            if (
                method in {"POST", "PUT", "PATCH", "DELETE"}
                and path.startswith("/api")
                and not path.startswith("/api/auth/")
            ):
                found.add((method, path))
    assert found <= listed, f"Not covered by the read-only tests: {sorted(found - listed)}"


def test_settings_are_unchanged_after_a_refused_write(viewer):
    before = viewer.get("/api/settings").json()["credits_per_dollar"]
    viewer.put("/api/settings", json={"credits_per_dollar": before + 5})
    assert viewer.get("/api/settings").json()["credits_per_dollar"] == before


@pytest.mark.parametrize(
    "path", ["/api/settings", "/api/dashboard", "/api/teams", "/api/users", "/api/health"]
)
def test_reads_still_work(viewer, path):
    assert viewer.get(path).status_code == 200


def test_status_reports_read_only(viewer):
    assert viewer.get("/api/auth/status").json()["read_only"] is True


def test_off_by_default(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, read_only=False) as client:
        assert client.get("/api/auth/status").json()["read_only"] is False
        assert client.put("/api/settings", json={"credits_per_dollar": 4.0}).status_code == 200


def test_signed_out_visitor_gets_401_not_403(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, read_only=True, token=TOKEN) as client:
        assert client.put("/api/settings", json={}).status_code == 401
        assert client.put("/api/settings", json={}, headers=AUTH).status_code == 403


def test_sign_in_and_out_still_work(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, read_only=True, token=TOKEN) as client:
        signed_in = client.post("/api/auth/login", json={"token": TOKEN})
        assert signed_in.status_code == 200
        assert signed_in.json() == {
            "auth_required": True,
            "authenticated": True,
            "read_only": True,
        }
        assert client.get("/api/settings").status_code == 200
        assert client.post("/api/auth/logout").status_code == 200


def test_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("FROSTWATCH_READ_ONLY", "true")
    assert FrostWatchConfig(data_dir=tmp_path).read_only is True


def test_ui_cannot_turn_it_off(viewer):
    # Refused anyway, and read_only is not a setting the API accepts at all.
    from frostwatch.api.models import SettingsUpdate

    assert "read_only" not in SettingsUpdate.model_fields
    assert viewer.put("/api/settings", json={"read_only": False}).status_code == 403
