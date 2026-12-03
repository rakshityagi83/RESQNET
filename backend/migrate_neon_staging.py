"""Guarded one-off migration for a *new, empty* Neon RESQNET staging database.

Never stores credentials. `--check` is read-only. `--migrate` requires a
second explicit confirmation after verifying the same empty remote database.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

import certifi
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

EXPECTED_DATABASE = "neondb"
EXPECTED_MIGRATION = "c21f07e9a4bd"
EXPECTED_TABLES = (
    "warehouses", "inventory", "allocations", "users", "user_sessions",
    "login_rate_limits", "ai_analysis_quotas", "gdacs_verified_snapshots",
)


def safe_neon_url(raw: str):
    """Require a direct Neon endpoint and hostname-verified TLS."""
    try:
        parsed = make_url(raw.strip())
        host = (parsed.host or "").lower().rstrip(".")
        query = dict(parsed.query)
        valid = (
            parsed.drivername in {"postgresql", "postgres", "postgresql+psycopg"}
            and host.startswith("ep-")
            and host.endswith(".neon.tech")
            and "-pooler." not in host
            and parsed.database == EXPECTED_DATABASE
            and bool(parsed.username)
            and bool(parsed.password)
            and parsed.port in (None, 5432)
            and set(query).issubset({"sslmode", "channel_binding", "sslrootcert"})
            and query.get("sslmode", "require") in {"require", "verify-full"}
            and query.get("channel_binding", "require") == "require"
        )
        if not valid:
            raise ValueError("Connection must be the direct Neon neondb endpoint")
        # A CA bundle, plus verify-full, authenticates the Neon TLS hostname.
        return parsed.set(
            drivername="postgresql+psycopg",
            port=5432,
            query={"sslmode": "verify-full", "sslrootcert": certifi.where()},
        )
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid or unsafe Neon staging connection string") from None


def check_empty_database(connection) -> None:
    """Fail closed if the connected database is not a fresh public schema."""
    db, schema = connection.execute(
        text("SELECT current_database(), current_schema()")
    ).one()
    if (db, schema) != (EXPECTED_DATABASE, "public"):
        raise RuntimeError("Unexpected database or schema")
    revision = connection.execute(
        text("SELECT to_regclass('public.alembic_version')")
    ).scalar_one()
    if revision is not None:
        raise RuntimeError("Database is already managed by Alembic; refusing reinitialization")
    count = connection.execute(text(
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
    )).scalar_one()
    if count != 0:
        raise RuntimeError("Staging database is not empty; refusing migration")


def _migration_config():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(Path(__file__).resolve().parent / "alembic.ini"))
    heads = ScriptDirectory.from_config(cfg).get_heads()
    if heads != [EXPECTED_MIGRATION]:
        raise RuntimeError("Local migration head differs from expected revision")
    return cfg


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Guarded Neon staging migration")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Read-only remote preflight")
    mode.add_argument("--migrate", action="store_true", help="Migrate after strict preflight and confirmation")
    args = parser.parse_args(argv)

    if "database" in sys.modules or "main" in sys.modules:
        print("STOP: Run in a fresh standalone Python process")
        return 1

    print("Paste the DIRECT Neon connection string from resqnet-staging.")
    print("Input is hidden; do not paste it into chat, commands, or files.")
    try:
        url = safe_neon_url(getpass.getpass("Neon connection string (hidden): "))
    except ValueError as exc:
        print(f"STOP: {exc}")
        return 1

    # Show only non-secret connection identity, never URL, username or password.
    print(f"Target host: {url.host}")
    print(f"Database: {EXPECTED_DATABASE}; TLS verification: verify-full")
    engine = None
    old_url = os.environ.get("DATABASE_URL")
    try:
        cfg = _migration_config()
        engine = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 10})
        # One physical DB connection for both verification and migration.
        with engine.begin() as connection:
            check_empty_database(connection)
            print("PASS: Target is an empty Neon neondb database; revision head verified")
            if args.check:
                print("CHECK COMPLETE: No schema changes made")
                return 0
            print("This will create RESQNET staging tables in the displayed Neon database.")
            confirm = input("Type exactly 'MIGRATE resqnet-staging' to continue: ").strip()
            if confirm != "MIGRATE resqnet-staging":
                print("Cancelled: No schema changes made")
                return 1
            # Alembic env.py imports `database`, which reads DATABASE_URL.
            # Set it only inside this isolated process. Never modify local .env.
            os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
            from alembic import command
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            if revision != EXPECTED_MIGRATION:
                raise RuntimeError("Unexpected applied migration revision")
            for table in EXPECTED_TABLES:
                present = connection.execute(
                    text("SELECT to_regclass(:name)"), {"name": "public." + table}
                ).scalar_one()
                if present is None:
                    raise RuntimeError("An expected RESQNET table is missing")
        print("SUCCESS: RESQNET staging schema migrated and verified")
        return 0
    except Exception as exc:
        # Never print DB-API exceptions, which can include connection details.
        if isinstance(exc, RuntimeError):
            print(f"STOP: {exc}")
        else:
            print(f"STOP: Staging operation failed ({type(exc).__name__}); details withheld")
        return 1
    finally:
        if old_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_url
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
