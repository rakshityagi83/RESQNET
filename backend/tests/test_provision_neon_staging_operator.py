"""Offline tests; no Neon credentials, network or database access."""

import sys
from unittest.mock import MagicMock, patch

import pytest

import provision_neon_staging_operator as operator

DIRECT_URL = (
    "postgresql://u:fake-pass@"
    "ep-misty-pine-bivf7arm.c-5.ap-southeast-1.aws.neon.tech/neondb"
    "?sslmode=require"
)
ADMIN = ("resqnet_staging_admin", "admin", True)
OPERATOR = ("resqnet_staging_operator", "operator", True)


def fake_roster(records, count=None):
    connection = MagicMock()
    connection.execute.return_value.all.return_value = records
    return connection, len(records) if count is None else count


def test_exact_rosters_are_accepted(monkeypatch):
    for records, expected in [([ADMIN], "ready"), ([ADMIN, OPERATOR], "already-created")]:
        connection, count = fake_roster(records)
        monkeypatch.setattr(operator, "preflight", lambda _: count)
        assert operator.account_state(connection) == expected
        assert "SELECT username, role, is_active" in str(connection.execute.call_args.args[0])


@pytest.mark.parametrize("records", [
    [], [OPERATOR], [("somebody_else", "admin", True)],
    [("resqnet_staging_admin", "operator", True)],
    [("resqnet_staging_admin", "admin", False)],
    [ADMIN, ("other", "operator", True)],
    [ADMIN, ("resqnet_staging_operator", "admin", True)],
])
def test_any_unexpected_roster_fails_closed(monkeypatch, records):
    connection, count = fake_roster(records)
    monkeypatch.setattr(operator, "preflight", lambda _: count)
    with pytest.raises(RuntimeError, match="Unexpected staging users"):
        operator.account_state(connection)


def test_inconsistent_roster_count_fails_closed(monkeypatch):
    connection, _ = fake_roster([ADMIN])
    monkeypatch.setattr(operator, "preflight", lambda _: 2)
    with pytest.raises(RuntimeError, match="count changed"):
        operator.account_state(connection)


def test_no_override_target_accepted(monkeypatch):
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    with patch.object(operator.getpass, "getpass") as prompt:
        assert operator.main(["--check"]) == 1
        prompt.assert_not_called()


def test_password_never_accepted_without_confirmation():
    with patch.object(operator, "private_input", side_effect=["long-new-secret-pass", "different-long-pass"]):
        with pytest.raises(ValueError, match="do not match"):
            operator.read_operator_password()


def run_mocked(mode, *, roster="ready", secret=None, confirm=None):
    engine = MagicMock()
    conn = MagicMock()
    engine.connect.return_value.__enter__.return_value = conn
    engine.begin.return_value.__enter__.return_value = conn
    conn.execute.return_value.scalar_one.return_value = 15
    with patch.dict(sys.modules) as modules:
        for key in ("database", "main", "models", "account_service"):
            modules.pop(key, None)
        with patch.object(operator, "verified_staging_url", return_value=MagicMock()), \
             patch.object(operator, "create_engine", return_value=engine), \
             patch.object(operator, "account_state", return_value=roster), \
             patch.object(operator, "private_input", return_value=DIRECT_URL), \
             patch.object(operator, "read_operator_password", return_value=secret or "long-unique-staging-password"), \
             patch("builtins.input", return_value=confirm):
            return operator.main([mode]), engine, conn


def test_check_is_read_only(capsys):
    result, engine, conn = run_mocked("--check")
    assert result == 0
    engine.begin.assert_not_called()
    assert [str(x.args[0]) for x in conn.execute.call_args_list] == ["SET TRANSACTION READ ONLY"]
    assert "No data modified" in capsys.readouterr().out


def test_refuses_operator_if_already_present(capsys):
    result, engine, conn = run_mocked("--create-operator", roster="already-created")
    assert result == 1
    engine.begin.assert_not_called()
    assert "already exists" in capsys.readouterr().out


def test_wrong_confirmation_never_writes(capsys):
    result, engine, conn = run_mocked("--create-operator", confirm="create resqnet staging operator")
    assert result == 1
    engine.begin.assert_not_called()
    assert "CANCELLED" in capsys.readouterr().out


def test_creation_writes_only_one_operator_and_hashes(capsys):
    result, engine, conn = run_mocked(
        "--create-operator", confirm=operator.CONFIRM_PHRASE,
        secret="test-very-long-unique-password",
    )
    assert result == 0
    sql = [str(call.args[0]) for call in conn.execute.call_args_list]
    assert sum("INSERT INTO public.users" in statement for statement in sql) == 1
    assert sum("LOCK TABLE public.users" in statement for statement in sql) == 1
    insert = next(c for c in conn.execute.call_args_list if "INSERT INTO public.users" in str(c.args[0]))
    assert insert.args[1]["username"] == operator.OPERATOR_USERNAME
    assert insert.args[1]["password_hash"].startswith("$argon2id$")
    assert "test-very-long-unique-password" not in capsys.readouterr().out
