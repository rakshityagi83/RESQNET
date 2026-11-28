"""Gemini endpoint must require login and never leak provider errors."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
import session_authorization
from session_authorization import SessionPrincipal


INCIDENT_ID = "GDACS-TEST-123"


def test_anonymous_cannot_trigger_ai(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "GEMINI_API_KEY", "test-only-key")
    monkeypatch.setattr(main, "fetch_gdacs", lambda: calls.append("feed"))

    with TestClient(main.app) as client:
        result = client.get(f"/analyze-incident/{INCIDENT_ID}")

    assert result.status_code == 401
    assert calls == []


@pytest.mark.parametrize("role", ["admin", "operator"])
def test_authenticated_roles_can_analyze_without_real_ai(
    monkeypatch, role
):
    monkeypatch.setattr(main, "GEMINI_API_KEY", "test-only-key")
    monkeypatch.setattr(main, "fetch_gdacs", lambda: [{
        "id": INCIDENT_ID,
        "location": "Synthetic test incident",
        "severity": "Green",
    }])

    calls = []

    class FakeModels:
        def generate_content(self, *, model, contents):
            calls.append((model, contents))
            return SimpleNamespace(text="Mocked analysis - no API request")

    monkeypatch.setattr(
        main.genai,
        "Client",
        lambda *, api_key: SimpleNamespace(models=FakeModels()),
    )

    main.app.dependency_overrides[
        session_authorization.get_current_principal
    ] = lambda: SessionPrincipal(7, "test-account", role)

    try:
        with TestClient(main.app) as client:
            response = client.get(f"/analyze-incident/{INCIDENT_ID}")
    finally:
        main.app.dependency_overrides.pop(
            session_authorization.get_current_principal, None
        )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["analysis"] == "Mocked analysis - no API request"
    assert len(calls) == 1


def test_ai_provider_exception_is_sanitized(monkeypatch):
    monkeypatch.setattr(main, "GEMINI_API_KEY", "test-only-key")
    monkeypatch.setattr(main, "fetch_gdacs", lambda: [{
        "id": INCIDENT_ID,
        "location": "Synthetic test incident",
        "severity": "Green",
    }])

    def broken_client(*, api_key):
        raise RuntimeError("secret-provider-error-DO-NOT-EXPOSE")

    monkeypatch.setattr(main.genai, "Client", broken_client)

    main.app.dependency_overrides[
        session_authorization.get_current_principal
    ] = lambda: SessionPrincipal(7, "test-account", "operator")

    try:
        with TestClient(main.app) as client:
            response = client.get(f"/analyze-incident/{INCIDENT_ID}")
    finally:
        main.app.dependency_overrides.pop(
            session_authorization.get_current_principal, None
        )

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "AI analysis service temporarily unavailable"
    )
    assert "secret-provider-error" not in response.text
