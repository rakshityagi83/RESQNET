"""No real DB access: safety regression tests for staging snapshot upgrade."""
from types import SimpleNamespace

import pytest

import upgrade_neon_staging_snapshot as target


class Connection:
    def __init__(self, database="neondb", schema="public",
                 revision=target.OLD_REVISION, missing=None, new_table=False):
        self.database = database
        self.schema = schema
        self.revision = revision
        self.missing = missing
        self.new_table = new_table

    def execute(self, statement, params=None):
        sql = str(statement)
        if sql == "SELECT current_database(), current_schema()":
            return SimpleNamespace(one=lambda: (self.database, self.schema))
        if sql == "SELECT version_num FROM alembic_version":
            return SimpleNamespace(scalar_one=lambda: self.revision)
        if sql == "SELECT to_regclass(:name)":
            name = params["name"].removeprefix("public.")
            present = self.new_table if name == target.NEW_TABLE else name != self.missing
            return SimpleNamespace(scalar_one=lambda: name if present else None)
        raise AssertionError(f"Unexpected SQL query {sql}")


def test_migration_head_is_expected():
    target.migration_config()


def test_preflight_accepts_existing_staging_schema():
    assert target.preflight(Connection()) == target.OLD_REVISION
    assert target.preflight(Connection(
        revision=target.NEW_REVISION, new_table=True
    )) == target.NEW_REVISION


@pytest.mark.parametrize("bad", [
    {"database": "resqnet_prod"},
    {"schema": "other"},
    {"revision": "8f27c4b19d62"},
    {"missing": "user_sessions"},
    {"new_table": True},
    {"revision": target.NEW_REVISION, "new_table": False},
])
def test_preflight_fails_closed_on_wrong_schema(bad):
    with pytest.raises(RuntimeError):
        target.preflight(Connection(**bad))


def test_hidden_url_and_explicit_confirmation(monkeypatch, capsys):
    raw = ("postgresql://user:password@"
           "ep-misty-pine-bivf7arm.c-5.ap-southeast-1.aws.neon.tech/neondb")
    class FakeContext:
        def __enter__(self):
            return Connection()
        def __exit__(self, *args):
            return False

    fake_engine = SimpleNamespace(begin=lambda: FakeContext(), dispose=lambda: None)
    monkeypatch.setattr(target, "create_engine", lambda *args, **kwargs: fake_engine)
    monkeypatch.setattr(target.getpass, "getpass", lambda *args: raw)
    monkeypatch.setattr("builtins.input", lambda *args: "CANCEL")
    from unittest.mock import patch
    with patch.dict(target.sys.modules) as modules:
        for name in ("database", "main", "models", "account_service"):
            modules.pop(name, None)
        assert target.main(["--migrate"]) == 1
    output = capsys.readouterr().out
    assert "CANCELLED" in output
    assert "password" not in output
    assert target.STAGING_HOST in output


def test_migration_requires_exact_known_neon_host(monkeypatch, capsys):
    from unittest.mock import patch
    monkeypatch.setattr(target.getpass, "getpass", lambda *_: (
        "postgresql://user:password@ep-other.c-5.ap-southeast-1.aws.neon.tech/neondb"
    ))
    with patch.dict(target.sys.modules) as modules:
        for name in ("database", "main", "models", "account_service"):
            modules.pop(name, None)
        assert target.main(["--check"]) == 1
    assert "Unsafe staging" in capsys.readouterr().out


def test_pg_override_rejected_before_url_prompt(monkeypatch):
    from unittest.mock import patch
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    with patch.dict(target.sys.modules) as modules:
        for name in ("database", "main", "models", "account_service"):
            modules.pop(name, None)
        with patch.object(target.getpass, "getpass") as prompt:
            assert target.main(["--check"]) == 1
            prompt.assert_not_called()
