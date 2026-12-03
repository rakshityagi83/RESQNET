"""Guarded, one-time additive snapshot migration for the existing Neon staging DB.

Use --check before --migrate. Never outputs credentials. Staging-only.
"""
import argparse
import getpass
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from provision_neon_staging_admin import verified_staging_url, STAGING_HOST

OLD_REVISION = "b7a1c9e2064d"
NEW_REVISION = "c21f07e9a4bd"
STAGING_DATABASE = "neondb"
FORBIDDEN_PG_ENV = (
    "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGHOST", "PGPORT",
    "PGDATABASE", "PGUSER", "PGOPTIONS", "PGSSLMODE", "PGSSLROOTCERT",
)
STAGING_TABLES = (
    "warehouses", "inventory", "allocations", "users", "user_sessions",
    "login_rate_limits", "ai_analysis_quotas",
)
NEW_TABLE = "gdacs_verified_snapshots"


def migration_config():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config(str(Path(__file__).resolve().parent / "alembic.ini"))
    if ScriptDirectory.from_config(cfg).get_heads() != [NEW_REVISION]:
        raise RuntimeError("Unexpected local Alembic migration head")
    return cfg


def preflight(conn):
    """Verify exact DB identity and schema without changing existing records."""
    database, schema = conn.execute(
        text("SELECT current_database(), current_schema()")
    ).one()
    if (database, schema) != (STAGING_DATABASE, "public"):
        raise RuntimeError("Wrong database or schema; migration stopped")

    revision = conn.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalar_one()
    if revision not in (OLD_REVISION, NEW_REVISION):
        raise RuntimeError("Unexpected Alembic revision; migration stopped")

    for table in STAGING_TABLES:
        if conn.execute(
            text("SELECT to_regclass(:name)"),
            {"name": "public." + table},
        ).scalar_one() is None:
            raise RuntimeError("Required staging table missing; migration stopped")

    found_new_table = conn.execute(
        text("SELECT to_regclass(:name)"),
        {"name": "public." + NEW_TABLE},
    ).scalar_one()

    if revision == OLD_REVISION and found_new_table is not None:
        raise RuntimeError("Untracked snapshot table exists; migration stopped")
    if revision == NEW_REVISION and found_new_table is None:
        raise RuntimeError("Migrated schema missing snapshot table")
    return revision


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Guarded existing Neon staging GDACS snapshot migration"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--migrate", action="store_true")
    args = parser.parse_args(argv)

    if "database" in sys.modules or "main" in sys.modules:
        print("STOP: Run from a fresh, standalone Python process")
        return 1

    if any(os.getenv(name) for name in FORBIDDEN_PG_ENV):
        print("STOP: PostgreSQL connection overrides detected")
        return 1

    print("Enter the DIRECT Neon staging connection string privately.")
    print("Input is hidden. Never paste the connection string into chat or Git.")
    try:
        url = verified_staging_url(
            getpass.getpass("Direct Neon staging URL (hidden): ")
        )
    except ValueError:
        print("STOP: Unsafe staging connection destination")
        return 1
    print("Verified target database:", STAGING_DATABASE)
    print("Verified TLS: hostname validation enabled")
    print("Verified host:", STAGING_HOST)

    engine = None
    previous_url = os.environ.get("DATABASE_URL")
    try:
        cfg = migration_config()
        engine = create_engine(
            url, poolclass=NullPool, connect_args={"connect_timeout": 10},
        )
        if args.check:
            with engine.connect() as conn:
                conn.execute(text("SET TRANSACTION READ ONLY"))
                revision = preflight(conn)
                print("PASS: Current revision:", revision)
                print("CHECK COMPLETE: No database writes")
            return 0

        with engine.begin() as conn:
            revision = preflight(conn)
            if revision == NEW_REVISION:
                print("ALREADY MIGRATED: No changes")
                return 0
            print("Add one table only: public.gdacs_verified_snapshots")
            confirm = input(
                "Type exactly 'UPGRADE resqnet-staging gdacs' to proceed: "
            ).strip()
            if confirm != "UPGRADE resqnet-staging gdacs":
                print("CANCELLED: No schema changes")
                return 1

            os.environ["DATABASE_URL"] = url.render_as_string(
                hide_password=False
            )
            cfg.attributes["connection"] = conn
            from alembic import command
            command.upgrade(cfg, NEW_REVISION)

            if preflight(conn) != NEW_REVISION:
                raise RuntimeError("Post-migration schema verification failed")

        print("SUCCESS: Additive staging snapshot migration committed")
        return 0
    except Exception as error:
        # Do not expose DB-API error messages that may include connection details.
        if isinstance(error, RuntimeError):
            print("STOP:", str(error))
        else:
            print("STOP: Migration or connection failed:", type(error).__name__)
        return 1
    finally:
        if previous_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_url
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
