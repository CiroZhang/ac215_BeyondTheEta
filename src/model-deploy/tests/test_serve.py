from fastapi.testclient import TestClient

from beyond_eta_model.serve import app

TRIP = {"route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-10-19T08:05"}


def test_health():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}


def test_single_trip_and_list_both_work():
    with TestClient(app) as client:
        assert len(client.post("/predict", json=TRIP).json()) == 1
        assert len(client.post("/predict?model=mlp", json=[TRIP, TRIP]).json()) == 2


def test_unknown_stop_is_400():
    with TestClient(app) as client:
        response = client.post("/predict", json={**TRIP, "start_id": "nope"})
    assert response.status_code == 400
