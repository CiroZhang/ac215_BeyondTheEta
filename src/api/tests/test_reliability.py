# Route building, scoring and ranking, and how the MBTA and the model are asked
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from beyond_eta_api import reliability
from beyond_eta_api.reliability import (
    bus_arrival,
    bus_route,
    departures,
    hhmm,
    ranked_routes,
    score,
    to_minute,
)
from beyond_eta_api.schemas import Leg
from beyond_eta_api.stops_table import STOPS_TABLE


def legs(*minutes):
    return [Leg(label="leg", med=med, p90=p90) for med, p90 in minutes]


# usual 4 + 9 + 3 = 16; latest 16 + sqrt(1² + 7² + 1²) = 16 + 7.1 -> 23; gap 7 -> Medium
def test_score_adds_usual_times_and_combines_spreads():
    route = score("Bus 66", [1, 5], ["08:04"], legs((4, 5), (9, 16), (3, 4)))
    assert (route.med, route.p90, route.level) == (16, 23, "Medium")


@pytest.mark.parametrize("gap, level", [(3, "High"), (4, "Medium"), (7, "Medium"), (8, "Low")])
def test_level_follows_the_gap_between_usual_and_latest(gap, level):
    assert score("Walk", None, [], legs((10, 10 + gap))).level == level


# Leave 8:00, reach the stop 8:04 (484), model says arrive 8:13 (493), latest 8:20 (500)
def test_bus_route_counts_the_wait_in_the_ride():
    route = bus_route("66", STOPS_TABLE[("SEC", "Widener")], "Widener", 484, [484, 494], 493, 500)
    assert [(leg.label, leg.med, leg.p90) for leg in route.legs] == [
        ("Walk to N Harvard St @ Western Ave", 4, 5),
        ("Bus 66 to Harvard Upper Busway", 9, 16),
        ("Walk to Widener Library", 3, 4)]
    assert (route.name, route.bus, route.departures) == ("Bus 66", [1, 5], ["08:04", "08:14"])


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
    services.schedule["66"] = ["00:37", "00:50", None]
    assert departures("2561", "66", to_minute("00:34")) == [1477, 1490]
    query = parse_qs(urlsplit(services.urls()[0]).query)
    assert {key: value[0] for key, value in query.items()} == {
        "filter[stop]": "2561", "filter[route]": "66", "filter[date]": "2026-11-02",
        "filter[min_time]": "24:34", "sort": "departure_time", "page[limit]": "3"}


def test_no_more_buses_gives_no_departures(services):
    services.schedule["86"] = []
    assert departures("2561", "86", to_minute("01:40")) == []


def test_model_gets_the_trip_and_tuesday_date_after_midnight(monkeypatch, services):
    monkeypatch.setattr(reliability, "monday", lambda: "2026-11-02")
    services.arrival["66"] = ("00:21", "00:28")
    assert bus_arrival("66", "2561", "76123", to_minute("00:12")) == (1461, 1468)
    assert json.loads(services.requests[0].data) == {
        "route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-11-03T00:12"}
