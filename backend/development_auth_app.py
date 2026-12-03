"""Explicitly opted-in, localhost-only auth app for the RESQNET dev DB.

This does not change local_auth_app.py or the isolated PostgreSQL test DB.
It is not a production deployment entry point.
"""

import os
import secrets
import sys

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from browser_security import configured_frontend_origin

from login_rate_limiter import get_rate_limit_key


EXPECTED_DATABASE = "resqnet_db"
EXPECTED_REVISION = "b7a1c9e2064d"
SNAPSHOT_REVISION = "c21f07e9a4bd"
ALLOWED_FRONTENDS = {"http://localhost:5173", "http://localhost:5174"}


def validate_development_settings(raw_url):
    """Fail closed unless explicitly configured for local development."""
    if (
        os.getenv("RESQNET_ENV") != "development"
        or os.getenv("RESQNET_ENABLE_DEV_AUTH") != "1"
    ):
        raise RuntimeError("Development authentication is not enabled")

    if configured_frontend_origin() not in ALLOWED_FRONTENDS:
        raise RuntimeError("Invalid development frontend origin")

    try:
        url = make_url(raw_url)
    except (SQLAlchemyError, ValueError, TypeError):
        raise RuntimeError("Invalid development database URL") from None

    if not (
        url.drivername == "postgresql+psycopg"
        and url.host == "127.0.0.1"
        and url.port == 5432
        and url.database == EXPECTED_DATABASE
        and not url.query
    ):
        raise RuntimeError("Unsafe development database destination")

    try:
        csrf_key = os.getenv("RESQNET_CSRF_HMAC_KEY", "").encode("utf-8")
        rate_key = get_rate_limit_key()
    except (RuntimeError, UnicodeEncodeError):
        raise RuntimeError("Invalid authentication security configuration") from None

    if (
        len(csrf_key.strip()) < 32
        or len(rate_key.strip()) < 32
        or secrets.compare_digest(csrf_key, rate_key)
    ):
        raise RuntimeError("Invalid authentication security configuration")

    return url


def verify_development_database(db):
    """Verify database identity, migrations, and required auth tables."""
    database, port, server_address = db.execute(
        text(
            "SELECT current_database(), inet_server_port(), "
            "host(inet_server_addr())"
        )
    ).one()

    if (database, port, server_address) != (EXPECTED_DATABASE, 5432, "127.0.0.1"):
        raise RuntimeError("Unexpected development database server")

    revision = db.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalar_one()
    if revision not in {EXPECTED_REVISION, SNAPSHOT_REVISION}:
        raise RuntimeError("Development database migrations are not current")

    for table in (
        "users",
        "user_sessions",
        "login_rate_limits",
        "ai_analysis_quotas",
        "warehouses",
        "inventory",
        "allocations",
    ):
        if db.execute(
            text("SELECT to_regclass(:table_name)"),
            {"table_name": f"public.{table}"},
        ).scalar_one() is None:
            raise RuntimeError("Required development database table is missing")

    if revision == SNAPSHOT_REVISION and db.execute(
        text("SELECT to_regclass(:table_name)"),
        {"table_name": "public.gdacs_verified_snapshots"},
    ).scalar_one() is None:
        raise RuntimeError("GDACS snapshot migration table is missing")

    isolation = db.execute(text("SHOW transaction_isolation")).scalar_one()
    if isolation.lower() != "read committed":
        raise RuntimeError("Unsupported transaction isolation")


def create_app():
    """Use with: uvicorn development_auth_app:create_app --factory."""
    if "database" in sys.modules or "main" in sys.modules:
        raise RuntimeError("Development authentication needs a fresh Python process")

    from dotenv import load_dotenv

    load_dotenv()
    raw_url = os.getenv("DATABASE_URL")
    url = validate_development_settings(raw_url)

    # Prevent libpq settings inherited from the terminal from redirecting us.
    os.environ["PGHOSTADDR"] = "127.0.0.1"
    os.environ["PGCONNECT_TIMEOUT"] = "5"
    os.environ["PGOPTIONS"] = "-c search_path=public"

    from database import engine

    if engine.url != url:
        raise RuntimeError("Development database configuration mismatch")

    with engine.connect() as connection:
        verify_development_database(connection)

    from main import app
    from auth_api import router as auth_router

    app.include_router(auth_router)
    return app
