"""One-time, guarded creation of the initial RESQNET Neon staging admin.

The only supported writable action creates exactly one admin when public.users
is empty. No credentials are taken from arguments, printed, or written to disk.
Run only as a fresh standalone process, never from the running API.
"""

import argparse
import getpass
import os
import re
import sys
import warnings
from getpass import GetPassWarning

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from migrate_neon_staging import (
    EXPECTED_DATABASE,
    EXPECTED_MIGRATION,
    EXPECTED_TABLES,
    safe_neon_url,
)

STAGING_HOST = "ep-misty-pine-bivf7arm.c-5.ap-southeast-1.aws.neon.tech"
PRE_SNAPSHOT_REVISION = "b7a1c9e2064d"
SNAPSHOT_TABLE = "gdacs_verified_snapshots"
ADMIN_USERNAME = "resqnet_staging_admin"
CONFIRM_PHRASE = "CREATE RESQNET STAGING ADMIN"


def verified_staging_url(raw):
    """Require the exact known staging host, direct endpoint, and verified TLS."""
    try:
        url = safe_neon_url(raw)
    except (ValueError, TypeError):
        raise ValueError("Unsafe staging connection URL") from None
    if url.host != STAGING_HOST or url.database != EXPECTED_DATABASE:
        raise ValueError("Not the approved RESQNET Neon staging endpoint")
    return url


def preflight(conn):
    """Inspect remote identity and all schema invariants, without writes."""
    identity = conn.execute(text(
        "SELECT current_database(), current_schema(), current_user"
    )).one()
    if identity[0] != EXPECTED_DATABASE or identity[1] != "public" or not identity[2]:
        raise RuntimeError("Unexpected database identity or schema")

    revision = conn.execute(text(
        "SELECT version_num FROM public.alembic_version"
    )).scalar_one()
    if revision not in (PRE_SNAPSHOT_REVISION, EXPECTED_MIGRATION):
        raise RuntimeError("Neon staging schema revision does not match")

    isolation = conn.execute(text("SHOW transaction_isolation")).scalar_one()
    if isolation.lower() != "read committed":
        raise RuntimeError("Unexpected transaction isolation")

    for table in EXPECTED_TABLES:
        if table == SNAPSHOT_TABLE and revision == PRE_SNAPSHOT_REVISION:
            continue
        present = conn.execute(
            text("SELECT to_regclass(:table_name)"),
            {"table_name": "public." + table},
        ).scalar_one()
        if present is None:
            raise RuntimeError("Required staging table missing")

    if revision == PRE_SNAPSHOT_REVISION and conn.execute(
        text("SELECT to_regclass(:table_name)"),
        {"table_name": "public." + SNAPSHOT_TABLE},
    ).scalar_one() is not None:
        raise RuntimeError("Untracked GDACS snapshot table in staging database")

    return conn.execute(text("SELECT count(*) FROM public.users")).scalar_one()


def private_input(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        return getpass.getpass(prompt)


def read_admin_password():
    password = private_input("New staging admin password (hidden): ")
    confirmation = private_input("Confirm staging admin password (hidden): ")
    if password != confirmation:
        raise ValueError("Passwords do not match")
    if not 16 <= len(password) <= 128:
        raise ValueError("Use a unique password of 16-128 characters")
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Invalid password encoding") from None
    return password


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Verify or provision the initial Neon staging admin only",
        allow_abbrev=False,
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="read-only preflight")
    action.add_argument("--create-admin", action="store_true", help="create initial admin after confirmation")
    args = parser.parse_args(argv)

    if any(name in sys.modules for name in ("database", "main", "models", "account_service")):
        print("STOP: Use a fresh standalone Python process")
        return 1

    # Libpq can inherit process-level routing overrides even with a URL host.
    if any(os.getenv(key) for key in (
        "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGHOST", "PGPORT",
        "PGDATABASE", "PGUSER", "PGOPTIONS", "PGSSLMODE", "PGSSLROOTCERT",
    )):
        print("STOP: PostgreSQL environment overrides detected. Use a clean terminal")
        return 1

    print("Use the DIRECT connection string from the resqnet-staging Neon project.")
    print("The URL is hidden. It is never copied to files, environment variables or logs.")
    try:
        url = verified_staging_url(private_input("Neon staging URL (hidden): "))
    except (ValueError, EOFError, KeyboardInterrupt, GetPassWarning):
        print("STOP: Invalid Neon staging URL or secure input unavailable")
        return 1

    print("Approved host:", STAGING_HOST)
    print("Database:", EXPECTED_DATABASE)
    print("TLS: verify-full")
    engine = None
    try:
        engine = create_engine(
            url,
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"connect_timeout": 10},
        )
        with engine.connect() as connection:
            with connection.begin():
                if args.check:
                    connection.execute(text("SET TRANSACTION READ ONLY"))
                count = preflight(connection)

        print("PASS: Exact staging host, database identity, migration and tables verified")
        print("Current staging account count:", count)
        if args.check:
            print("CHECK COMPLETE: No data modified")
            return 0

        if count != 0:
            print("STOP: Staging users already exist; refusing initial admin creation")
            return 1

        try:
            password = read_admin_password()
            confirm = input(f"Type exactly '{CONFIRM_PHRASE}' to create the account: ").strip()
        except (ValueError, EOFError, KeyboardInterrupt, GetPassWarning) as exc:
            print("STOP:", str(exc) if isinstance(exc, ValueError) else "Input cancelled")
            return 1
        if confirm != CONFIRM_PHRASE:
            print("CANCELLED: No account created")
            return 1

        # Delay importing password hashing until after the user approves a write.
        from passwords import hash_password
        pwd_hash = hash_password(password)
        del password
        with engine.begin() as connection:
            # All preflight checks are repeated within the writing transaction.
            preflight(connection)
            connection.execute(text(
                "LOCK TABLE public.users IN SHARE ROW EXCLUSIVE MODE"
            ))
            if preflight(connection) != 0:
                raise RuntimeError("Users changed since preflight; aborting")
            user_id = connection.execute(text(
                "INSERT INTO public.users (username, password_hash, role, is_active) "
                "VALUES (:username, :password_hash, 'admin', true) RETURNING id"
            ), {"username": ADMIN_USERNAME, "password_hash": pwd_hash}).scalar_one()

        print("SUCCESS: One staging-only admin created")
        print("Username:", ADMIN_USERNAME)
        print("User ID:", user_id)
        print("No local or production RESQNET account was modified")
        return 0
    except (SQLAlchemyError, RuntimeError, ValueError, OSError) as exc:
        # Never echo DBAPI errors because some contain connection parameters.
        if isinstance(exc, RuntimeError):
            print("STOP:", str(exc))
        else:
            print("STOP: Provisioning failed (details withheld)")
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
