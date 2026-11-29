"""Offline tests: no Neon account, network, or local Postgres access required."""

from unittest.mock import MagicMock, patch

import pytest
import migrate_neon_staging as migration


@pytest.mark.parametrize("raw", [
    "postgresql://u:p@localhost:5432/neondb?sslmode=require",
    "postgresql://u:p@ep-safe-pooler.ap-southeast-1.aws.neon.tech/neondb",
    "postgresql://u:p@ep-safe.ap-southeast-1.aws.neon.tech/resqnet_db",
    "postgresql://u:p@ep-safe.ap-southeast-1.aws.neon.tech/neondb?sslmode=disable",
    "postgresql://u:p@ep-safe.ap-southeast-1.aws.neon.tech/neondb?options=-csearch_path%3Dpublic",
    "postgresql://u:p@ep-safe.ap-southeast-1.aws.neon.tech/neondb?channel_binding=disable",
    "postgresql://u:p@ep-safe.ap-southeast-1.aws.neon.tech:6432/neondb",
    "postgresql://u:p@ep-safe.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&sslrootcert=foo&channel_binding=disable",
    "postgresql://u@ep-safe.ap-southeast-1.aws.neon.tech/neondb",
])
def test_unsafe_db_urls_rejected(raw):
    with pytest.raises(ValueError):
        migration.safe_neon_url(raw)


def test_direct_url_upgrades_tls_and_driver():
    url = migration.safe_neon_url(
        "postgresql://user:p%40ss@ep-safe.ap-southeast-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    assert url.drivername == "postgresql+psycopg"
    assert url.host == "ep-safe.ap-southeast-1.aws.neon.tech"
    assert url.database == "neondb"
    assert url.port == 5432
    assert url.password == "p@ss"
    assert url.query["sslmode"] == "verify-full"
    assert url.query["sslrootcert"]
    assert "p@ss" not in str(url)


def test_migration_file_has_single_expected_head():
    cfg = migration._migration_config()
    from alembic.script import ScriptDirectory
    assert ScriptDirectory.from_config(cfg).get_heads() == [migration.EXPECTED_MIGRATION]


class FakeConnection:
    def __init__(self, db="neondb", schema="public", revision=None, count=0):
        self.db, self.schema, self.revision, self.count = db, schema, revision, count

    def execute(self, statement):
        sql = str(statement)
        result = MagicMock()
        if "current_database()" in sql:
            result.one.return_value = (self.db, self.schema)
        elif "to_regclass('public.alembic_version')" in sql:
            result.scalar_one.return_value = self.revision
        elif "information_schema.tables" in sql:
            result.scalar_one.return_value = self.count
        else:
            raise AssertionError("Unexpected SQL query")
        return result


@pytest.mark.parametrize("kwargs", [
    {"db": "resqnet_db"},
    {"schema": "other"},
    {"revision": "alembic_version"},
    {"count": 1},
])
def test_preflight_rejects_wrong_or_nonempty_database(kwargs):
    with pytest.raises(RuntimeError):
        migration.check_empty_database(FakeConnection(**kwargs))


def test_read_only_preflight_accepts_empty_database():
    migration.check_empty_database(FakeConnection())


def test_check_mode_never_invokes_alembic_or_changes_environment(monkeypatch, capsys):
    raw = "postgresql://u:password@ep-safe.ap-southeast-1.aws.neon.tech/neondb"
    monkeypatch.setenv("DATABASE_URL", "local-placeholder")
    engine = MagicMock()
    context = MagicMock()
    context.__enter__.return_value = FakeConnection()
    engine.begin.return_value = context
    with patch.dict(migration.sys.modules) as modules:
        modules.pop("database", None)
        modules.pop("main", None)
        with patch.object(migration.getpass, "getpass", return_value=raw), \
             patch.object(migration, "create_engine", return_value=engine):
            assert migration.main(["--check"]) == 0
    assert "No schema changes made" in capsys.readouterr().out
    assert migration.os.environ["DATABASE_URL"] == "local-placeholder"


def test_migrate_without_exact_confirmation_does_not_write(monkeypatch, capsys):
    raw = "postgresql://u:password@ep-safe.ap-southeast-1.aws.neon.tech/neondb"
    engine = MagicMock()
    context = MagicMock()
    context.__enter__.return_value = FakeConnection()
    engine.begin.return_value = context
    with patch.dict(migration.sys.modules) as modules:
        modules.pop("database", None)
        modules.pop("main", None)
        with patch.object(migration.getpass, "getpass", return_value=raw), \
             patch.object(migration, "create_engine", return_value=engine), \
             patch("builtins.input", return_value="No"):
            assert migration.main(["--migrate"]) == 1
    assert "Cancelled: No schema changes made" in capsys.readouterr().out
