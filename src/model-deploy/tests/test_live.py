import pandas as pd
import pytest

from beyond_eta_model import live
from beyond_eta_model import predict as predict_module
from beyond_eta_model.predict import predict

TZ = "America/New_York"
NOW = pd.Timestamp("2026-11-12T08:00", tz=TZ)
# a trip with three stops; A and C are timepoints 1 and 2
STOPS = [{"seq": 1, "stop_id": "A", "time": NOW - pd.Timedelta(minutes=10)},
         {"seq": 2, "stop_id": "B", "time": NOW - pd.Timedelta(minutes=4)},
         {"seq": 3, "stop_id": "C", "time": NOW + pd.Timedelta(minutes=10)}]
ORDER = {"A": 1, "C": 2}


def bus(seq, status, minutes_ago=0.5):
    return {"current_stop_sequence": seq, "current_status": status,
            "updated_at": (NOW - pd.Timedelta(minutes=minutes_ago)).isoformat()}


# What it checks: A bus stopped at a stop is late by its last update minus that stop's scheduled time (3.5 min here).
# Why it matters: A wrong live delay would push every near-term prediction for that bus early or late.
def test_bus_at_a_stop_reads_its_delay_there():
    # at B since 30 s ago, 4 min after B's scheduled time minus 30 s -> 3.5 min late
    f = live.trip_features(STOPS, bus(2, "STOPPED_AT"), "C", ORDER, NOW)
    assert f == {"live_trip_delay": pytest.approx(3.5), "live_trip_age_min": pytest.approx(0.5), "live_trip_stops_ago": 1}


# What it checks: A bus between two stops is compared with the middle of their scheduled times (3.5 min early here).
# Why it matters: Without it, buses in transit would read as too late or too early and skew the live prediction.
def test_bus_between_stops_uses_the_middle_of_the_two_scheduled_times():
    # between B (-4 min) and C (+10 min): expected at +3 min, seen at -0.5 min -> 3.5 min early
    f = live.trip_features(STOPS, bus(3, "IN_TRANSIT_TO"), "C", ORDER, NOW)
    assert f["live_trip_delay"] == pytest.approx(-3.5)


# What it checks: No bus, a bus still waiting at the first stop, or a bus already at the rider's stop gives no reading.
# Why it matters: A reading unlike training, or from a bus that already left, would give riders wrong times.
@pytest.mark.parametrize("vehicle", [None, bus(1, "STOPPED_AT"), bus(3, "STOPPED_AT")])
def test_no_live_reading_when_not_out_waiting_at_the_start_or_already_past(vehicle):
    assert live.trip_features(STOPS, vehicle, "C", ORDER, NOW) is None


# What it checks: If the weather call raises an error, weather_at() returns None instead of raising.
# Why it matters: A weather outage must not break the answer, since weather is only extra info for the rider.
def test_weather_failure_gives_none(monkeypatch):
    monkeypatch.setattr(live, "get_json", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert live.weather_at(NOW) is None


TRIP = {"route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-11-12T08:10"}


# What it checks: When MBTA errors, predict() still answers from the no-live forest, 10 min ahead, with no reading.
# Why it matters: Riders still get a time when MBTA is down, and a failed reading is not mistaken for "not started".
def test_mbta_down_still_predicts_without_live_data(monkeypatch):
    monkeypatch.setattr(live, "find_trip", lambda *a: (_ for _ in ()).throw(OSError("MBTA down")))
    monkeypatch.setattr(live, "weather_at", lambda when: None)
    [out] = predict([TRIP], now=NOW)
    assert out["model"] == "live_forest" and out["departure"]["live"] is None
    assert out["departure"]["minutes_ahead"] == 10
    assert out["departure"]["forest"] == "no live data"  # a failed reading must not look like "trip not started"


# What it checks: A live reading of a bus 15 min late predicts over 5 min more delay than a reading of one on time.
# Why it matters: If live data did not move the prediction, riders would get no benefit from knowing where the bus is.
def test_live_reading_changes_the_prediction(monkeypatch):
    monkeypatch.setattr(live, "weather_at", lambda when: None)
    monkeypatch.setattr(live, "find_trip", lambda *a: "trip-1")
    monkeypatch.setattr(live, "trip_state", lambda *a: ("stops", "bus"))
    preds = {}
    for late in (0.0, 15.0):
        monkeypatch.setattr(live, "trip_features", lambda *a, late=late: {
            "live_trip_delay": late, "live_trip_age_min": 1.0, "live_trip_stops_ago": 2})
        [out] = predict([TRIP], now=NOW)
        assert out["departure"]["live"]["bus_delay_min"] == late
        preds[late] = out["departure"]["delay_min"]
    assert preds[15.0] > preds[0.0] + 5  # a bus 15 min late now is predicted much later


# What it checks: When MBTA shows the trip has not started, status is "not started" and the 15-min forest answers.
# Why it matters: In training an empty reading meant "not started", so the live forest is right here and more accurate.
def test_confirmed_not_started_uses_the_live_forest(monkeypatch):
    monkeypatch.setattr(live, "weather_at", lambda when: None)
    monkeypatch.setattr(live, "find_trip", lambda *a: "trip-1")
    monkeypatch.setattr(live, "trip_state", lambda *a: ([{"seq": 1, "stop_id": "X", "time": NOW + pd.Timedelta(minutes=3)}], None))
    [out] = predict([TRIP], now=NOW)
    assert out["departure"]["live_status"] == "not started" and out["departure"]["forest"] == "15 min ahead"


# What it checks: not_started() is true for a bus waiting at the first stop, false mid-route or with no bus when due.
# Why it matters: Calling a missing bus "not started" would send a failed reading to a live forest and skew the time.
def test_not_started_rules():
    assert live.not_started(STOPS, bus(1, "STOPPED_AT"), NOW)
    assert not live.not_started(STOPS, bus(2, "STOPPED_AT"), NOW)
    assert not live.not_started(STOPS, None, NOW)  # first stop was due 10 min ago, but no bus: unknown, not "not started"


# What it checks: A trip days ahead never calls MBTA and is answered by the forest without live data.
# Why it matters: Calling MBTA for far-off trips wastes our 20-a-minute MBTA limit and slows answers for nothing.
def test_far_ahead_uses_no_live_data(monkeypatch):
    monkeypatch.setattr(live, "find_trip", lambda *a: pytest.fail("should not call MBTA days ahead"))
    monkeypatch.setattr(live, "weather_at", lambda when: None)
    [out] = predict([{**TRIP, "scheduled": "2026-11-16T08:10"}], now=NOW)
    assert out["departure"]["live"] is None
    assert out["departure"]["forest"] == "no live data"


# What it checks: pick_forest() rounds minutes ahead up to the 5, 15 or 30 forest, and past 30 min uses "none".
# Why it matters: Rounding the wrong way uses a forest expecting fresher data, and the 80% ranges stop holding.
@pytest.mark.parametrize("minutes, forest", [(1, "5"), (5, "5"), (6, "15"), (15, "15"), (16, "30"), (30, "30"),
                                             (31, "none"), (5000, "none")])
def test_nearest_forest(minutes, forest):
    meta = predict_module.load_live()[0]
    assert predict_module.pick_forest(minutes, meta) == forest


@pytest.fixture
def fresh_status(monkeypatch):
    """Each test starts with no cache and both outside APIs unknown."""
    monkeypatch.setattr(live, "_cache", {})
    for s in live._status.values():
        s.update(ok=None, last_ok=None, last_error=None, last_error_at=None, failures_in_a_row=0, paused_until=None,
                 latency_ms=None)


# What it checks: After 3 MBTA failures in a row, calls pause (weather unaffected), then go out again after the pause.
# Why it matters: Without it every rider waits a 4 s timeout while MBTA is down, or MBTA is never tried again.
def test_a_failing_source_is_paused_then_tried_again(monkeypatch, fresh_status):
    calls = []

    def down(*a, **k):
        calls.append(1)
        raise OSError("connection refused")
    monkeypatch.setattr(live.urllib.request, "urlopen", down)
    for i in range(live.FAILS_BEFORE_PAUSE):
        with pytest.raises(OSError):
            live.get_json(f"{live.MBTA}/vehicles?x={i}", 15)
    with pytest.raises(live.SourceDown):  # paused: no 4 s timeout for this rider
        live.get_json(f"{live.MBTA}/vehicles?x=next", 15)
    assert len(calls) == live.FAILS_BEFORE_PAUSE
    assert live.status()["mbta"]["paused"] and live.status()["mbta"]["ok"] is False
    assert live.status()["weather"]["ok"] is None  # the other source is not affected

    clock = live.time.time() + live.PAUSE_S + 1  # after the pause, the next call goes out again
    monkeypatch.setattr(live.time, "time", lambda: clock)
    with pytest.raises(OSError):
        live.get_json(f"{live.MBTA}/vehicles?x=later", 15)
    assert len(calls) == live.FAILS_BEFORE_PAUSE + 1


# What it checks: A successful MBTA call marks MBTA ok and resets its failures-in-a-row count to 0.
# Why it matters: Old failures would otherwise pause a working MBTA, and /health would keep showing it as failing.
def test_success_resets_the_failure_count(monkeypatch, fresh_status):
    class Ok:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"data": []}'
    live._status["mbta"]["failures_in_a_row"] = 2
    monkeypatch.setattr(live.urllib.request, "urlopen", lambda *a, **k: Ok())
    assert live.mbta("vehicles", 15, route="1") == []
    assert live.status()["mbta"]["ok"] is True and live.status()["mbta"]["failures_in_a_row"] == 0


# What it checks: While MBTA calls are paused, predict() still answers, with status "unknown" and the no-live forest.
# Why it matters: Riders must still get a prediction while MBTA is paused, not an error.
def test_mbta_paused_still_predicts_without_live_data(monkeypatch, fresh_status):
    monkeypatch.setattr(live, "weather_at", lambda when: None)
    live._status["mbta"].update(paused_until=live.time.time() + 60, failures_in_a_row=3, ok=False)
    [out] = predict([TRIP], now=NOW)
    assert out["departure"]["live_status"] == "unknown" and out["departure"]["forest"] == "no live data"
