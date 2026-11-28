"""Ensure the dev auth entry point cannot reach the isolated test DB."""

import pytest

from development_auth_app import validate_development_settings

DEV_URL = (
    "postgresql+psycopg://postgres:dev-only"
    "@127.0.0.1:5432/resqnet_db"
)


@pytest.fixture
def valid_settings(monkeypatch):
    monkeypatch.setenv("RESQNET_ENV", "development")
    monkeypatch.setenv("RESQNET_ENABLE_DEV_AUTH", "1")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:5173")
    monkeypatch.setenv("RESQNET_CSRF_HMAC_KEY", "csrf-" + "a" * 48)
    monkeypatch.setenv("RESQNET_RATE_LIMIT_HMAC_KEY", "rate-" + "b" * 48)


def test_valid_development_settings(valid_settings):
    assert validate_development_settings(DEV_URL).database == "resqnet_db"


@pytest.mark.parametrize(
    "unsafe_url",
    [
        None,
        "sqlite://",
        DEV_URL.replace("resqnet_db", "resqnet_test_concurrency"),
        DEV_URL.replace("127.0.0.1", "localhost"),
        DEV_URL.replace("127.0.0.1", "remote.example"),
        DEV_URL.replace(":5432/", ":5433/"),
        DEV_URL + "?host=remote.example",
    ],
)
def test_unsafe_db_rejected(valid_settings, unsafe_url):
    with pytest.raises(RuntimeError):
        validate_development_settings(unsafe_url)


@pytest.mark.parametrize(
    "name,value",
    [
        ("RESQNET_ENV", "production"),
        ("RESQNET_ENABLE_DEV_AUTH", "0"),
        ("FRONTEND_URL", "https://resqnet.example"),
        ("FRONTEND_URL", "http://127.0.0.1:5173"),
        ("RESQNET_CSRF_HMAC_KEY", "bad"),
        ("RESQNET_RATE_LIMIT_HMAC_KEY", "bad"),
        ("RESQNET_CSRF_HMAC_KEY", " " * 48),
    ],
)
def test_invalid_settings_rejected(valid_settings, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError):
        validate_development_settings(DEV_URL)


def test_secrets_cannot_be_reused(valid_settings, monkeypatch):
    monkeypatch.setenv("RESQNET_RATE_LIMIT_HMAC_KEY", "csrf-" + "a" * 48)
    with pytest.raises(RuntimeError):
        validate_development_settings(DEV_URL)
