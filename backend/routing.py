
import json
from math import isfinite
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


router = APIRouter(prefix="/routing", tags=["Routing"])


def _valid_measurement(value):
    """OSRM distances and durations must be finite, nonnegative numbers."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
        and value >= 0
    )


def _valid_geojson_line(geometry):
    if not isinstance(geometry, dict):
        return False
    if geometry.get("type") != "LineString":
        return False
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        return False
    for point in coordinates:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            return False
        lon, lat = point[:2]
        if not all(
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and isfinite(value)
            for value in (lon, lat)
        ):
            return False
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            return False
    return True


class RouteRequest(BaseModel):
    warehouse_lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    warehouse_lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    incident_lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    incident_lon: float = Field(ge=-180, le=180, allow_inf_nan=False)


@router.post("/calculate")
def calculate_route(item: RouteRequest):

    # OSRM expects longitude,latitude coordinates.
    start = f"{item.warehouse_lon},{item.warehouse_lat}"
    end = f"{item.incident_lon},{item.incident_lat}"

    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{start};{end}"
        "?overview=full&geometries=geojson&steps=false"
    )

    try:
        request = Request(
            url,
            headers={"User-Agent": "RESQNET-Development/1.0"}
        )

        with urlopen(request, timeout=20) as response:
            data = json.load(response)

    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Road routing service is unavailable"
        ) from exc
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Invalid routing provider response"
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=502,
            detail="Invalid routing provider response"
        )

    if data.get("code") in ("NoRoute", "NoSegment"):
        raise HTTPException(
            status_code=422,
            detail="No drivable route found"
        )

    routes = data.get("routes")
    if (
        data.get("code") != "Ok"
        or not isinstance(routes, list)
        or not routes
        or not isinstance(routes[0], dict)
    ):
        raise HTTPException(
            status_code=502,
            detail="Invalid routing provider response"
        )

    route = routes[0]
    if not (
        _valid_measurement(route.get("distance"))
        and _valid_measurement(route.get("duration"))
        and _valid_geojson_line(route.get("geometry"))
    ):
        raise HTTPException(
            status_code=502,
            detail="Invalid routing provider response"
        )

    return {
        "status": "success",
        "distance_km": round(route["distance"] / 1000, 2),
        "duration_minutes": round(route["duration"] / 60, 1),
        "geometry": route["geometry"],
        "provider": "OSRM demo",
        "warning": (
            "Estimated driving route only. "
            "Traffic, disaster-related road closures, "
            "and route safety are not verified."
        )
    }
