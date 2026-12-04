"""Deterministic tests for process-local and privacy-safe GDACS counters."""
import logging
from datetime import datetime, timedelta, timezone

from gdacs_monitoring import GdacsTelemetry


def clock():
    now = [datetime(2026, 12, 4, tzinfo=timezone.utc)]
    mono = [0.0]
    return GdacsTelemetry(clock=lambda: now[0],
                          monotonic=lambda: mono[0]), now, mono


def test_unknown_until_verified_attempt():
    monitor, _, mono = clock()
    mono[0] = 50
    state = monitor.status()
    assert state["feed_state"] == "unknown"
    assert state["uptime_seconds"] == 50
    assert state["counters"]["fetch_successes"] == 0


def test_retries_and_cache_hit_success():
    monitor, _, _ = clock()
    monitor.cache_hit()
    monitor.fetched(attempts=2, duration_ms=200, recovered=True)
    state = monitor.status()
    assert state["feed_state"] == "healthy"
    assert state["consecutive_failures"] == 0
    assert state["counters"]["cache_hits"] == 1
    assert state["counters"]["upstream_attempts"] == 2
    assert state["counters"]["retry_recoveries"] == 1
    assert state["last_success_at"].endswith("Z")


def test_repeated_failures_alert_once_then_success_recovers(caplog):
    monitor, now, _ = clock()
    with caplog.at_level(logging.ERROR, logger="resqnet.gdacs.monitoring"):
        for _ in range(4):
            now[0] += timedelta(seconds=60)
            monitor.failed(attempts=2, duration_ms=140,
                           category="sensitive-value")
    state = monitor.status()
    assert state["feed_state"] == "alert"
    assert state["last_failure_category"] == "invalid_payload"
    assert state["counters"]["fetch_failures"] == 4
    assert caplog.text.count("gdacs_repeated_failure_alert") == 1
    assert "sensitive-value" not in caplog.text
    monitor.fetched(attempts=1, duration_ms=90, recovered=False)
    assert monitor.status()["feed_state"] == "healthy"
    assert monitor.status()["alert_active"] is False


def test_slow_fetch_and_storage_errors(caplog):
    monitor, _, _ = clock()
    with caplog.at_level(logging.WARNING, logger="resqnet.gdacs.monitoring"):
        monitor.fetched(attempts=2, duration_ms=12345.1, recovered=True)
    monitor.storage_failed("read")
    monitor.storage_failed("write")
    state = monitor.status()
    assert "gdacs_slow_fetch duration_ms=12345 attempts=2" in caplog.text
    assert state["counters"]["snapshot_read_failures"] == 1
    assert state["counters"]["snapshot_write_failures"] == 1


def test_old_success_without_subsequent_probe_is_unverified_not_healthy():
    monitor, now, monotonic = clock()
    monitor.fetched(attempts=1, duration_ms=70, recovered=False)
    monotonic[0] += 901
    state = monitor.status()
    assert state["feed_state"] == "unverified"
    assert state["alert_active"] is False
    assert state["last_success_age_seconds"] == 901
    assert state["counters"]["fetch_failures"] == 0
