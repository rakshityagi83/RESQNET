"""Readiness probe tests: mocked PostgreSQL, no external requests or writes."""

from contextlib import contextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

import readiness_api


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(readiness_api.router)
    with TestClient(app) as test_client:
        yield test_client


def test_readiness_healthy_database(client, monkeypatch):
    class FakeResult:
        def scalar_one(self):
            return 1

    class FakeConnection:
        def execute(self, statement):
            assert str(statement) == "SELECT 1"
            return FakeResult()

    @contextmanager
    def connect():
        yield FakeConnection()

    class FakeEngine:
        pass

    fake_engine = FakeEngine()
    fake_engine.connect = connect
    monkeypatch.setattr(readiness_api, "engine", fake_engine)
    result = client.get("/ready")
    assert result.status_code == 200
    assert result.json() == {"status": "ready", "checks": {"database": "ok"}}
    assert result.headers["cache-control"] == "no-store"


def test_readiness_database_unavailable(client, monkeypatch, caplog):
    class FakeEngine:
        def connect(self):
            raise OperationalError(
                "SELECT 1", {"password": "supersecret"}, Exception("db error")
            )

    monkeypatch.setattr(readiness_api, "engine", FakeEngine())
    result = client.get("/ready")
    assert result.status_code == 503
    assert result.json() == {"status": "not_ready", "checks": {"database": "unavailable"}}
    assert result.headers["cache-control"] == "no-store"
    assert "supersecret" not in result.text
    assert "supersecret" not in caplog.text


def test_readiness_os_failure(client, monkeypatch):
    class FakeEngine:
        def connect(self):
            raise OSError("network unreachable")

    monkeypatch.setattr(readiness_api, "engine", FakeEngine())
    assert client.get("/ready").status_code == 503


def test_readiness_timeout_failure(client, monkeypatch):
    class FakeEngine:
        def connect(self):
            raise TimeoutError("timeout")

    monkeypatch.setattr(readiness_api, "engine", FakeEngine())
    assert client.get("/ready").status_code == 503


def test_live_app_keeps_liveness_separate_from_readiness(monkeypatch):
    import main

    class FakeEngine:
        def connect(self):
            raise OSError("database unavailable")

    monkeypatch.setattr(readiness_api, "engine", FakeEngine())
    with TestClient(main.app) as client:
        health = client.get("/health")
        ready = client.get("/ready")

    assert health.status_code == 200
    assert health.json() == {"status": "healthy"}
    assert ready.status_code == 503
    assert ready.json()["status"] == "not_ready"
