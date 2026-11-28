"""Mocked OSRM failure cases. No network connections or database writes."""

import json
from io import BytesIO
from urllib.error import URLError

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routing
import recommendation_engine


ROUTE_REQUEST = {
    "warehouse_lat": 28.41,
    "warehouse_lon": 77.32,
    "incident_lat": 28.42,
    "incident_lon": 77.33,
}

CANDIDATES = [
    {"id": 1, "latitude": 28.41, "longitude": 77.32},
    {"id": 2, "latitude": 28.43, "longitude": 77.34},
]


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(routing.router)
    with TestClient(app) as test_client:
        yield test_client


def fake_response(monkeypatch, module, payload):
    """Replace the network call with in-memory JSON or raw response bytes."""
    content = (
        payload if isinstance(payload, bytes)
        else json.dumps(payload).encode("utf-8")
    )

    def fake_urlopen(request, timeout):
        assert timeout == 20
        return BytesIO(content)

    monkeypatch.setattr(module, "urlopen", fake_urlopen)


def fake_outage(monkeypatch, module):
    def failing_urlopen(request, timeout):
        raise URLError("simulated provider outage")

    monkeypatch.setattr(module, "urlopen", failing_urlopen)


def test_valid_route_remains_unchanged(client, monkeypatch):
    payload = {
        "code": "Ok",
        "routes": [{
            "distance": 4500,
            "duration": 660,
            "geometry": {"type": "LineString", "coordinates": [
                [77.32, 28.41], [77.33, 28.42]
            ]},
        }],
    }
    fake_response(monkeypatch, routing, payload)
    response = client.post("/routing/calculate", json=ROUTE_REQUEST)
    assert response.status_code == 200
    body = response.json()
    assert body["distance_km"] == 4.5
    assert body["duration_minutes"] == 11.0
    assert body["geometry"] == payload["routes"][0]["geometry"]
    assert "road closures" in body["warning"]


@pytest.mark.parametrize("payload", [
    [],
    {"code": "Ok", "routes": [{}]},
    {"code": "Ok", "routes": "invalid"},
    {"code": "Ok", "routes": [{"distance": "bad", "duration": 20, "geometry": {}}]},
    {"code": "Ok", "routes": [{"distance": -10, "duration": 20, "geometry": {}}]},
    {"code": "Ok", "routes": [{"distance": float("inf"), "duration": 20, "geometry": {}}]},
    {"code": "Ok", "routes": [{"distance": 100, "duration": 20,
                             "geometry": {"type": "LineString", "coordinates": [[77.3, 28.4]]}}]},
    {"code": "Ok", "routes": [{"distance": 100, "duration": 20,
                             "geometry": {"type": "LineString", "coordinates": [["bad", 28.4], [77.3, 28.4]]}}]},
])
def test_malformed_route_is_502(client, monkeypatch, payload):
    fake_response(monkeypatch, routing, payload)
    response = client.post("/routing/calculate", json=ROUTE_REQUEST)
    assert response.status_code == 502
    assert response.json()["detail"] == "Invalid routing provider response"


def test_no_route_is_422(client, monkeypatch):
    fake_response(monkeypatch, routing, {"code": "NoRoute"})
    response = client.post("/routing/calculate", json=ROUTE_REQUEST)
    assert response.status_code == 422


@pytest.mark.parametrize("bad_content", [b"not-json", b""])
def test_invalid_json_is_502(client, monkeypatch, bad_content):
    fake_response(monkeypatch, routing, bad_content)
    assert client.post("/routing/calculate", json=ROUTE_REQUEST).status_code == 502


def test_route_outage_is_503(client, monkeypatch):
    fake_outage(monkeypatch, routing)
    assert client.post("/routing/calculate", json=ROUTE_REQUEST).status_code == 503


def test_invalid_route_coordinates_are_rejected(client):
    request = {**ROUTE_REQUEST, "warehouse_lat": 900}
    assert client.post("/routing/calculate", json=request).status_code == 422


def test_valid_matrix_unchanged(monkeypatch):
    fake_response(monkeypatch, recommendation_engine, {
        "code": "Ok", "durations": [[1200], [600]],
        "distances": [[20000], [10000]],
    })
    results = recommendation_engine.rank_candidates_by_driving_time(
        28.4, 77.3, CANDIDATES
    )
    assert results[0]["id"] == 2
    assert results[0]["estimated_drive_minutes"] == 10.0


@pytest.mark.parametrize("payload", [
    [],
    {"code": "Ok"},
    {"code": "Ok", "durations": [[600]], "distances": [[1000]]},
    {"code": "Ok", "durations": [[600], None], "distances": [[1000], [1000]]},
    {"code": "Ok", "durations": [[600], [300]], "distances": [[1000], [None]]},
    {"code": "Ok", "durations": [[-1], [300]], "distances": [[1000], [1000]]},
    {"code": "Ok", "durations": [[float("nan")], [300]], "distances": [[1000], [1000]]},
])
def test_malformed_matrix_is_controlled_failure(monkeypatch, payload):
    fake_response(monkeypatch, recommendation_engine, payload)
    with pytest.raises(RuntimeError, match="Invalid OSRM route matrix response"):
        recommendation_engine.rank_candidates_by_driving_time(28.4, 77.3, CANDIDATES)


def test_unreachable_matrix_is_not_invented(monkeypatch):
    fake_response(monkeypatch, recommendation_engine, {
        "code": "Ok", "durations": [[None], [300]],
        "distances": [[None], [1200]],
    })
    results = recommendation_engine.rank_candidates_by_driving_time(
        28.4, 77.3, CANDIDATES
    )
    assert results[0]["id"] == 2
    assert results[1]["road_reachable"] is False
    assert results[1]["road_distance_km"] is None


def test_invalid_json_matrix_is_controlled_failure(monkeypatch):
    fake_response(monkeypatch, recommendation_engine, b"invalid-json")
    with pytest.raises(RuntimeError, match="Invalid OSRM route matrix response"):
        recommendation_engine.rank_candidates_by_driving_time(28.4, 77.3, CANDIDATES)


def test_matrix_outage_is_controlled_failure(monkeypatch):
    fake_outage(monkeypatch, recommendation_engine)
    with pytest.raises(RuntimeError, match="OSRM routing service unavailable"):
        recommendation_engine.rank_candidates_by_driving_time(28.4, 77.3, CANDIDATES)
