"""Request logging tests: no database, external providers, or secrets needed."""

import json
import logging
import re

from fastapi import FastAPI
from fastapi.testclient import TestClient

from request_observability import configure_request_observability, logger
from browser_security import configure_browser_cors


class CaptureEvents(logging.Handler):
    def __init__(self):
        super().__init__()
        self.events = []

    def emit(self, record):
        self.events.append(json.loads(record.getMessage()))


def _client():
    app = FastAPI()

    @app.get("/resource/{resource_id}")
    def resource(resource_id: str):
        return {"resource_id": resource_id}

    configure_browser_cors(app)
    configure_request_observability(app)
    return TestClient(app)


def test_request_id_is_unique_and_returned_to_client():
    capture = CaptureEvents()
    logger.addHandler(capture)
    try:
        with _client() as client:
            first = client.get("/resource/123")
            second = client.get("/resource/456")
    finally:
        logger.removeHandler(capture)

    ids = [first.headers["x-request-id"], second.headers["x-request-id"]]
    assert all(re.fullmatch(r"[0-9a-f]{32}", value) for value in ids)
    assert ids[0] != ids[1]
    assert [event["request_id"] for event in capture.events] == ids
    assert [event["route"] for event in capture.events] == [
        "/resource/{resource_id}", "/resource/{resource_id}"
    ]
    assert all(event["status_code"] == 200 for event in capture.events)
    assert all(event["duration_ms"] >= 0 for event in capture.events)
    assert all(event["slow"] is False for event in capture.events)


def test_secrets_and_raw_urls_never_appear_in_access_logs():
    capture = CaptureEvents()
    logger.addHandler(capture)
    try:
        with _client() as client:
            result = client.get(
                "/resource/private-resource?token=super-secret-query",
                headers={
                    "Cookie": "resqnet_session=super-secret-cookie",
                    "Authorization": "Bearer super-secret-bearer",
                    "X-Request-ID": "malicious-inbound-id",
                },
            )
    finally:
        logger.removeHandler(capture)

    serialized = json.dumps(capture.events)
    assert result.status_code == 200
    assert len(capture.events) == 1
    assert capture.events[0]["method"] == "GET"
    assert capture.events[0]["route"] == "/resource/{resource_id}"
    assert "super-secret" not in serialized
    assert "private-resource" not in serialized
    assert "malicious-inbound-id" not in serialized
    assert "authorization" not in serialized.lower()


def test_not_found_logs_unmatched_route_without_raw_path():
    capture = CaptureEvents()
    logger.addHandler(capture)
    try:
        with _client() as client:
            response = client.get("/unknown-sensitive-path?secret=hidden")
    finally:
        logger.removeHandler(capture)

    assert response.status_code == 404
    assert capture.events[0]["route"] == "<unmatched>"
    assert capture.events[0]["status_code"] == 404
    assert "unknown-sensitive-path" not in json.dumps(capture.events)


def test_request_id_returned_on_allowed_cors_request(monkeypatch):
    monkeypatch.setenv("RESQNET_ENV", "development")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:5173")

    with _client() as client:
        response = client.get(
            "/resource/1",
            headers={"Origin": "http://localhost:5173"},
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["x-request-id"]


def test_error_log_does_not_include_exception_message():
    app = FastAPI()

    @app.get("/raise")
    def broken():
        raise RuntimeError("password=VERY-SENSITIVE")

    configure_request_observability(app)
    capture = CaptureEvents()
    logger.addHandler(capture)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/raise")
    finally:
        logger.removeHandler(capture)

    assert response.status_code == 500
    assert capture.events[0]["status_code"] == 500
    assert capture.events[0]["error_type"] == "RuntimeError"
    assert "VERY-SENSITIVE" not in json.dumps(capture.events)


def test_slow_requests_use_warning_without_recording_secrets(monkeypatch):
    import request_observability as observed
    # Set low threshold rather than patching the shared process clock.
    monkeypatch.setattr(observed, "SLOW_REQUEST_MS", 0)
    capture = CaptureEvents()
    logger.addHandler(capture)
    try:
        with _client() as client:
            response = client.get(
                "/resource/untrusted-identifier?token=secret-query-value",
                headers={"Cookie": "resqnet_session=secret-cookie-value"},
            )
    finally:
        logger.removeHandler(capture)
    assert response.status_code == 200
    assert capture.events[0]["slow"] is True
    assert "untrusted-identifier" not in json.dumps(capture.events)
    assert "secret-query-value" not in json.dumps(capture.events)
    assert "secret-cookie-value" not in json.dumps(capture.events)
