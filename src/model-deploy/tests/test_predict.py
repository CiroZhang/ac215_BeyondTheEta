import pandas as pd
import pytest

from beyond_eta_model import predict as predict_module
from beyond_eta_model.predict import predict

# Bus 66 from N Harvard St @ Western Ave to Harvard Upper Busway (the api's SEC -> Widener trip)
TRIP = {"route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-10-19T08:05"}


# What it checks: A trip gets predictions at both stops, each inside its range, with arrival after departure.
# Why it matters: This is what riders see; a time outside its own range or arriving before leaving is nonsense.
def test_predicts_both_stops_with_ranges():
    [out] = predict([TRIP])
    assert out["model"] == "live_forest"
    for leg in (out["departure"], out["arrival"]):
        low, high = (pd.Timestamp(t) for t in leg["range"])
        assert low <= pd.Timestamp(leg["predicted"]) <= high
    assert pd.Timestamp(out["arrival"]["scheduled"]) > pd.Timestamp(out["departure"]["scheduled"])


# What it checks: A scheduled time sent without a time zone is read as Boston time (-04:00 in October).
# Why it matters: Reading it as UTC would shift every prediction by 4 or 5 hours and pick the wrong bus.
def test_naive_time_is_boston_time():
    [out] = predict([TRIP])
    assert out["departure"]["scheduled"] == "2026-10-19T08:05-04:00"


# What it checks: Two trips sent together return two results in the same order they were sent.
# Why it matters: The api matches answers to trips by position; a mix-up would show riders the wrong bus's times.
def test_one_result_per_trip_in_order():
    trips = [TRIP, {**TRIP, "route": "86", "scheduled": "2026-10-19T17:30"}]
    assert [o["route"] for o in predict(trips)] == ["66", "86"]


# What it checks: Swapping the start and end stops raises ValueError saying the route does not go from 76123 that way.
# Why it matters: Riders should get a clear error, not a made-up prediction for a ride the bus does not make.
def test_wrong_direction_is_rejected():
    with pytest.raises(ValueError, match="does not go from stop 76123"):
        predict([{**TRIP, "start_id": "76123", "stop_id": "2561"}])


# What it checks: A trip missing scheduled raises ValueError naming the missing field.
# Why it matters: A bad request should fail clearly instead of crashing deeper in the code with a confusing error.
def test_missing_field_is_rejected():
    with pytest.raises(ValueError, match="missing"):
        predict([{"route": "66", "start_id": "2561"}])


# What it checks: The lookup tables (like ride_times.json) are read from the model folder (LIVE_MODEL_DIR).
# Why it matters: From the image, a new model could run with old stop details and ride times and predict wrong.
def test_lookups_come_from_the_model_folder(tmp_path, monkeypatch):
    """Stop details and ride times are read from LIVE_MODEL_DIR with the forests, never from the image."""
    (tmp_path / "ride_times.json").write_text('{"66|Inbound|A|B": {"all": 7.0, "by_hour": {}}}')
    monkeypatch.setattr(predict_module, "LIVE_DIR", tmp_path)
    predict_module.load.cache_clear()
    try:
        assert predict_module.load("ride_times.json")["66|Inbound|A|B"]["all"] == 7.0
    finally:
        predict_module.load.cache_clear()


# What it checks: The sample model in git (sample_model/) loads and predicts a real 30-route trip with a range.
# Why it matters: `docker compose up` serves it on a fresh clone; if it went out of step with the code, the local app
#   would break for anyone without access to the bucket.
def test_sample_model_in_git_predicts(monkeypatch):
    monkeypatch.setattr(predict_module, "LIVE_DIR", predict_module.Path(__file__).parents[1] / "sample_model")
    predict_module.load.cache_clear()
    predict_module.load_live.cache_clear()
    try:
        [out] = predict([TRIP])
        assert out["model_version"].startswith("sample-")
        low, high = (pd.Timestamp(t) for t in out["arrival"]["range"])
        assert low <= pd.Timestamp(out["arrival"]["predicted"]) <= high
    finally:
        predict_module.load.cache_clear()
        predict_module.load_live.cache_clear()
