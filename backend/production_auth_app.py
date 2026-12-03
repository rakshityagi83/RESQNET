"""Guarded production ASGI entry point for RESQNET.

Only a configuration and startup foundation: deploying this module still
requires a vetted HTTPS proxy, production frontend, and hosted database.
Use: uvicorn production_auth_app:create_app --factory
"""

import ipaddress
import os
import re
import secrets
import sys
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from browser_security import configured_frontend_origin


EXPECTED_REVISION = "b7a1c9e2064d"
SNAPSHOT_REVISION = "c21f07e9a4bd"
REQUIRED_TABLES = (
    "warehouses", "inventory", "allocations", "users", "user_sessions",
    "login_rate_limits", "ai_analysis_quotas",
)


def _is_local_host(host: str | None) -> bool:
    if not host:
        return True
    name = host.lower().rstrip(".")
    if name in {"localhost", "0.0.0.0", "::", "::1"} or name.endswith((".localhost", ".local")):
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        # Public and managed internal DNS names are supported; TLS hostname
        # verification is required separately below for DB connections.
        return False
    return address.is_loopback or address.is_link_local or address.is_unspecified


def validate_production_settings(raw_url):
    """Validate deployment settings *before* importing database or main."""
    if (
        os.getenv("RESQNET_ENV") != "production"
        or os.getenv("RESQNET_ENABLE_PROD_AUTH") != "1"
    ):
        raise RuntimeError("Production authentication is not enabled")

    origin = configured_frontend_origin()
    if not origin or not origin.startswith("https://") or _is_local_host(urlsplit(origin).hostname):
        raise RuntimeError("A non-local HTTPS frontend origin is required")

    if os.getenv("PGHOSTADDR") or os.getenv("PGSERVICE") or os.getenv("PGSERVICEFILE"):
        raise RuntimeError("Unsafe PostgreSQL connection overrides")

    try:
        url = make_url(raw_url)
    except (SQLAlchemyError, ValueError, TypeError):
        raise RuntimeError("Invalid production database URL") from None

    if (
        url.drivername != "postgresql+psycopg"
        or not url.username
        or not url.password
        or not url.database
        or url.database == "resqnet_test_concurrency"
        or _is_local_host(url.host)
        or not isinstance(url.port, int)
        or not 1 <= url.port <= 65535
        or url.query.get("sslmode") != "verify-full"
        or set(url.query) - {"sslmode", "sslrootcert"}
    ):
        raise RuntimeError("Unsafe production database configuration")

    # This does not log or return either secret.
    try:
        csrf_key = os.getenv("RESQNET_CSRF_HMAC_KEY", "").encode("utf-8")
        rate_key = os.getenv("RESQNET_RATE_LIMIT_HMAC_KEY", "").encode("utf-8")
    except UnicodeEncodeError:
        raise RuntimeError("Invalid authentication secrets") from None

    if (
        len(csrf_key.strip()) < 32
        or len(rate_key.strip()) < 32
        or secrets.compare_digest(csrf_key, rate_key)
    ):
        raise RuntimeError("Invalid or reused authentication secrets")

    return url


def verify_production_database(connection, expected_database: str) -> None:
    """Fail closed on a wrong database, stale schema, or unsafe isolation."""
    database = connection.execute(text("SELECT current_database()" )).scalar_one()
    if database != expected_database:
        raise RuntimeError("Unexpected production database identity")

    revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    # Transitional rollout: old schema remains valid until a separately
    # authorized, additive migration upgrades the staging database.
    if revision not in {EXPECTED_REVISION, SNAPSHOT_REVISION}:
        raise RuntimeError("Production database migrations are not current")

    for table in REQUIRED_TABLES:
        present = connection.execute(
            text("SELECT to_regclass(:table_name)"),
            {"table_name": f"public.{table}"},
        ).scalar_one()
        if present is None:
            raise RuntimeError("Required production database table is missing")

    if revision == SNAPSHOT_REVISION:
        snapshot_table = connection.execute(
            text("SELECT to_regclass(:table_name)"),
            {"table_name": "public.gdacs_verified_snapshots"},
        ).scalar_one()
        if snapshot_table is None:
            raise RuntimeError("GDACS snapshot migration table is missing")

    isolation = connection.execute(text("SHOW transaction_isolation")).scalar_one()
    if isolation.lower() != "read committed":
        raise RuntimeError("Unsupported production transaction isolation")

    schema = connection.execute(text("SELECT current_schema()" )).scalar_one()
    if schema != "public":
        raise RuntimeError("Unexpected production search path")


def create_app():
    """Start only in a fresh process with validated production settings."""
    if "database" in sys.modules or "main" in sys.modules:
        raise RuntimeError("Production authentication needs a fresh Python process")

    from dotenv import load_dotenv
    load_dotenv()
    url = validate_production_settings(os.getenv("DATABASE_URL"))

    from database import engine
    if engine.url != url:
        raise RuntimeError("Production database configuration mismatch")

    try:
        with engine.connect() as connection:
            verify_production_database(connection, url.database)
    except SQLAlchemyError:
        # SQLAlchemy errors may include connection details; avoid echoing them.
        raise RuntimeError("Production database startup checks failed") from None

    from main import app
    from auth_api import router as auth_router
    app.include_router(auth_router)
    return app
