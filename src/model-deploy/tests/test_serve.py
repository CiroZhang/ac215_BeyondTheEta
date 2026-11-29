import pytest
from fastapi.testclient import TestClient

from beyond_eta_model import live
from beyond_eta_model.serve import app

TRIP = {"route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-10-19T08:05"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No test here reaches MBTA or Open-Meteo: every outside call fails, and status starts unknown."""
    monkeypatch.setattr(live, "_cache", {})
    monkeypatch.setattr(live.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    for s in live._status.values():
        s.update(ok=None, last_ok=None, last_error=None, last_error_at=None, failures_in_a_row=0, paused_until=None,
                 latency_ms=None)


def test_health():
    with TestClient(app) as client:
        body = client.get("/health").json()
    assert body["status"] == "ok" and body["model_version"] == "ff5237b7d195"
    assert set(body["dependencies"]) == {"mbta", "weather"}


def test_health_is_degraded_but_up_when_an_outside_api_failed():
    live._status["mbta"].update(ok=False, last_error="OSError: offline", failures_in_a_row=1)
    with TestClient(app) as client:
        r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "degraded"
    assert r.json()["dependencies"]["mbta"]["last_error"] == "OSError: offline"


def test_dependencies_probe_reports_each_source():
    with TestClient(app) as client:
        r = client.get("/health/dependencies")
    assert r.status_code == 200 and r.json()["status"] == "degraded"
    assert {k: v["ok"] for k, v in r.json()["dependencies"].items()} == {"mbta": False, "weather": False}


def test_single_trip_and_list_both_work():
    with TestClient(app) as client:
        [one] = client.post("/predict", json=TRIP).json()
        assert one["weather"] is None  # weather down: the answer comes without it
        assert len(client.post("/predict?model=mlp", json=[TRIP, TRIP]).json()) == 2


def test_unknown_stop_is_400():
    with TestClient(app) as client:
        response = client.post("/predict", json={**TRIP, "start_id": "nope"})
    assert response.status_code == 400


def test_bad_request_shape_is_422():
    with TestClient(app) as client:
        assert client.post("/predict", json={"route": "1"}).status_code == 422
