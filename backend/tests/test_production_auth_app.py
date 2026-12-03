"""Production entry-point validation: no network, database, or secrets used."""

import pytest

from production_auth_app import (
    EXPECTED_REVISION,
    SNAPSHOT_REVISION,
    REQUIRED_TABLES,
    _is_local_host,
    validate_production_settings,
    verify_production_database,
)

PROD_URL = (
    "postgresql+psycopg://resqnet_user:placeholder@db.example.com:5432/"
    "resqnet_prod?sslmode=verify-full"
)


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setenv("RESQNET_ENV", "production")
    monkeypatch.setenv("RESQNET_ENABLE_PROD_AUTH", "1")
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.com")
    monkeypatch.setenv("RESQNET_CSRF_HMAC_KEY", "csrf-" + "a" * 48)
    monkeypatch.setenv("RESQNET_RATE_LIMIT_HMAC_KEY", "rate-" + "b" * 48)
    for variable in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        monkeypatch.delenv(variable, raising=False)


def test_production_settings_accept_verified_tls(production):
    url = validate_production_settings(PROD_URL)
    assert url.database == "resqnet_prod"
    assert url.query["sslmode"] == "verify-full"


@pytest.mark.parametrize("bad_url", [
    None,
    "sqlite:///db.sqlite",
    PROD_URL.replace("db.example.com", "127.0.0.1"),
    PROD_URL.replace("db.example.com", "localhost"),
    PROD_URL.replace("db.example.com", "db.local"),
    PROD_URL.replace("resqnet_prod", "resqnet_test_concurrency"),
    PROD_URL.replace("sslmode=verify-full", "sslmode=require"),
    PROD_URL.replace("?sslmode=verify-full", ""),
    PROD_URL + "&host=127.0.0.1",
    PROD_URL.replace(":5432/", "/"),
])
def test_unsafe_db_rejected(production, bad_url):
    with pytest.raises(RuntimeError):
        validate_production_settings(bad_url)


@pytest.mark.parametrize("name,value", [
    ("RESQNET_ENV", "development"),
    ("RESQNET_ENABLE_PROD_AUTH", "0"),
    ("FRONTEND_URL", "http://app.example.com"),
    ("FRONTEND_URL", "http://localhost:5173"),
    ("FRONTEND_URL", "https://localhost"),
    ("FRONTEND_URL", "https://app.example.com/path"),
    ("RESQNET_CSRF_HMAC_KEY", "short"),
    ("RESQNET_RATE_LIMIT_HMAC_KEY", "short"),
    ("PGHOSTADDR", "127.0.0.1"),
    ("PGSERVICE", "malicious-service"),
])
def test_invalid_environment_rejected(production, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError):
        validate_production_settings(PROD_URL)


def test_independent_secrets_required(production, monkeypatch):
    monkeypatch.setenv("RESQNET_RATE_LIMIT_HMAC_KEY", "csrf-" + "a" * 48)
    with pytest.raises(RuntimeError):
        validate_production_settings(PROD_URL)


@pytest.mark.parametrize("host,expected", [
    ("127.0.0.1", True),
    ("::1", True),
    ("localhost", True),
    ("db.local", True),
    ("db.example.com", False),
    ("db.internal.example.com", False),
])
def test_local_hosts(host, expected):
    assert _is_local_host(host) == expected


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class FakeConnection:
    def __init__(self, database="resqnet_prod", revision=EXPECTED_REVISION,
                 missing_table=None, isolation="read committed", schema="public"):
        self.database = database
        self.revision = revision
        self.missing_table = missing_table
        self.isolation = isolation
        self.schema = schema

    def execute(self, statement, params=None):
        sql = str(statement)
        if sql == "SELECT current_database()":
            return FakeResult(self.database)
        if sql == "SELECT version_num FROM alembic_version":
            return FakeResult(self.revision)
        if sql == "SELECT to_regclass(:table_name)":
            name = params["table_name"]
            return FakeResult(None if name == f"public.{self.missing_table}" else name)
        if sql == "SHOW transaction_isolation":
            return FakeResult(self.isolation)
        if sql == "SELECT current_schema()":
            return FakeResult(self.schema)
        raise AssertionError(f"Unexpected query {sql}")


def test_database_schema_verification():
    assert "ai_analysis_quotas" in REQUIRED_TABLES
    verify_production_database(FakeConnection(), "resqnet_prod")


@pytest.mark.parametrize("override", [
    {"database": "wrong"},
    {"revision": "8f27c4b19d62"},
    {"missing_table": "user_sessions"},
    {"isolation": "repeatable read"},
    {"schema": "private"},
])
def test_bad_database_rejected(override):
    with pytest.raises(RuntimeError):
        verify_production_database(FakeConnection(**override), "resqnet_prod")


def test_snapshot_revision_requires_snapshot_table():
    verify_production_database(
        FakeConnection(revision=SNAPSHOT_REVISION), "resqnet_prod"
    )
    with pytest.raises(RuntimeError, match="snapshot migration"):
        verify_production_database(
            FakeConnection(
                revision=SNAPSHOT_REVISION,
                missing_table="gdacs_verified_snapshots",
            ),
            "resqnet_prod",
        )
