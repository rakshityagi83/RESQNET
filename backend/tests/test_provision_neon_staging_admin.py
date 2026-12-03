"""Offline safety tests: never contact Neon or a local PostgreSQL server."""

import sys
from unittest.mock import MagicMock, patch

import pytest

import provision_neon_staging_admin as staging


RAW_URL = (
    "postgresql://neondb_owner:secret@"
    "ep-misty-pine-bivf7arm.c-5.ap-southeast-1.aws.neon.tech/neondb"
    "?sslmode=require"
)


def test_exact_staging_host_and_verified_tls_required():
    url = staging.verified_staging_url(RAW_URL)
    assert url.host == staging.STAGING_HOST
    assert url.query["sslmode"] == "verify-full"
    assert url.query["sslrootcert"]

    for unsafe_url in [
        RAW_URL.replace("ep-misty-pine-bivf7arm", "ep-other-project"),
        RAW_URL.replace("neondb", "resqnet_db"),
        RAW_URL.replace(".neon.tech", "-pooler.neon.tech"),
        RAW_URL.replace("sslmode=require", "sslmode=disable"),
        "postgresql://postgres:p@127.0.0.1:5432/resqnet_db",
    ]:
        with pytest.raises(ValueError):
            staging.verified_staging_url(unsafe_url)


class FakeConnection:
    def __init__(self, *, database="neondb", schema="public",
                 revision="b7a1c9e2064d", isolation="read committed",
                 missing_table=None, count=0):
        self.database = database
        self.schema = schema
        self.revision = revision
        self.isolation = isolation
        self.missing_table = missing_table
        self.count = count
        self.seen = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.seen.append(sql)
        result = MagicMock()
        if "current_database()" in sql:
            result.one.return_value = (self.database, self.schema, "neondb_owner")
        elif "alembic_version" in sql:
            result.scalar_one.return_value = self.revision
        elif "SHOW transaction_isolation" in sql:
            result.scalar_one.return_value = self.isolation
        elif "to_regclass" in sql:
            table_name = (params or {}).get("table_name")
            snapshot_absent = (
                table_name == "public." + staging.SNAPSHOT_TABLE
                and self.revision == staging.PRE_SNAPSHOT_REVISION
            )
            result.scalar_one.return_value = (
                None if (
                    table_name == "public." + str(self.missing_table)
                    or snapshot_absent
                ) else "exists"
            )
        elif "count(*) FROM public.users" in sql:
            result.scalar_one.return_value = self.count
        else:
            raise AssertionError("Unexpected SQL: " + sql)
        return result


@pytest.mark.parametrize("kwargs", [
    {"database": "resqnet_db"},
    {"schema": "other"},
    {"revision": "invalid"},
    {"isolation": "serializable"},
    {"missing_table": "users"},
])
def test_database_preflight_fail_closed(kwargs):
    with pytest.raises(RuntimeError):
        staging.preflight(FakeConnection(**kwargs))


def test_upgraded_preflight_requires_snapshot_table():
    upgraded = FakeConnection(revision=staging.EXPECTED_MIGRATION)
    assert staging.preflight(upgraded) == 0
    missing = FakeConnection(
        revision=staging.EXPECTED_MIGRATION,
        missing_table=staging.SNAPSHOT_TABLE,
    )
    with pytest.raises(RuntimeError, match="Required staging table"):
        staging.preflight(missing)


def test_valid_preflight_contains_only_selects_and_show():
    conn = FakeConnection(count=0)
    assert staging.preflight(conn) == 0
    assert all(query.startswith(("SELECT ", "SHOW ")) for query in conn.seen)


def _main_with_fake_connection(monkeypatch, *, count=0, confirm=None, getpass_values=None, mode="--check"):
    engine = MagicMock()
    conn = MagicMock()
    engine.connect.return_value.__enter__.return_value = conn
    engine.begin.return_value.__enter__.return_value = conn
    conn.execute.return_value.scalar_one.return_value = 71
    with patch.dict(sys.modules) as mods:
        for name in ("database", "main", "models", "account_service"):
            mods.pop(name, None)
        with patch.object(staging, "create_engine", return_value=engine), \
                patch.object(staging, "preflight", return_value=count), \
                patch.object(staging.getpass, "getpass", side_effect=[RAW_URL] + (getpass_values or [])), \
                patch("builtins.input", return_value=confirm):
            outcome = staging.main([mode])
    return outcome, conn, engine


def test_check_mode_never_writes(monkeypatch, capsys):
    outcome, conn, engine = _main_with_fake_connection(monkeypatch)
    assert outcome == 0
    assert "No data modified" in capsys.readouterr().out
    assert [str(c.args[0]) for c in conn.execute.call_args_list] == ["SET TRANSACTION READ ONLY"]
    engine.begin.assert_not_called()


def test_existing_users_prevent_create(monkeypatch, capsys):
    result, conn, engine = _main_with_fake_connection(monkeypatch, count=1, mode="--create-admin")
    assert result == 1
    engine.begin.assert_not_called()
    assert "refusing" in capsys.readouterr().out


def test_absent_confirmation_prevents_create(monkeypatch, capsys):
    result, conn, engine = _main_with_fake_connection(
        monkeypatch, mode="--create-admin", confirm="no",
        getpass_values=["correct horse battery staple", "correct horse battery staple"],
    )
    assert result == 1
    engine.begin.assert_not_called()
    assert "CANCELLED" in capsys.readouterr().out


def test_mismatched_password_prevents_create(monkeypatch):
    result, conn, engine = _main_with_fake_connection(
        monkeypatch, mode="--create-admin", confirm=staging.CONFIRM_PHRASE,
        getpass_values=["correct horse battery staple", "wrong password for test"],
    )
    assert result == 1
    engine.begin.assert_not_called()


def test_exact_confirmation_inserts_only_initial_admin(monkeypatch, capsys):
    result, conn, engine = _main_with_fake_connection(
        monkeypatch, mode="--create-admin", confirm=staging.CONFIRM_PHRASE,
        getpass_values=["correct horse battery staple", "correct horse battery staple"],
    )
    assert result == 0
    sql = [str(call.args[0]) for call in conn.execute.call_args_list]
    assert sum("INSERT INTO public.users" in s for s in sql) == 1
    assert sum("LOCK TABLE public.users" in s for s in sql) == 1
    inserts = [call for call in conn.execute.call_args_list if "INSERT INTO public.users" in str(call.args[0])]
    assert inserts[0].args[1]["username"] == staging.ADMIN_USERNAME
    assert inserts[0].args[1]["password_hash"].startswith("$argon2id$")
    assert "correct horse battery staple" not in capsys.readouterr().out


def test_pg_routing_overrides_rejected(monkeypatch):
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    with patch.object(staging.getpass, "getpass") as prompt:
        assert staging.main(["--check"]) == 1
        prompt.assert_not_called()
