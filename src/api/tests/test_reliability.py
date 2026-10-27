# Route building, scoring and ranking, and how the MBTA and the model are asked
import importlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from beyond_eta_api import rag, reliability
from beyond_eta_api.reliability import (
    bus_arrival,
    departures,
    hhmm,
    ranked_routes,
    score,
    to_minute,
    trip_routes,
)
from beyond_eta_api.schemas import Leg


def legs(*minutes):
    return [Leg(label="leg", med=med, p90=p90) for med, p90 in minutes]


def test_score_adds_usual_times_and_combines_spreads():
    # usual 4 + 9 + 3 = 16; latest 16 + sqrt(1² + 7² + 1²) = 16 + 7.1 -> 23; gap 7 -> Medium
    route = score("Bus 66", [1, 5], [484], legs((4, 5), (9, 16), (3, 4)))
    assert (route.med, route.p90, route.level, route.departures) == (16, 23, "Medium", ["08:04"])
    # latest 0 + sqrt(5² + 6²) = 7.8, rounded to 8 -> Low
    rounded = score("Walk", None, [], legs((0, 5), (0, 6)))
    assert (rounded.p90, rounded.level) == (8, "Low")


@pytest.mark.parametrize("gap, level", [(3, "High"), (4, "Medium"), (7, "Medium"), (8, "Low")])
def test_level_follows_the_gap_between_usual_and_latest(gap, level):
    assert score("Walk", None, [], legs((10, 10 + gap))).level == level


# Leave the SEC at 8:00 and reach the stop at 8:04 (484); the model says Bus 66 arrives 8:13 (493), latest 8:20 (500)
def test_bus_route_takes_the_next_bus_and_counts_the_wait_in_the_ride(monkeypatch, services):
    monkeypatch.setattr(reliability, "monday", lambda: "2026-11-02")
    route = trip_routes("SEC", "Widener", 480)[0]
    assert [(leg.label, leg.med, leg.p90) for leg in route.legs] == [
        ("Walk to N Harvard St @ Western Ave", 4, 5),
        ("Bus 66 to Harvard Upper Busway", 9, 16),
        ("Walk to Widener Library", 3, 4)]
    assert (route.name, route.bus, route.departures) == ("Bus 66", [1, 5], ["08:04", "08:14", "08:24"])
    # the MBTA is asked for buses at the start stop after reaching it, the model about the first of them
    mbta = parse_qs(urlsplit(services.urls()[0]).query)
    assert (mbta["filter[stop]"][0], mbta["filter[min_time]"][0]) == ("2561", "08:04")
    assert json.loads(services.requests[1].data) == {
        "route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-11-02T08:04"}


def test_ranked_by_latest_arrival_then_usual(monkeypatch):
    routes = [score("A", None, [], legs((20, 25))), score("B", None, [], legs((18, 25))),
              score("C", None, [], legs((24, 24)))]
    monkeypatch.setattr(reliability, "trip_routes", lambda *args: routes)
    assert [r.name for r in ranked_routes("SEC", "Widener", 480)] == ["C", "B", "A"]


def test_trip_we_dont_cover_has_no_routes_and_asks_nothing(services):
    assert ranked_routes("SEC", "other", 480) == []
    assert services.requests == []


@pytest.mark.parametrize("clock, minute", [("08:00", 480), ("14:24", 864), ("03:00", 180),
                                           ("00:30", 1470), ("02:59", 1619)])
def test_times_before_3am_count_as_late_that_night(clock, minute):
    assert to_minute(clock) == minute
    assert hhmm(minute) == clock


def test_departures_ask_for_the_monday_timetable_after_midnight(monkeypatch, services):
    monkeypatch.setattr(reliability, "monday", lambda: "2026-11-02")
    services.schedule["66"] = ["00:37", "00:50", None]  # None: a bus that ends its trip at this stop
    assert departures("2561", "66", to_minute("00:34")) == [1477, 1490]
    query = parse_qs(urlsplit(services.urls()[0]).query)
    assert {key: value[0] for key, value in query.items()} == {
        "filter[stop]": "2561", "filter[route]": "66", "filter[date]": "2026-11-02",
        "filter[min_time]": "24:34", "sort": "departure_time", "page[limit]": "3"}


def test_model_gets_the_trip_and_tuesday_date_after_midnight(monkeypatch, services):
    monkeypatch.setattr(reliability, "monday", lambda: "2026-11-02")
    services.arrival["66"] = ("00:21", "00:28")
    assert bus_arrival("66", "2561", "76123", to_minute("00:12")) == (1461, 1468)
    assert json.loads(services.requests[0].data) == {
        "route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-11-03T00:12"}


# MODEL_URL and RAG_URL are read when the files load, so they are reloaded here
def test_model_and_rag_addresses_come_from_settings(monkeypatch):
    monkeypatch.setenv("MODEL_URL", "https://model.example.run.app/predict")
    monkeypatch.setenv("RAG_URL", "https://rag.example.run.app")
    assert importlib.reload(reliability).MODEL_URL == "https://model.example.run.app/predict"
    assert importlib.reload(rag).RAG_URL == "https://rag.example.run.app"
    # without settings: the containers' names on the Docker network
    monkeypatch.delenv("MODEL_URL")
    monkeypatch.delenv("RAG_URL")
    assert importlib.reload(reliability).MODEL_URL == "http://model:8001/predict"
    assert importlib.reload(rag).RAG_URL == "http://rag:8001"
