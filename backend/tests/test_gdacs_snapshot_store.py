"""Offline tests of durable verified snapshots; no real PostgreSQL required."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import gdacs_snapshot_store as store


def test_validation_refuses_old_future_untrusted_and_malformed_snapshots():
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    event = {"id": "GDACS-WF-23", "source": "GDACS"}
    assert store.snapshot_from_record(now - timedelta(hours=1), [event], now=now)["age_seconds"] == 3600
    assert store.snapshot_from_record(now, [], now=now)["total_events"] == 0
    for timestamp in [
        now - timedelta(days=2), now + timedelta(seconds=1),
        datetime(2026, 12, 3, 11, 0),
    ]:
        assert store.snapshot_from_record(timestamp, [event], now=now) is None
    for incidents in [None, {}, [{"source": "other", "id": "x"}], [{"source": "GDACS"}], ["bad"]]:
        assert store.snapshot_from_record(now, incidents, now=now) is None


def test_read_only_result_does_not_mutate_storage():
    now = datetime.now(timezone.utc)
    original = [{"id": "GDACS-WF-8", "source": "GDACS", "location": "India"}]
    result = store.snapshot_from_record(now, original, now=now)
    result["incidents"][0]["location"] = "changed"
    assert original[0]["location"] == "India"
    assert result["current"] is False


def test_unmigrated_schema_never_writes(monkeypatch):
    statements = []

    class Connection:
        def execute(self, statement, *args):
            statements.append(str(statement))
            return SimpleNamespace(scalar_one=lambda: "b7a1c9e2064d")

    class Context:
        def __enter__(self):
            return Connection()
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(store, "engine", SimpleNamespace(begin=lambda: Context()))
    assert store.persist_verified_snapshot([], datetime.now(timezone.utc)) is False
    assert statements == ["SELECT version_num FROM alembic_version"]


def test_unmigrated_schema_never_reads_snapshot_table(monkeypatch):
    statements = []

    class Connection:
        def execute(self, statement):
            statements.append(str(statement))
            return SimpleNamespace(scalar_one=lambda: "b7a1c9e2064d")

    class Context:
        def __enter__(self):
            return Connection()
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(store, "engine", SimpleNamespace(connect=lambda: Context()))
    assert store.get_persisted_snapshot() is None
    assert statements == ["SELECT version_num FROM alembic_version"]


def test_store_refuses_unverified_records():
    with pytest.raises(ValueError):
        store.persist_verified_snapshot(
            [{"source": "other", "id": "x"}], datetime.now(timezone.utc)
        )
    with pytest.raises(ValueError):
        store.persist_verified_snapshot([], datetime.utcnow())


def test_database_upsert_is_monotonic(monkeypatch):
    statements = []
    now = datetime.now(timezone.utc)

    class Connection:
        def execute(self, statement, *args):
            statements.append(statement)
            return SimpleNamespace(scalar_one=lambda: store.SNAPSHOT_REVISION)

    class Context:
        def __enter__(self):
            return Connection()
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(store, "engine", SimpleNamespace(begin=lambda: Context()))
    assert store.persist_verified_snapshot(
        [{"source": "GDACS", "id": "GDACS-WF-7"}], now
    ) is True
    assert len(statements) == 2
    from sqlalchemy.dialects import postgresql
    sql = str(statements[1].compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT" in sql
    assert "WHERE gdacs_verified_snapshots.verified_at <= excluded.verified_at" in sql
