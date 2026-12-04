"""Validated GDACS feed access for RESQNET.

Only a successfully decoded and validated feed is cached.  A provider outage
must never be presented as an authoritative zero-incident result.
"""

from datetime import date, datetime, timezone
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.request

import requests

from gdacs_monitoring import GDACS_MONITOR


LIVE_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP"
HISTORY_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
HEADERS = {"User-Agent": "RESQNET/2.0"}
CACHE_SECONDS = 120
RETRY_SECONDS = 60
# Two attempts with bounded per-socket timeouts. The first failure may be transient.
LIVE_TIMEOUTS = (8, 6)
MAX_LIVE_BYTES = 5_000_000
MAX_SNAPSHOT_AGE_SECONDS = 24 * 60 * 60
LOGGER = logging.getLogger("resqnet.gdacs")

_CACHE = {
    "incidents": None,
    "fresh_until": 0.0,
    "retry_after": 0.0,
    "last_verified_at": None,
    "last_success_monotonic": None,
}
_LOCK = threading.Lock()


def _persist_verified_snapshot(incidents, verified_at):
    from gdacs_snapshot_store import persist_verified_snapshot
    return persist_verified_snapshot(incidents, verified_at)


def _load_persisted_snapshot():
    from gdacs_snapshot_store import get_persisted_snapshot
    return get_persisted_snapshot()


class GDACSUnavailable(RuntimeError):
    """The provider response cannot safely establish current incident status."""


def _features(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
        raise GDACSUnavailable("Invalid GDACS feature collection")
    return payload["features"]


def _coordinates(geometry):
    if not isinstance(geometry, dict):
        raise GDACSUnavailable("Invalid GDACS event geometry")
    if geometry.get("type") != "Point":
        return None  # RESQNET only displays point incidents.

    coords = geometry.get("coordinates")
    if not isinstance(coords, (list, tuple)) or len(coords) < 2:
        raise GDACSUnavailable("Invalid GDACS point coordinates")

    lon, lat = coords[0], coords[1]
    if (type(lon) not in (int, float) or type(lat) not in (int, float)
            or not math.isfinite(lon) or not math.isfinite(lat)
            or not (-180 <= lon <= 180) or not (-90 <= lat <= 90)):
        raise GDACSUnavailable("Invalid GDACS point coordinates")
    return float(lat), float(lon)


def parse_india_events(payload, *, historical=False, start_date=None, end_date=None):
    """Parse only validated India point events; invalid India data fails closed."""
    incidents = []
    seen = set()
    for feature in _features(payload):
        if not isinstance(feature, dict):
            raise GDACSUnavailable("Invalid GDACS feature")
        props = feature.get("properties")
        if not isinstance(props, dict):
            raise GDACSUnavailable("Invalid GDACS feature properties")

        country = str(props.get("country") or "").strip().lower()
        if not ("india" in country if historical else country in {"india", "ind"}):
            continue

        coords = _coordinates(feature.get("geometry"))
        if coords is None:
            continue

        event_type = props.get("eventtype")
        event_id = props.get("eventid")
        if not isinstance(event_type, str) or not event_type.strip() or (
            not isinstance(event_id, (str, int)) or isinstance(event_id, bool)
            or not str(event_id).strip()
        ):
            raise GDACSUnavailable("Invalid GDACS incident identifier")

        if historical:
            try:
                event_date = datetime.fromisoformat(
                    str(props.get("fromdate")).replace("Z", "+00:00")
                ).date()
            except (ValueError, TypeError) as error:
                raise GDACSUnavailable("Invalid GDACS incident date") from error
            if not (start_date <= event_date <= end_date):
                continue

        incident_id = f"GDACS-{event_type}-{event_id}"
        if incident_id in seen:
            continue
        seen.add(incident_id)
        report = props.get("url")
        report_url = report.get("report") if isinstance(report, dict) else None

        incident = {
            "id": incident_id,
            "location": props.get("name") or props.get("country") or "India",
            "country": props.get("country"),
            "type": event_type,
            "severity": props.get("alertlevel") or "Unknown",
            "people": props.get("population"),
            "time": props.get("fromdate"),
            "latitude": coords[0],
            "longitude": coords[1],
            "source": "GDACS",
            "source_url": report_url,
        }
        if historical:
            incident["historical"] = True
        incidents.append(incident)
    return incidents


def _retryable_transport_error(error):
    """Do not repeat bad requests or invalid provider payloads."""
    if isinstance(error, urllib.error.HTTPError):
        return error.code == 429 or 500 <= error.code <= 599
    return isinstance(error, (urllib.error.URLError, OSError))


def _failure_category(error):
    """Bounded, structured diagnostics; never log raw provider payloads."""
    if isinstance(error, urllib.error.HTTPError):
        return "upstream_http"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, urllib.error.URLError):
        return "timeout" if isinstance(error.reason, TimeoutError) else "network"
    if isinstance(error, OSError):
        return "network"
    return "invalid_payload"


def _request_live_india(timeout):
    request = urllib.request.Request(LIVE_URL, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_LIVE_BYTES + 1)
    if len(raw) > MAX_LIVE_BYTES:
        raise GDACSUnavailable("GDACS response exceeded size limit")
    return parse_india_events(json.loads(raw.decode("utf-8")))


def fetch_live_india():
    with _LOCK:
        now = time.monotonic()
        if _CACHE["incidents"] is not None and now < _CACHE["fresh_until"]:
            GDACS_MONITOR.cache_hit()
            return list(_CACHE["incidents"])
        if now < _CACHE["retry_after"]:
            raise GDACSUnavailable("GDACS live feed temporarily unavailable. Retry shortly.")

        started = time.perf_counter()
        incidents = None
        last_error = None
        attempts = 0

        for timeout in LIVE_TIMEOUTS:
            attempts += 1
            try:
                incidents = _request_live_india(timeout)
                break
            except (OSError, ValueError, GDACSUnavailable) as error:
                last_error = error
                if attempts < len(LIVE_TIMEOUTS) and _retryable_transport_error(error):
                    continue
                break

        if incidents is None:
            GDACS_MONITOR.failed(
                attempts=attempts,
                duration_ms=(time.perf_counter() - started) * 1000,
                category=_failure_category(last_error),
            )
            _CACHE["retry_after"] = time.monotonic() + RETRY_SECONDS
            LOGGER.warning(
                "gdacs_live_unavailable category=%s attempts=%d retry_seconds=%d",
                _failure_category(last_error), attempts, RETRY_SECONDS,
            )
            # Even previously cached incidents must not be presented as live.
            raise GDACSUnavailable("GDACS live feed temporarily unavailable.") from last_error

        GDACS_MONITOR.fetched(
            attempts=attempts,
            duration_ms=(time.perf_counter() - started) * 1000,
            recovered=attempts > 1,
        )
        if attempts > 1:
            LOGGER.info("gdacs_live_recovered attempts=%d", attempts)
        verified_monotonic = time.monotonic()
        verified_at = datetime.now(timezone.utc)
        _CACHE["incidents"] = tuple(incidents)
        _CACHE["last_verified_at"] = verified_at.isoformat().replace("+00:00", "Z")
        _CACHE["last_success_monotonic"] = verified_monotonic
        _CACHE["fresh_until"] = verified_monotonic + CACHE_SECONDS
        _CACHE["retry_after"] = 0.0
        try:
            _persist_verified_snapshot(incidents, verified_at)
        except Exception:
            # Persistence failures must not turn verified live data into 502.
            # Do not log SQL exception details (may include connection data).
            GDACS_MONITOR.storage_failed("write")
            LOGGER.warning("gdacs_snapshot_write_unavailable")
        return list(incidents)


def get_last_known_good_india():
    """Reference-only, with a bounded durable fallback across backend restarts."""
    with _LOCK:
        incidents = _CACHE.get("incidents")
        verified_at = _CACHE.get("last_verified_at")
        verified_clock = _CACHE.get("last_success_monotonic")
        age = (
            time.monotonic() - verified_clock
            if verified_clock is not None else None
        )
        memory = None
        if (
            incidents is not None and verified_at
            and age is not None and 0 <= age <= MAX_SNAPSHOT_AGE_SECONDS
        ):
            memory = {
                "source": "GDACS",
                "mode": "last_known_good",
                "current": False,
                "country": "India",
                "verified_at": verified_at,
                "age_seconds": int(age),
                "max_age_seconds": MAX_SNAPSHOT_AGE_SECONDS,
                "total_events": len(incidents),
                "incidents": [dict(item) for item in incidents],
            }

    try:
        stored = _load_persisted_snapshot()
    except Exception:
        GDACS_MONITOR.storage_failed("read")
        LOGGER.warning("gdacs_snapshot_read_unavailable")
        stored = None

    # Prefer the newer verified feed when another worker wrote to Postgres.
    if stored is not None and (
        memory is None or
        datetime.fromisoformat(stored["verified_at"].replace("Z", "+00:00"))
        > datetime.fromisoformat(memory["verified_at"].replace("Z", "+00:00"))
    ):
        return stored
    if memory is not None:
        return memory
    raise GDACSUnavailable("No recent verified GDACS snapshot available")


def fetch_historical_india(start_date: date, end_date: date):
    try:
        response = requests.get(
            HISTORY_URL,
            params={
                "country": "India",
                "fromdate": start_date.isoformat(),
                "todate": end_date.isoformat(),
            },
            headers=HEADERS,
            timeout=30,
        )
        response.raise_for_status()
        return parse_india_events(
            response.json(),
            historical=True,
            start_date=start_date,
            end_date=end_date,
        )
    except (requests.RequestException, ValueError, GDACSUnavailable) as error:
        raise GDACSUnavailable("Historical GDACS feed unavailable") from error
