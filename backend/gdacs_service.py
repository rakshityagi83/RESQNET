"""Validated GDACS feed access for RESQNET.

Only a successfully decoded and validated feed is cached.  A provider outage
must never be presented as an authoritative zero-incident result.
"""

from datetime import date, datetime
import json
import math
import threading
import time
import urllib.request

import requests


LIVE_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP"
HISTORY_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
HEADERS = {"User-Agent": "RESQNET/2.0"}
CACHE_SECONDS = 120
RETRY_SECONDS = 60
MAX_LIVE_BYTES = 5_000_000

_CACHE = {"incidents": None, "fresh_until": 0.0, "retry_after": 0.0}
_LOCK = threading.Lock()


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


def fetch_live_india():
    with _LOCK:
        now = time.monotonic()
        if _CACHE["incidents"] is not None and now < _CACHE["fresh_until"]:
            return list(_CACHE["incidents"])
        if now < _CACHE["retry_after"]:
            raise GDACSUnavailable("GDACS live feed temporarily unavailable. Retry shortly.")

        try:
            request = urllib.request.Request(LIVE_URL, headers=HEADERS)
            with urllib.request.urlopen(request, timeout=12) as response:
                raw = response.read(MAX_LIVE_BYTES + 1)
            if len(raw) > MAX_LIVE_BYTES:
                raise GDACSUnavailable("GDACS response exceeded size limit")
            incidents = parse_india_events(json.loads(raw.decode("utf-8")))
        except (OSError, ValueError, GDACSUnavailable) as error:
            _CACHE["retry_after"] = time.monotonic() + RETRY_SECONDS
            raise GDACSUnavailable("GDACS live feed temporarily unavailable.") from error

        _CACHE["incidents"] = tuple(incidents)
        _CACHE["fresh_until"] = time.monotonic() + CACHE_SECONDS
        _CACHE["retry_after"] = 0.0
        return list(incidents)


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
