"""Create a role-specific account ONLY in the localhost RESQNET dev DB."""

import argparse
import warnings

from getpass import getpass, GetPassWarning

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from development_auth_app import (
    validate_development_settings,
    verify_development_database,
)


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage()
        self.exit(2, "STOP: Invalid arguments. Use --help for options.\n")


def main(argv=None):
    parser = SafeArgumentParser(
        description="Create an account in the localhost RESQNET development DB",
        allow_abbrev=False,
    )
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", required=True, choices=["admin", "operator"])
    args = parser.parse_args(argv)

    load_dotenv()

    import os
    try:
        url = validate_development_settings(os.getenv("DATABASE_URL"))
    except RuntimeError:
        print("STOP: Unsafe or incomplete development authentication configuration")
        return 1

    from account_service import create_user, normalize_username

    try:
        username = normalize_username(args.username)
    except ValueError:
        print("STOP: Invalid username")
        return 1

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("Enter account password: ")
            confirmation = getpass("Confirm account password: ")
    except (GetPassWarning, EOFError, KeyboardInterrupt):
        print("STOP: Secure password entry cancelled")
        return 1

    if password != confirmation:
        print("STOP: Passwords do not match")
        return 1

    if not 12 <= len(password) <= 128:
        print("STOP: Password must contain 12-128 characters")
        return 1

    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        print("STOP: Invalid password encoding")
        return 1

    engine = None
    try:
        engine = create_engine(
            url,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={
                "connect_timeout": 5,
                "hostaddr": "127.0.0.1",
                "options": "-c search_path=public",
            },
        )
        with Session(engine) as db:
            with db.begin():
                verify_development_database(db)
                user = create_user(
                    db, username=username, password=password, role=args.role
                )
                user_id = user.id

        print("Account created successfully")
        print("User ID:", user_id)
        print("Username:", username)
        print("Role:", args.role)
        return 0
    except (SQLAlchemyError, ValueError, RuntimeError):
        print("STOP: Account creation failed; inspect configuration and DB state")
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
