import pandas as pd
import pytest

from beyond_eta_model.predict import predict

# Bus 66 from N Harvard St @ Western Ave to Harvard Upper Busway (the api's SEC -> Widener trip)
TRIP = {"route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-10-19T08:05"}


@pytest.mark.parametrize("model", ["random_forest", "mlp"])
def test_predicts_both_stops_with_ranges(model):
    [out] = predict([TRIP], model)
    assert out["model"] == model
    for leg in (out["departure"], out["arrival"]):
        low, high = (pd.Timestamp(t) for t in leg["range"])
        assert low <= pd.Timestamp(leg["predicted"]) <= high
    assert pd.Timestamp(out["arrival"]["scheduled"]) > pd.Timestamp(out["departure"]["scheduled"])


def test_naive_time_is_boston_time():
    [out] = predict([TRIP])
    assert out["departure"]["scheduled"] == "2026-10-19T08:05-04:00"


def test_one_result_per_trip_in_order():
    trips = [TRIP, {**TRIP, "route": "86", "scheduled": "2026-10-19T17:30"}]
    assert [o["route"] for o in predict(trips)] == ["66", "86"]


def test_wrong_direction_is_rejected():
    with pytest.raises(ValueError, match="does not go from stop 76123"):
        predict([{**TRIP, "start_id": "76123", "stop_id": "2561"}])


def test_missing_field_is_rejected():
    with pytest.raises(ValueError, match="missing"):
        predict([{"route": "66", "start_id": "2561"}])
