"""Admin-only diagnostics must never trigger provider calls or leak records."""
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import gdacs_monitoring_api as api
from session_authorization import require_session_admin, SessionPrincipal


def app_with_route():
    app = FastAPI()
    app.include_router(api.router)
    return app


def test_anonymous_denied():
    with TestClient(app_with_route()) as client:
        assert client.get("/ops/gdacs").status_code == 401


def test_operator_denied():
    app = app_with_route()
    def forbidden():
        raise HTTPException(403, "Admin permission required")
    app.dependency_overrides[require_session_admin] = forbidden
    with TestClient(app) as client:
        assert client.get("/ops/gdacs").status_code == 403


def test_admin_can_read_summary_without_incidents(monkeypatch):
    app = app_with_route()
    app.dependency_overrides[require_session_admin] = lambda: SessionPrincipal(
        user_id=1, username="testadmin", role="admin"
    )
    monkeypatch.setattr(api.GDACS_MONITOR, "status", lambda: {
        "feed_state": "degraded", "counters": {"fetch_failures": 1}
    })
    monkeypatch.setattr(api, "get_last_known_good_india", lambda: {
        "verified_at": "2026-12-04T00:00:00Z", "age_seconds": 3600,
        "incidents": [{"location": "should never be included"}],
    })
    with TestClient(app) as client:
        r = client.get("/ops/gdacs")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "private, no-store, max-age=0"
    assert r.json()["snapshot"]["available"] is True
    assert r.json()["snapshot"]["current"] is False
    assert r.json()["feed"]["feed_state"] == "degraded"
    assert "should never be included" not in r.text
    assert "testadmin" not in r.text


def test_missing_snapshot_reports_unavailable(monkeypatch):
    app = app_with_route()
    app.dependency_overrides[require_session_admin] = lambda: SessionPrincipal(
        user_id=1, username="testadmin", role="admin"
    )
    def unavailable():
        raise api.GDACSUnavailable("Unavailable")
    monkeypatch.setattr(api, "get_last_known_good_india", unavailable)
    with TestClient(app) as client:
        r = client.get("/ops/gdacs")
    assert r.status_code == 200
    assert r.json()["snapshot"]["available"] is False
