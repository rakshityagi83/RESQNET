"""GDACS reliability tests. No network calls and no database writes."""

from datetime import date
import json
import urllib.error

import pytest

import gdacs_service as gdacs


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch):
    monkeypatch.setattr(gdacs, "_CACHE", {
        "incidents": None, "fresh_until": 0.0, "retry_after": 0.0,
        "last_verified_at": None, "last_success_monotonic": None,
    })
    monkeypatch.setattr(gdacs, "_persist_verified_snapshot", lambda *_: False)
    monkeypatch.setattr(gdacs, "_load_persisted_snapshot", lambda: None)


def feature(*, country="India", event_id=42, coords=(77.2, 28.6),
            started="2026-11-20T00:00:00Z", report=None):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": coords},
        "properties": {
            "country": country,
            "eventtype": "WF",
            "eventid": event_id,
            "alertlevel": "Green",
            "name": "Test wildfire",
            "fromdate": started,
            "url": report if report is not None else {"report": "https://example.org/report"},
        },
    }


class FakeResponse:
    def __init__(self, payload):
        self.raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, size=None):
        return self.raw[:size] if size is not None else self.raw


def mock_live(monkeypatch, payload):
    calls = []

    def open_fake(request, timeout):
        assert request.full_url == gdacs.LIVE_URL
        assert timeout == gdacs.LIVE_TIMEOUTS[0]
        calls.append(request)
        return FakeResponse(payload)

    monkeypatch.setattr(gdacs.urllib.request, "urlopen", open_fake)
    return calls


def test_genuine_empty_feature_list_means_zero_incidents(monkeypatch):
    mock_live(monkeypatch, {"features": []})
    assert gdacs.fetch_live_india() == []


def test_non_india_events_can_mean_zero_india_incidents(monkeypatch):
    mock_live(monkeypatch, {"features": [feature(country="Nepal")]})
    assert gdacs.fetch_live_india() == []


def test_live_filter_and_valid_coordinates(monkeypatch):
    mock_live(monkeypatch, {"features": [feature(), feature(country="Nepal")]})
    events = gdacs.fetch_live_india()
    assert len(events) == 1
    assert events[0]["id"] == "GDACS-WF-42"
    assert (events[0]["latitude"], events[0]["longitude"]) == (28.6, 77.2)


@pytest.mark.parametrize("payload", [
    {}, [], {"features": None}, {"features": "not a list"},
    {"features": [None]}, {"features": [{"properties": []}]},
])
def test_broken_feed_is_not_reported_as_zero(monkeypatch, payload):
    mock_live(monkeypatch, payload)
    with pytest.raises(gdacs.GDACSUnavailable, match="temporarily unavailable"):
        gdacs.fetch_live_india()
    assert gdacs._CACHE["incidents"] is None
    assert gdacs._CACHE["retry_after"] > 0


@pytest.mark.parametrize("coords", [
    None, [], ["77", 28.6], [77, float("nan")],
    [181, 28.6], [77, 91], [False, 25],
])
def test_malformed_india_coordinates_fail_closed(monkeypatch, coords):
    mock_live(monkeypatch, {"features": [feature(coords=coords)]})
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()


def test_missing_india_event_id_fails_closed(monkeypatch):
    mock_live(monkeypatch, {"features": [feature(event_id=None)]})
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()


def test_malformed_optional_report_does_not_crash(monkeypatch):
    mock_live(monkeypatch, {"features": [feature(report="unexpected")]})
    assert gdacs.fetch_live_india()[0]["source_url"] is None


def test_cache_reuses_success_and_rejects_stale_data_on_failure(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(gdacs.time, "monotonic", lambda: now[0])
    calls = mock_live(monkeypatch, {"features": [feature()]})
    assert len(gdacs.fetch_live_india()) == 1
    assert len(gdacs.fetch_live_india()) == 1
    assert len(calls) == 1

    now[0] += 121

    def outage(*_, **__):
        raise urllib.error.URLError("provider offline")

    monkeypatch.setattr(gdacs.urllib.request, "urlopen", outage)
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()
    with pytest.raises(gdacs.GDACSUnavailable, match="Retry shortly"):
        gdacs.fetch_live_india()


def test_transport_timeout_gets_one_bounded_retry(monkeypatch):
    timeouts = []

    def flaky(request, timeout):
        timeouts.append(timeout)
        if len(timeouts) == 1:
            raise TimeoutError("simulated upstream timeout")
        return FakeResponse({"features": [feature()]})

    monkeypatch.setattr(gdacs.urllib.request, "urlopen", flaky)
    assert len(gdacs.fetch_live_india()) == 1
    assert timeouts == list(gdacs.LIVE_TIMEOUTS)
    assert gdacs._CACHE["retry_after"] == 0.0


def test_invalid_payload_fails_without_repeated_request(monkeypatch):
    calls = mock_live(monkeypatch, {"features": "invalid"})
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()
    assert len(calls) == 1


def test_permanent_http_404_is_not_retried(monkeypatch):
    timeouts = []

    def reject(request, timeout):
        timeouts.append(timeout)
        raise urllib.error.HTTPError(gdacs.LIVE_URL, 404, "Not Found", {}, None)

    monkeypatch.setattr(gdacs.urllib.request, "urlopen", reject)
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()
    assert timeouts == [gdacs.LIVE_TIMEOUTS[0]]


def test_both_timeouts_fail_closed_and_log_category(monkeypatch, caplog):
    timeouts = []

    def fail(request, timeout):
        timeouts.append(timeout)
        raise TimeoutError("simulated slow feed")

    monkeypatch.setattr(gdacs.urllib.request, "urlopen", fail)
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()
    assert timeouts == list(gdacs.LIVE_TIMEOUTS)
    assert gdacs._CACHE["incidents"] is None
    assert "category=timeout attempts=2" in caplog.text


def test_recovers_after_retry_window(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(gdacs.time, "monotonic", lambda: now[0])

    def outage(*_, **__):
        raise urllib.error.URLError("temporary")

    monkeypatch.setattr(gdacs.urllib.request, "urlopen", outage)
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()
    now[0] += 61
    mock_live(monkeypatch, {"features": [feature()]})
    assert len(gdacs.fetch_live_india()) == 1


def test_invalid_json_not_cached(monkeypatch):
    mock_live(monkeypatch, b"{broken json")
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()
    assert gdacs._CACHE["incidents"] is None


def test_excessively_large_live_feed_is_rejected(monkeypatch):
    mock_live(monkeypatch, b" " * (gdacs.MAX_LIVE_BYTES + 1))
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()


class FakeHistoryResponse:
    def __init__(self, payload, error=None):
        self.payload, self.error = payload, error

    def raise_for_status(self):
        if self.error:
            raise self.error

    def json(self):
        return self.payload


def mock_history(monkeypatch, payload):
    def get_fake(url, *, params, headers, timeout):
        assert url == gdacs.HISTORY_URL
        assert params["country"] == "India"
        assert timeout == 30
        return FakeHistoryResponse(payload)

    monkeypatch.setattr(gdacs.requests, "get", get_fake)


def test_historical_feed_filters_by_date(monkeypatch):
    mock_history(monkeypatch, {"features": [
        feature(event_id=1, started="2026-11-20T00:00:00Z"),
        feature(event_id=2, started="2026-09-15T00:00:00Z"),
    ]})
    events = gdacs.fetch_historical_india(date(2026, 11, 1), date(2026, 11, 29))
    assert [x["id"] for x in events] == ["GDACS-WF-1"]
    assert events[0]["historical"] is True


def test_historical_bad_payload_fails_instead_of_zero(monkeypatch):
    mock_history(monkeypatch, {"no_features": []})
    with pytest.raises(gdacs.GDACSUnavailable, match="Historical GDACS"):
        gdacs.fetch_historical_india(date(2026, 11, 1), date(2026, 11, 29))


def test_historical_invalid_india_date_fails_closed(monkeypatch):
    mock_history(monkeypatch, {"features": [feature(started="no date")]})
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_historical_india(date(2026, 11, 1), date(2026, 11, 29))

def test_snapshot_missing_success_is_unavailable():
    with pytest.raises(gdacs.GDACSUnavailable, match="No recent verified"):
        gdacs.get_last_known_good_india()


def test_snapshot_preserves_past_verified_timestamp_and_is_read_only(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(gdacs.time, "monotonic", lambda: now[0])
    mock_live(monkeypatch, {"features": [feature()]})
    gdacs.fetch_live_india()
    now[0] += 200

    def timeout(*args, **kwargs):
        raise TimeoutError("simulated outage")

    monkeypatch.setattr(gdacs.urllib.request, "urlopen", timeout)
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()

    snapshot = gdacs.get_last_known_good_india()
    assert snapshot["mode"] == "last_known_good"
    assert snapshot["source"] == "GDACS"
    assert snapshot["current"] is False
    assert snapshot["verified_at"].endswith("Z")
    assert snapshot["age_seconds"] == 200
    assert snapshot["max_age_seconds"] == 24 * 60 * 60
    assert snapshot["incidents"][0]["id"] == "GDACS-WF-42"
    snapshot["incidents"][0]["location"] = "edited reference"
    assert gdacs.get_last_known_good_india()["incidents"][0]["location"] == "Test wildfire"
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()


def test_snapshot_expired_after_24h(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(gdacs.time, "monotonic", lambda: now[0])
    mock_live(monkeypatch, {"features": [feature()]})
    gdacs.fetch_live_india()
    now[0] += gdacs.MAX_SNAPSHOT_AGE_SECONDS + 1
    with pytest.raises(gdacs.GDACSUnavailable, match="No recent verified"):
        gdacs.get_last_known_good_india()


def test_verified_empty_snapshot_is_not_live(monkeypatch):
    mock_live(monkeypatch, {"features": []})
    gdacs.fetch_live_india()
    snapshot = gdacs.get_last_known_good_india()
    assert snapshot["incidents"] == []
    assert snapshot["total_events"] == 0
    assert snapshot["current"] is False


def test_snapshot_endpoint_never_fetches_upstream(monkeypatch):
    def unexpected_fetch(*args, **kwargs):
        raise AssertionError("Snapshot must never call network")
    monkeypatch.setattr(gdacs.urllib.request, "urlopen", unexpected_fetch)
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.get_last_known_good_india()


def test_persisted_snapshot_is_available_after_process_cache_is_cleared(monkeypatch):
    from datetime import datetime, timezone
    expected = {
        "source": "GDACS", "mode": "last_known_good", "current": False,
        "country": "India", "verified_at": datetime.now(timezone.utc).isoformat(),
        "age_seconds": 60, "max_age_seconds": 86400,
        "total_events": 0, "incidents": [],
    }
    monkeypatch.setattr(gdacs, "_load_persisted_snapshot", lambda: expected)
    assert gdacs.get_last_known_good_india() == expected
    # The persistent snapshot is never promoted into live availability.
    assert gdacs._CACHE["incidents"] is None


def test_persistence_write_failure_does_not_override_valid_live_data(monkeypatch, caplog):
    mock_live(monkeypatch, {"features": [feature()]})

    def fail(*_):
        raise OSError("database unreachable")
    monkeypatch.setattr(gdacs, "_persist_verified_snapshot", fail)
    assert len(gdacs.fetch_live_india()) == 1
    assert "gdacs_snapshot_write_unavailable" in caplog.text
    assert "database unreachable" not in caplog.text


def test_persistence_read_failure_preserves_bounded_memory_reference(monkeypatch):
    mock_live(monkeypatch, {"features": [feature()]})
    gdacs.fetch_live_india()

    def fail():
        raise OSError("db unavailable")
    monkeypatch.setattr(gdacs, "_load_persisted_snapshot", fail)
    assert gdacs.get_last_known_good_india()["total_events"] == 1


def test_newer_persisted_reference_takes_precedence(monkeypatch):
    from datetime import datetime, timezone, timedelta
    mock_live(monkeypatch, {"features": [feature()]})
    gdacs.fetch_live_india()
    newer = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    durable = {
        "source": "GDACS", "mode": "last_known_good", "current": False,
        "country": "India", "verified_at": newer, "age_seconds": 0,
        "max_age_seconds": 86400, "total_events": 0, "incidents": [],
    }
    monkeypatch.setattr(gdacs, "_load_persisted_snapshot", lambda: durable)
    assert gdacs.get_last_known_good_india() == durable


def test_gdacs_success_and_cache_hit_update_monitoring(monkeypatch):
    from gdacs_monitoring import GdacsTelemetry
    monitor = GdacsTelemetry()
    monkeypatch.setattr(gdacs, "GDACS_MONITOR", monitor)
    mock_live(monkeypatch, {"features": [feature()]})
    assert len(gdacs.fetch_live_india()) == 1
    assert len(gdacs.fetch_live_india()) == 1
    status = monitor.status()
    assert status["feed_state"] == "healthy"
    assert status["counters"]["fetch_successes"] == 1
    assert status["counters"]["upstream_attempts"] == 1
    assert status["counters"]["cache_hits"] == 1


def test_gdacs_fetch_failure_updates_monitoring_without_logging_exception(monkeypatch):
    from gdacs_monitoring import GdacsTelemetry
    monitor = GdacsTelemetry()
    monkeypatch.setattr(gdacs, "GDACS_MONITOR", monitor)
    def offline(request, timeout):
        raise TimeoutError("private-key-cannot-be-logged")
    monkeypatch.setattr(gdacs.urllib.request, "urlopen", offline)
    with pytest.raises(gdacs.GDACSUnavailable):
        gdacs.fetch_live_india()
    status = monitor.status()
    assert status["feed_state"] == "degraded"
    assert status["last_failure_category"] == "timeout"
    assert status["counters"]["fetch_failures"] == 1
    assert status["counters"]["upstream_attempts"] == 2
