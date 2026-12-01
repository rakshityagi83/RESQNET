"""Create exactly one operator in the already-initialized RESQNET Neon staging DB.

Read-only --check or explicit-confirmation --create-operator. No local or
production database operations; never prints/stores credentials.
"""

import argparse
import getpass
import os
import sys
import warnings
from getpass import GetPassWarning

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from provision_neon_staging_admin import (
    ADMIN_USERNAME,
    STAGING_HOST,
    preflight,
    verified_staging_url,
)

OPERATOR_USERNAME = "resqnet_staging_operator"
CONFIRM_PHRASE = "CREATE RESQNET STAGING OPERATOR"
FORBIDDEN_PG_ENV = (
    "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGHOST", "PGPORT",
    "PGDATABASE", "PGUSER", "PGOPTIONS", "PGSSLMODE", "PGSSLROOTCERT",
)


def account_state(connection):
    """Verify the *entire* user roster; reject unexpected accounts/roles."""
    expected_count = preflight(connection)
    records = [tuple(record) for record in connection.execute(text(
        "SELECT username, role, is_active FROM public.users ORDER BY username"
    )).all()]

    if len(records) != expected_count:
        raise RuntimeError("Staging user count changed during verification")

    admin = (ADMIN_USERNAME, "admin", True)
    operator = (OPERATOR_USERNAME, "operator", True)
    if records == [admin]:
        return "ready"
    if records == [admin, operator]:
        return "already-created"
    raise RuntimeError("Unexpected staging users; refusing operator provisioning")


def private_input(message):
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        return getpass.getpass(message)


def read_operator_password():
    password = private_input("New staging operator password (hidden): ")
    confirmation = private_input("Confirm staging operator password (hidden): ")
    if password != confirmation:
        raise ValueError("Passwords do not match")
    if not 16 <= len(password) <= 128:
        raise ValueError("Use a new, unique password of 16-128 characters")
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Invalid password encoding") from None
    return password


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Verify or create one RESQNET Neon staging operator",
        allow_abbrev=False,
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="read-only preflight")
    action.add_argument("--create-operator", action="store_true", help="create one staging operator")
    args = parser.parse_args(argv)

    if any(name in sys.modules for name in (
        "database", "main", "models", "account_service"
    )):
        print("STOP: Run as a fresh standalone Python process")
        return 1
    if any(os.getenv(name) for name in FORBIDDEN_PG_ENV):
        print("STOP: PostgreSQL connection overrides detected. Use a clean terminal")
        return 1

    print("Paste the DIRECT Neon connection string for the resqnet-staging project.")
    print("The URL is hidden and is never written to disk or environment variables.")
    try:
        url = verified_staging_url(private_input("Neon staging URL (hidden): "))
    except (ValueError, EOFError, KeyboardInterrupt, GetPassWarning):
        print("STOP: Invalid staging URL or secure input unavailable")
        return 1

    print("Approved host:", STAGING_HOST)
    print("Database: neondb; TLS: verify-full")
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
                connection.execute(text("SET TRANSACTION READ ONLY"))
                status = account_state(connection)

        print("PASS: Exact staging database, migration, tables and user roster verified")
        print("Operator account status:", "absent" if status == "ready" else "already exists")
        if args.check:
            print("CHECK COMPLETE: No data modified")
            return 0

        if status != "ready":
            print("STOP: Operator account already exists; no changes made")
            return 1

        try:
            password = read_operator_password()
            confirmation = input(
                f"Type exactly '{CONFIRM_PHRASE}' to create the account: "
            ).strip()
        except (ValueError, EOFError, KeyboardInterrupt, GetPassWarning) as exc:
            print("STOP:", str(exc) if isinstance(exc, ValueError) else "Input cancelled")
            return 1
        if confirmation != CONFIRM_PHRASE:
            print("CANCELLED: No account created")
            return 1

        from passwords import hash_password
        password_hash = hash_password(password)
        del password

        with engine.begin() as connection:
            connection.execute(text(
                "LOCK TABLE public.users IN SHARE ROW EXCLUSIVE MODE"
            ))
            if account_state(connection) != "ready":
                raise RuntimeError("User roster changed; refusing account creation")
            user_id = connection.execute(text(
                "INSERT INTO public.users (username, password_hash, role, is_active) "
                "VALUES (:username, :password_hash, 'operator', true) RETURNING id"
            ), {"username": OPERATOR_USERNAME, "password_hash": password_hash}).scalar_one()

        print("SUCCESS: One Neon staging operator created")
        print("Username:", OPERATOR_USERNAME)
        print("User ID:", user_id)
        print("Existing admin account unchanged; no local or production writes")
        return 0
    except (SQLAlchemyError, RuntimeError, ValueError, OSError) as exc:
        if isinstance(exc, RuntimeError):
            print("STOP:", str(exc))
        else:
            print("STOP: Staging operator operation failed (details withheld)")
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
