# Checks route building, scoring and ranking, the time rules, and what the api asks the MBTA and Ciro's model.
# Uses the fake MBTA and model from conftest.py, so reliability.py runs for real without the internet.
import importlib
import json
from datetime import UTC, date, datetime
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import SEC, SERVICE_DAY, WIDENER, trip_between

from beyond_eta_api import rag, reliability
from beyond_eta_api.places import find_place, transfer_options
from beyond_eta_api.reliability import (
    bus_arrival,
    departures,
    hhmm,
    ranked_routes,
    score,
    service_day,
    service_minutes,
    to_minute,
    trip_routes,
)
from beyond_eta_api.schemas import Leg


# Makes legs with the given (usual, latest) minutes for the scoring tests.
def legs(*minutes):
    return [Leg(label="leg", med=med, p90=p90) for med, p90 in minutes]


# What it checks: Usual time adds the legs' usual times; latest adds their spreads combined (square root), rounded.
# Why it matters: Riders would see wrong usual and latest times, and wrong reliability levels.
def test_score_adds_usual_times_and_combines_spreads():
    # usual 4 + 9 + 3 = 16; latest 16 + sqrt(1² + 7² + 1²) = 16 + 7.1 -> 23; gap 7 -> Medium
    route = score("Bus 66", [], [[1, 2]], [484], legs((4, 5), (9, 16), (3, 4)))
    assert (route.med, route.p90, route.level, route.departures) == (16, 23, "Medium", ["08:04"])
    # latest 0 + sqrt(5² + 6²) = 7.8, rounded to 8 -> Low
    rounded = score("Walk", [], None, [], legs((0, 5), (0, 6)))
    assert (rounded.p90, rounded.level) == (8, "Low")


# What it checks: The gap between usual and latest sets the level: 3 or less High, 4 to 7 Medium, 8 or more Low.
# Why it matters: Riders would be told a shaky route is reliable, or the other way round.
@pytest.mark.parametrize("gap, level", [(3, "High"), (4, "Medium"), (7, "Medium"), (8, "Low")])
def test_level_follows_the_gap_between_usual_and_latest(gap, level):
    assert score("Walk", [], None, [], legs((10, 10 + gap))).level == level


# What it checks: At 8:00, Bus 66 (8:05) has no wait, Bus 86 (8:09) a 4-min wait; MBTA and model get right stop, time.
# Why it matters: Riders would see wrong waits and ride times, or the model would be asked about the wrong bus.
def test_bus_route_takes_the_next_bus_and_shows_the_wait_and_the_ride(services):
    bus_66, bus_86, _ = trip_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY)[0]
    assert [(leg.label, leg.med, leg.p90) for leg in bus_66.legs] == [
        ("Walk to N Harvard St @ Western Ave", 5, 6),
        ("Bus 66 to Harvard", 8, 15),
        ("Walk to Widener Library", 5, 6)]
    assert [(leg.label, leg.med, leg.p90) for leg in bus_86.legs[1:3]] == [("Wait for Bus 86", 4, 4), ("Bus 86 to Harvard", 7, 14)]
    assert (bus_86.med, bus_86.p90) == (21, 28)
    assert (bus_66.name, bus_66.departures) == ("Bus 66", ["08:05", "08:15", "08:25"])
    # the MBTA is asked for buses at the start stop after reaching it, the model about the first of them
    mbta = parse_qs(urlsplit(services.urls()[0]).query)
    assert (mbta["filter[stop]"][0], mbta["filter[min_time]"][0]) == ("2561", "08:05")
    assert json.loads(services.requests[1].data) == {
        "route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-11-02T08:05"}


# What it checks: Routes are ranked by latest arrival, then usual time, with buses the model couldn't predict last.
# Why it matters: The recommended route might not be the one most likely to get riders there on time.
def test_ranked_by_latest_arrival_then_usual_with_unpredicted_buses_last(monkeypatch):
    routes = [score("A", [], None, [], legs((20, 25))), score("B", [], None, [], legs((18, 25))),
              score("C", [], None, [], legs((24, 24))), score("D", [], None, [], legs((10, 10)), predicted=False)]
    monkeypatch.setattr(reliability, "trip_routes", lambda *args: (routes, ["Bus 86"], ["Bus 1"]))
    assert ranked_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY) == (
        [routes[2], routes[1], routes[0], routes[3]], ["Bus 86"], ["Bus 1"])


# What it checks: The MBTA gets 5 s and the model 30 s; timing the buses at once gives the same routes, same order.
# Why it matters: A sleeping model takes about 30 s to start, so a shorter wait fails; parallel must not reorder routes.
def test_model_gets_30_seconds_and_parallel_timing_keeps_the_order(services, monkeypatch):
    one_at_a_time = trip_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY)
    assert services.timeouts[:2] == [5, 30]  # the MBTA schedule, then the model
    monkeypatch.setattr(reliability, "PARALLEL", 4)
    assert trip_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY) == one_at_a_time


# What it checks: When the model fails once, it's asked again (MBTA, model, model) and Bus 66 still gets Medium.
# Why it matters: One short network blip would turn a predicted bus into a timetable-only one.
def test_a_failed_call_is_tried_once_more(services):
    services.fail["model"] = 1
    routes, unavailable, _ = trip_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY)
    assert (routes[0].name, routes[0].level, unavailable) == ("Bus 66", "Medium", [])
    assert [url.split("?")[0] for url in services.urls()[:3]] == [
        "https://api-v3.mbta.com/schedules", reliability.MODEL_URL, reliability.MODEL_URL]


# What it checks: Model down: each bus is timed by the timetable (66 at 8:12, 86 at 8:15), with no level, and logged.
# Why it matters: Riders would lose bus options whenever the model is down, instead of getting timetable times.
def test_model_down_times_each_bus_by_the_timetable(services, capsys):
    services.fail["model"] = 4  # both tries, for both buses
    routes, unavailable, _ = trip_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY)
    # Bus 66 leaves as you reach the stop (no wait); Bus 86 leaves at 8:09, so a 4-minute wait, then the ride
    assert [(r.name, [(leg.label, leg.med, leg.p90) for leg in r.legs[1:-1]], r.level) for r in routes[:2]] == [
        ("Bus 66", [("Bus 66 to Harvard", 7, 7)], None),
        ("Bus 86", [("Wait for Bus 86", 4, 4), ("Bus 86 to Harvard", 6, 6)], None)]
    assert unavailable == []
    timetable = parse_qs(urlsplit(services.urls()[3]).query)
    assert {key: value[0] for key, value in timetable.items()} == {
        "filter[trip]": "66-0", "filter[stop]": "76123", "filter[date]": "2026-11-02"}
    events = [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()]
    assert events == ["retry", "model_failed", "retry", "model_failed"]


# What it checks: With the MBTA down, only the walk is left, both buses are unavailable, and each failure is logged.
# Why it matters: An MBTA outage would crash planning, or wrongly say the buses are finished for the night.
def test_mbta_down_leaves_walking_and_lists_the_buses_as_unavailable(services, capsys):
    services.fail["mbta"] = 4
    routes, unavailable, finished = trip_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY)
    assert [r.name for r in routes] == ["Walk"]
    assert (unavailable, finished) == (["Bus 66", "Bus 86"], [])
    errors = [json.loads(line) for line in capsys.readouterr().out.splitlines() if '"ERROR"' in line]
    assert [(e["event"], e["bus"]) for e in errors] == [("mbta_failed", "Bus 66"), ("mbta_failed", "Bus 86")]


# What it checks: Kendall Sq to Waltham Center (no bus, walk over 60-min cap) gives no routes, only asks for the walk.
# Why it matters: Riders would be offered an hours-long walk, and we'd call the MBTA and model for nothing.
def test_no_bus_and_a_long_walk_give_no_routes_and_ask_nothing(services):
    assert ranked_routes(*trip_between("Kendall Square", "Waltham Center"), 480, SERVICE_DAY) == ([], [], [])
    assert [url.startswith(reliability.WALK_ROUTER_URL) for url in services.urls()] == [True]  # only the walk is asked


# What it checks: Clock times before 3 AM count as late that night (00:30 is minute 1470) and turn back the same.
# Why it matters: Late-night trips would be put on the wrong day and get the wrong buses.
@pytest.mark.parametrize("clock, minute", [("08:00", 480), ("14:24", 864), ("03:00", 180),
                                           ("00:30", 1470), ("02:59", 1619)])
def test_times_before_3am_count_as_late_that_night(clock, minute):
    assert to_minute(clock) == minute
    assert hhmm(minute) == clock


# What it checks: MBTA (with seconds) and model (minutes only) times become service minutes; Tuesday keeps its date.
# Why it matters: Buses after midnight would look like they leave before the trip starts.
@pytest.mark.parametrize("timestamp, minutes", [
    ("2026-11-02T08:04:00-05:00", 484),
    ("2026-11-03T00:00:00-05:00", 1440),
    ("2026-11-03T03:02-05:00", 1622),
])
def test_service_times_keep_the_date(timestamp, minutes):
    assert service_minutes(timestamp, SERVICE_DAY) == minutes


# What it checks: At 00:34 the MBTA is asked for Monday's timetable at 24:34; a bus ending its trip (None) is skipped.
# Why it matters: After midnight riders would get the next day's buses, or none at all.
def test_departures_ask_for_the_service_day_timetable_after_midnight(services):
    services.schedule["66"] = ["2026-11-03T00:37:00-05:00", "2026-11-03T00:50:00-05:00", None]
    assert departures("2561", "66", to_minute("00:34"), SERVICE_DAY) == [(1477, "66-0"), (1490, "66-1")]
    query = parse_qs(urlsplit(services.urls()[0]).query)
    assert {key: value[0] for key, value in query.items()} == {
        "filter[stop]": "2561", "filter[route]": "66", "filter[date]": "2026-11-02",
        "filter[min_time]": "24:34", "sort": "departure_time", "page[limit]": "3"}


# What it checks: At 00:12 the model is asked about 2026-11-03T00:12 (next date); its answer becomes minutes 1461, 1468.
# Why it matters: The model would predict for the wrong day, giving wrong late-night arrival times.
def test_model_gets_the_trip_and_next_date_after_midnight(services):
    services.arrival["66"] = ("2026-11-03T00:21-05:00", "2026-11-03T00:28-05:00")
    assert bus_arrival("66", "2561", "76123", to_minute("00:12"), SERVICE_DAY) == (1461, 1468)
    assert json.loads(services.requests[0].data) == {
        "route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": "2026-11-03T00:12"}


# What it checks: The service day and "today" or "tomorrow" follow the Boston clock, even on a UTC server clock.
# Why it matters: On Cloud Run (UTC), 10 PM Monday is already Tuesday, so riders would get the wrong day's timetable.
@pytest.mark.parametrize("utc_now, leave_at, expected", [
    (datetime(2026, 11, 4, 14, 0), "09:00", (date(2026, 11, 4), "today")),     # Wednesday 9 AM, leaving now
    (datetime(2026, 11, 4, 14, 0), "08:45", (date(2026, 11, 4), "today")),     # 15 minutes ago still counts as today
    (datetime(2026, 11, 4, 14, 0), "08:00", (date(2026, 11, 5), "tomorrow")),  # an hour ago means tomorrow
    (datetime(2026, 11, 7, 15, 0), "10:00", (date(2026, 11, 7), "today")),     # Saturday gets Saturday's timetable
    (datetime(2026, 11, 3, 3, 0), "23:30", (date(2026, 11, 2), "today")),      # Monday 10 PM, later that evening
    (datetime(2026, 11, 3, 3, 0), "01:00", (date(2026, 11, 2), "tomorrow")),   # Monday 10 PM, 1 AM that night
    (datetime(2026, 11, 3, 6, 30), "01:45", (date(2026, 11, 2), "today")),     # 1:30 AM Tuesday is still Monday's service
    (datetime(2026, 11, 3, 6, 30), "08:00", (date(2026, 11, 3), "today")),     # 1:30 AM, asking about 8 AM this morning
])
def test_service_day_follows_the_boston_clock(monkeypatch, utc_now, leave_at, expected):
    utc_now = utc_now.replace(tzinfo=UTC)
    clock = SimpleNamespace(now=lambda tz=None: utc_now.astimezone(tz) if tz else utc_now)
    monkeypatch.setattr(reliability, "datetime", clock)
    assert service_day(to_minute(leave_at)) == expected


# What it checks: Every MBTA and model request in a trip uses the given service date (2026-11-02).
# Why it matters: Parts of one trip could be timed against different days' timetables.
def test_the_given_date_is_used_for_every_request_in_a_trip(services):
    trip_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY)
    schedules = [url for url in services.urls() if "mbta.com" in url]
    model_calls = [r for r in services.requests if getattr(r, "full_url", "") == reliability.MODEL_URL]
    assert [parse_qs(urlsplit(url).query)["filter[date]"] for url in schedules] == [["2026-11-02"]] * 2
    assert [json.loads(r.data)["scheduled"][:10] for r in model_calls] == ["2026-11-02"] * 2


# What it checks: MODEL_URL and RAG_URL come from settings (read at load, so reloaded), else the Docker network names.
# Why it matters: The api would call the wrong model or rag address on Cloud Run or in Docker.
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


# What it checks: An MBTA HTTP error (like 429), non-JSON, or JSON missing fields leaves both buses unavailable, logged.
# Why it matters: One bad MBTA answer (like going over its keyless limit) would crash the whole chat.
@pytest.mark.parametrize("bad_answer", ["http 429", "not json", "missing fields"])
def test_every_kind_of_bad_mbta_answer_leaves_the_bus_unavailable(bad_answer, services, monkeypatch, capsys):
    import io
    from urllib.error import HTTPError

    answer_for_others = services.urlopen

    def mbta_breaks(request, timeout=None):
        url = getattr(request, "full_url", request)
        if "mbta.com" not in url:
            return answer_for_others(request, timeout)
        if bad_answer == "http 429":
            raise HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO(b'{"errors": []}'))
        if bad_answer == "not json":
            return io.BytesIO(b"<html>Service Unavailable</html>")
        return io.BytesIO(b'{"data": [{"attributes": {}}]}')  # no departure_time

    monkeypatch.setattr(reliability.urllib.request, "urlopen", mbta_breaks)
    routes, unavailable, _ = trip_routes(*trip_between(SEC, WIDENER), 480, SERVICE_DAY)
    assert [r.name for r in routes] == ["Walk"]
    assert unavailable == ["Bus 66", "Bus 86"]
    events = [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()]
    assert events.count("mbta_failed") == 2


# What it checks: The whole walk (25 min, SEC to Widener) comes from the walking router, asked once for both directions.
# Why it matters: Riders would get rough walk times, and we'd call the router more than needed.
def test_whole_walk_comes_from_the_router_and_is_asked_once(services):
    sec, widener = trip_between(SEC, WIDENER)[:2]
    assert reliability.walk_route(sec, widener)[0] == 25
    assert reliability.walk_route(widener, sec)[0] == 25
    assert [url.startswith(reliability.WALK_ROUTER_URL) for url in services.urls()] == [True]


# What it checks: Router down: the walk uses the straight-line estimate (23 min) and line; router is asked next time.
# Why it matters: A router outage would leave no walking option, or the estimate would stick after the router is back.
def test_whole_walk_falls_back_to_the_estimate_when_the_router_is_down(services, capsys):
    services.fail["walk"] = 2
    sec, widener = trip_between(SEC, WIDENER)[:2]
    assert reliability.walk_route(sec, widener) == (23, [[sec.lat, sec.lon], [widener.lat, widener.lon]])
    assert [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()] == ["retry", "walk_router_failed"]
    assert reliability.walk_route(sec, widener)[0] == 25  # the router answers this time


# Longwood -> Central Square at 8:00 has no single bus; the 66 to N Harvard St then the 70 is one of the two connections.
# Worked by hand from these fake times: reach Tremont St @ Huntington Ave at 8:11 (an 11-minute walk), wait 4 for the
# 8:15 Bus 66, ride to 8:41 (latest 8:49), walk 1 to Western Ave @ Travis St (8:42), wait 8 for the 8:50 Bus 70, ride to
# 9:01 (latest 9:12), walk 1. Usual 62, latest 62 + sqrt(1 + 8² + 1 + 11² + 1) = 75.7 -> 76, gap 14 -> Low.
def connection_times(services, bus_70_leaves="08:50"):
    services.schedule.update({"66": ["2026-11-02T08:15:00-05:00"], "70": [f"2026-11-02T{bus_70_leaves}:00-05:00"],
                              "1": ["2026-11-02T08:55:00-05:00"]})
    services.arrival.update({"66": ("2026-11-02T08:41-05:00", "2026-11-02T08:49-05:00"),
                             "70": ("2026-11-02T09:01-05:00", "2026-11-02T09:12-05:00"),
                             "1": ("2026-11-02T09:30-05:00", "2026-11-02T09:40-05:00")})
    origin, destination = find_place("Longwood Medical Area"), find_place("Central Square")
    routes, _, _ = trip_routes(origin, destination, transfer_options(origin, destination), 480, SERVICE_DAY)
    return next(route for route in routes if route.name == "Bus 66 → Bus 70")


# What it checks: The 66 then 70 connection is timed leg by leg (usual 62, latest 76, Low); the 70 is asked after 8:42.
# Why it matters: Riders changing buses would see wrong waits and arrival times, or a second bus they can't catch.
def test_a_connection_is_timed_bus_by_bus(services):
    route = connection_times(services)
    assert [(leg.label, leg.med, leg.p90) for leg in route.legs] == [
        ("Walk to Tremont St @ Huntington Ave", 11, 12),
        ("Wait for Bus 66", 4, 4),
        ("Bus 66 to N Harvard St @ Western Ave", 26, 34),
        ("Walk to Western Ave @ Travis St", 1, 2),
        ("Wait for Bus 70", 8, 8),
        ("Bus 70 to Massachusetts Ave @ Pearl St", 11, 22),
        ("Walk to Central Square", 1, 2)]
    assert (route.med, route.p90, route.level) == (62, 76, "Low")
    (first_start, first_end), (second_start, second_end) = route.bus  # two bus parts, the change walk between them
    assert first_start < first_end < second_start < second_end < len(route.path) - 1
    # the second bus is asked for after the first one usually arrives plus the walk: 8:41 + 1 = 8:42
    bus_70_asked = [url for url in services.urls() if "filter%5Broute%5D=70" in url][0]
    assert "filter%5Bmin_time%5D=08%3A42" in bus_70_asked


# What it checks: If the 70 leaves at 8:48, a late 66 (8:49, plus 1-min walk) misses it; the wait says so, rated Low.
# Why it matters: Riders would trust a connection that often fails and get stranded at the change stop.
def test_a_tight_connection_says_so_and_is_rated_low(services):
    route = connection_times(services, bus_70_leaves="08:48")
    assert ("Wait for Bus 70 (a late Bus 66 can miss it)", 6, 6) in [(leg.label, leg.med, leg.p90) for leg in route.legs]
    assert route.level == "Low"


# What it checks: With no more first buses that night, or no second bus after the first arrives, it's finished.
# Why it matters: Riders would be offered a connection that can't be made that night.
@pytest.mark.parametrize("no_more", ["66", "70"])
def test_a_connection_with_no_more_buses_is_finished(no_more, services):
    services.schedule.update({"66": ["2026-11-02T08:15:00-05:00"], "70": ["2026-11-02T08:50:00-05:00"],
                              "1": ["2026-11-02T08:55:00-05:00"], no_more: []})
    origin, destination = find_place("Longwood Medical Area"), find_place("Central Square")
    _, _, finished = trip_routes(origin, destination, transfer_options(origin, destination)[:1], 480, SERVICE_DAY)
    assert finished == ["Bus 66 → Bus 70"]


# What it checks: The MBTA failing during a connection leaves it unavailable, like a single bus.
# Why it matters: An MBTA outage would crash planning, or wrongly call the connection finished for the night.
def test_a_connection_is_unavailable_when_the_mbta_fails(services):
    services.fail["mbta"] = 2  # both tries for the first bus
    origin, destination = find_place("Longwood Medical Area"), find_place("Central Square")
    _, unavailable, _ = trip_routes(origin, destination, transfer_options(origin, destination)[:1], 480, SERVICE_DAY)
    assert unavailable == ["Bus 66 → Bus 70"]


# What it checks: With MBTA_API_KEY set (Secret Manager on Cloud Run), lookups send it as X-api-key; else they don't.
# Why it matters: Without the key the deployed api would hit the MBTA's lower keyless limit and get 429s.
def test_mbta_key_is_sent_only_when_set(services, monkeypatch):
    monkeypatch.setattr(reliability, "MBTA_KEY", "")
    departures("2561", "66", to_minute("08:00"), SERVICE_DAY)
    assert isinstance(services.requests[-1], str)
    monkeypatch.setattr(reliability, "MBTA_KEY", "test-key")
    departures("2561", "66", to_minute("08:00"), SERVICE_DAY)
    assert services.requests[-1].get_header("X-api-key") == "test-key"
