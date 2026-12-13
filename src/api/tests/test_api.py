# Checks the endpoints the page calls, sending real requests through FastAPI and all of our chat and route code.
# Only the outside services are fake (conftest.py), so these are the api's integration tests.
import io
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from urllib.error import URLError
from urllib.parse import parse_qs, quote, urlsplit

import pytest
from conftest import SEC, WIDENER
from fastapi.testclient import TestClient

from beyond_eta_api import app as app_module
from beyond_eta_api import chat, places, rag, reliability
from beyond_eta_api.app import app
from beyond_eta_api.chat import ROUTES_ONLY, UNAVAILABLE
from beyond_eta_api.schemas import TripRequest
from beyond_eta_api.stops_table import PLACES

client = TestClient(app)


# What it checks: GET /health answers {"status": "ok"}.
# Why it matters: it is the api's simple up-check; if it broke, a working api would look down.
def test_health():
    assert client.get("/health").json() == {"status": "ok"}


# What it checks: SEC to Widener at 8:00 ranks Bus 66, Walk, Bus 86 by latest arrival, with times, maps and notice.
# Why it matters: this is the main answer riders see; wrong times or order would send them on a slower or riskier route.
def test_chat_ranks_routes_by_latest_arrival(gemini):
    # SEC -> Widener at 8:00, worked out by hand:
    # Bus 66: walk 5 (latest 6), reach the stop 8:05 as the bus leaves, arrive 8:13 (latest 8:20)
    #   so ride 8 (15), walk 5 (6)
    #   usual 18, latest 18 + sqrt(1² + 7² + 1²) = 25.1 -> 25, gap 7 -> Medium
    # Bus 86: wait 4 (leaves 8:09), ride 7 (14), usual 21, latest 28, Medium. Walk: usual 25, latest 25 + 2 = 27 -> High
    data = client.post("/chat", json={"message": "SEC to Widener at 8am"}).json()
    assert data["reply"] == "Take Bus 66."
    assert [(r["name"], r["med"], r["p90"], r["level"]) for r in data["trips"][0]["routes"]] == [
        ("Bus 66", 18, 25, "Medium"), ("Walk", 25, 27, "High"), ("Bus 86", 21, 28, "Medium")]
    assert data["trips"][0]["routes"][0]["departures"] == ["08:05", "08:15", "08:25"]
    # Each route's own map line: the walk to the stop, the bus along the streets, the walk to Widener (all along the
    # streets); bus marks the bus part, between the two walks.
    sec, widener = list(PLACES[SEC]), list(PLACES[WIDENER])
    bus_path, [(first, last)] = data["trips"][0]["routes"][0]["path"], data["trips"][0]["routes"][0]["bus"]
    assert (bus_path[0], bus_path[-1]) == (sec, widener)
    assert 1 < first < last < len(bus_path) - 2 and last - first > 10
    assert data["trips"][0]["routes"][1]["path"] == [sec, widener]  # walking stays a straight line
    assert data["trips"][0]["routes"][1]["bus"] is None
    assert "no_more_buses" not in gemini.facts()["trips"][0]
    assert data["trips"][0]["focus"] == "Bus 66"
    assert data["trips"][0]["trip"] == {"origin": SEC, "destination": WIDENER, "leave_at": "08:00"}
    # Bus 66 stops in Cambridge only at the Harvard busway (Harvard Square): of the fake reports, only the recent one
    # naming Harvard Square is kept, cut to 30 words, with its report, page and link
    assert data["notices"] == [{"text": "Sidewalk work at Harvard Square " + " ".join(f"word{i}" for i in range(25)) + " …",
                                "report": "2026 Week of November 9", "page": 2, "url": "https://example.org/nov9.pdf"}]


# What it checks: Widener to SEC uses the stops for that direction (22549 to 2553) in the model call and the steps.
# Why it matters: the wrong side of the street would send riders to a stop where the bus goes the other way.
def test_reverse_trip_uses_the_stops_for_that_direction(gemini, services):
    gemini.trip = TripRequest(origin=WIDENER, destination=SEC, leave_at="08:00", route=None)
    data = client.post("/chat", json={"message": "Widener to SEC at 8am"}).json()
    bus = next(r for r in data["trips"][0]["routes"] if r["name"] == "Bus 66")
    assert (bus["path"][0], bus["path"][-1]) == (list(PLACES[WIDENER]), list(PLACES[SEC]))
    model = json.loads(services.requests[1].data)
    assert (model["start_id"], model["stop_id"]) == ("22549", "2553")
    assert [leg["label"] for leg in bus["legs"]] == [
        "Walk to Harvard Sq @ Garden St - Dawes Island", "Bus 66 to N Harvard St @ S Campus Dr", f"Walk to {SEC}"]


# What it checks: asking about Bus 86 focuses it (Bus 66 still first) and adds its streets to the construction search.
# Why it matters: riders asking about a route expect that route and its roadwork news, not just the best route.
def test_asked_route_is_shown_and_searched_for_construction(gemini, services):
    gemini.trip = TripRequest(origin=SEC, destination=WIDENER, leave_at="08:00", route="Bus 86")
    data = client.post("/chat", json={"message": "How is Bus 86?"}).json()
    assert data["trips"][0]["focus"] == "Bus 86"
    assert data["trips"][0]["routes"][0]["name"] == "Bus 66"  # still ranked first
    # Bus 86 also passes Mt Auburn St @ University Rd, so the search names those streets, and both recent reports fit
    assert services.urls()[-1].endswith(quote("Construction on Mt Auburn St, University Rd, Harvard Sq"))
    assert [n["url"] for n in data["notices"]] == ["https://example.org/nov9.pdf", "https://example.org/nov16.pdf"]
    assert gemini.facts()["asked_about"] == "Bus 86"


# What it checks: small talk, a missing start, or a start we don't cover gets a reply only, with no outside calls.
# Why it matters: Gemini is told what's missing so it can ask, and no calls are spent on a trip we can't plan.
@pytest.mark.parametrize("origin, destination, problem", [
    (None, None, {}),
    (None, WIDENER, {"missing": ["start"]}),
    ("other", WIDENER, {"not_covered": ["start"]}),
])
def test_message_without_a_trip_we_cover_gets_a_reply_only(origin, destination, problem, gemini, services):
    gemini.trip = TripRequest(origin=origin, destination=destination, leave_at=None, route=None)
    gemini.reply = "Where are you starting from?"
    data = client.post("/chat", json={"message": "hi"}).json()
    assert data == {"reply": "Where are you starting from?", "trips": [], "notices": [], "alerts": []}
    assert {key: gemini.facts()[key] for key in problem} == problem
    assert services.requests == []


# What it checks: Museum of Fine Arts to Waltham Center (no bus or one-change pair on our first 4 routes) gets no trips.
# Why it matters: walking is over an hour too, so riders need a clear "no bus" reply, not a made-up route.
def test_places_no_bus_connects_get_a_reply_saying_so(gemini, services):
    gemini.trip = TripRequest(origin="Museum of Fine Arts", destination="Waltham Center", leave_at="08:00", route=None)
    data = client.post("/chat", json={"message": "Museum of Fine Arts to Waltham Center"}).json()
    assert data["trips"] == []
    assert gemini.facts()["trips"][0]["no_bus_nearby"] is True
    assert gemini.facts()["trips"][0]["routes"] == []
    assert [url.startswith(reliability.WALK_ROUTER_URL) for url in services.urls()] == [True]  # only the walk is asked


# What it checks: if Gemini can't be reached or its answer doesn't fit TripRequest, the fixed message is sent.
# Why it matters: riders get a clear "assistant is down" message, not an error, and no MBTA or model calls are made.
@pytest.mark.parametrize("unreachable", [True, False])
def test_unreadable_message_gives_the_fixed_message(unreachable, gemini, services):
    if unreachable:
        gemini.trip = None
    else:
        gemini.unreadable = True
    data = client.post("/chat", json={"message": "SEC to Widener at 8am"}).json()
    assert data["reply"] == UNAVAILABLE
    assert data["trips"] == []
    assert len(gemini.calls) == 1
    assert services.requests == []


# What it checks: if Gemini can't write the reply (unreachable like the 10/22 outage, or empty text), routes still show.
# Why it matters: riders still get their routes, and aren't told "the assistant is down" while routes are on screen.
@pytest.mark.parametrize("reply", [None, ""])
def test_routes_still_show_if_gemini_fails_to_write(reply, gemini):
    gemini.reply = reply
    data = client.post("/chat", json={"message": "SEC to Widener at 8am"}).json()
    assert data["reply"] == ROUTES_ONLY  # not "the assistant is down" while routes are on screen
    assert [r["name"] for r in data["trips"][0]["routes"]] == ["Bus 66", "Walk", "Bus 86"]


# What it checks: at 1:40 AM Bus 86 (done for the night) is left out and Gemini is told; once Bus 66 stops, only Walk.
# Why it matters: riders must not be sent to wait for a bus that isn't coming tonight.
def test_late_night_leaves_out_buses_that_stopped_and_tells_gemini(gemini, services):
    # Leave 1:40 AM, reach the stop 1:45: Bus 66 still has a 1:50 trip, Bus 86 is done for the night
    # Bus 66: walk 5, wait 5, ride 1:50 -> 1:59 (latest 2:06) = 9 (16), walk 5:
    #   usual 24, latest 31, behind walking (25, 27)
    gemini.trip = TripRequest(origin=SEC, destination=WIDENER, leave_at="01:40", route=None)
    services.schedule = {"66": ["2026-11-03T01:50:00-05:00"], "86": []}
    services.arrival["66"] = ("2026-11-03T01:59-05:00", "2026-11-03T02:06-05:00")
    data = client.post("/chat", json={"message": "SEC to Widener at 1:40am"}).json()
    assert [(r["name"], r["med"], r["p90"]) for r in data["trips"][0]["routes"]] == [("Walk", 25, 27), ("Bus 66", 24, 31)]
    assert gemini.facts()["trips"][0]["no_more_buses"] == ["Bus 86"]
    assert gemini.facts()["trips"][0]["routes"][1]["arrive_usual"] == "2:04 AM"

    services.schedule["66"] = []
    data = client.post("/chat", json={"message": "SEC to Widener at 1:40am"}).json()
    assert [r["name"] for r in data["trips"][0]["routes"]] == ["Walk"]
    assert gemini.facts()["trips"][0]["no_more_buses"] == ["Bus 66", "Bus 86"]


# What it checks: trips over midnight or 3 AM keep full dates: the page gets right minutes, Gemini right arrival times.
# Why it matters: a wrong day would give late-night riders nonsense trip times and arrival clock times.
@pytest.mark.parametrize("leave_at, scheduled, predicted, latest, expected_minutes, expected_arrival", [
    ("23:50", "2026-11-02T23:59:00-05:00", "2026-11-03T00:06-05:00", "2026-11-03T00:13-05:00", (21, 28), "12:11 AM"),
    ("02:50", "2026-11-03T02:55:00-05:00", "2026-11-03T03:02-05:00", "2026-11-03T03:09-05:00", (17, 24), "3:07 AM"),
    ("02:50", "2026-11-03T02:55:00-05:00", "2026-11-03T02:59-05:00", "2026-11-03T03:06-05:00", (14, 21), "3:04 AM"),
])
def test_chat_keeps_nighttime_arrivals_on_the_correct_day(
    leave_at, scheduled, predicted, latest, expected_minutes, expected_arrival, gemini, services,
):
    gemini.trip = TripRequest(origin=SEC, destination=WIDENER, leave_at=leave_at, route=None)
    services.schedule = {"66": [scheduled], "86": []}
    services.arrival["66"] = (predicted, latest)

    response = client.post("/chat", json={"message": f"SEC to Widener at {leave_at}"})
    assert response.status_code == 200
    data = response.json()
    bus_route = next(r for r in data["trips"][0]["routes"] if r["name"] == "Bus 66")
    bus_facts = next(r for r in gemini.facts()["trips"][0]["routes"] if r["name"] == "Bus 66")

    assert bus_route["level"] == "Medium"
    assert (bus_route["med"], bus_route["p90"]) == expected_minutes
    assert bus_facts["arrive_usual"] == expected_arrival
    assert json.loads(services.requests[1].data)["scheduled"] == scheduled[:16]


# What it checks: the message is trimmed and the earlier conversation goes to Gemini, for reading and for the reply.
# Why it matters: follow-ups like "at 8am" only make sense with the earlier messages.
def test_message_is_trimmed_and_history_passed_to_gemini(gemini):
    history = [{"role": "user", "text": "SEC to Widener"}, {"role": "app", "text": "When?"}]
    client.post("/chat", json={"message": "  at 8am  ", "history": history})
    assert gemini.calls[0] == "Conversation so far\nuser: SEC to Widener\napp: When?\n\nNew message\nat 8am"
    assert gemini.facts()["conversation"] == "user: SEC to Widener\napp: When?"  # for the reply too


# What it checks: no time means leaving now in Boston: on a UTC server like Cloud Run, 1 AM UTC is 8 PM the day before.
# Why it matters: on Cloud Run's UTC clock riders would otherwise get buses for the wrong hour or day.
def test_no_time_given_means_now_in_boston(gemini, services, monkeypatch):
    utc_now = datetime(2026, 11, 3, 1, 0, tzinfo=UTC)
    monkeypatch.setattr(chat, "datetime", SimpleNamespace(now=lambda tz=None: utc_now.astimezone(tz) if tz else utc_now))
    gemini.trip = TripRequest(origin=SEC, destination=WIDENER, leave_at=None, route=None)
    services.schedule = {"66": ["2026-11-02T20:06:00-05:00"], "86": ["2026-11-02T20:10:00-05:00"]}
    services.arrival = {
        "66": ("2026-11-02T20:15-05:00", "2026-11-02T20:22-05:00"),
        "86": ("2026-11-02T20:19-05:00", "2026-11-02T20:26-05:00"),
    }
    data = client.post("/chat", json={"message": "SEC to Widener"}).json()
    assert data["trips"][0]["trip"]["leave_at"] == "20:00"
    assert gemini.facts()["trips"][0]["leave_at"] == "8:00 PM"
    assert "filter%5Bmin_time%5D=20%3A05" in services.urls()[0]  # buses after reaching the stop at 8:05 PM


# What it checks: empty, blank, over-500-character or non-text messages, or a bad history role, get 422 before any call.
# Why it matters: bad input is stopped early, so it can't crash the chat or use up Gemini and MBTA calls.
@pytest.mark.parametrize("body", [
    {},
    {"message": ""},
    {"message": "   "},
    {"message": "x" * 501},
    {"message": 5},
    {"message": "hi", "history": [{"role": "bot", "text": "hello"}]},
])
def test_bad_requests_are_rejected_before_any_call(body, gemini, services):
    assert client.post("/chat", json=body).status_code == 422
    assert gemini.calls == [] and services.requests == []


# What it checks: a message of exactly 500 characters is accepted.
# Why it matters: the length limit must not turn away riders who type right up to it.
def test_longest_allowed_message_is_accepted():
    assert client.post("/chat", json={"message": "x" * 500}).status_code == 200


# What it checks: the browser's pre-check lets the page at localhost:8080 call the api at localhost:8000.
# Why it matters: without it the browser would block every chat request from the page when run locally.
def test_page_is_allowed_to_call_the_api():
    response = client.options("/chat", headers={"Origin": "http://localhost:8080", "Access-Control-Request-Method": "POST"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:8080"


# What it checks: with the MBTA down the chat still answers (200) with walking only, telling Gemini the buses are out.
# Why it matters: Javier's MS3 question: an MBTA failure used to return a 500, leaving riders with no answer at all.
def test_mbta_down_still_answers_with_walking(gemini, services):
    services.fail["mbta"] = 4
    response = client.post("/chat", json={"message": "SEC to Widener at 8am"})
    assert response.status_code == 200
    assert [r["name"] for r in response.json()["trips"][0]["routes"]] == ["Walk"]
    assert gemini.facts()["trips"][0]["unavailable"] == ["Bus 66", "Bus 86"]


# What it checks: each chat writes one JSON "chat" log line (trip, routes, reply written), after lines like rag_failed.
# Why it matters: so a bad answer can be traced in Cloud Logging.
def test_each_chat_writes_one_log_line(services, capsys):
    services.fail["rag"] = 1
    client.post("/chat", json={"message": "SEC to Widener at 8am"})
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [line["event"] for line in lines] == ["rag_failed", "chat"]
    chat_line = lines[-1]
    assert (chat_line["severity"], chat_line["origin"], chat_line["leave_at"], chat_line["notices"]) == (
        "INFO", SEC, "08:00", 0)
    assert chat_line["legs"][0]["routes"][0] == {"name": "Bus 66", "usual": 18, "latest": 25, "level": "Medium"}
    assert chat_line["reply_written"] is True


# /warm wakes the model (its /health) and rag (a real search) in the background, at most once a minute.
# Threads are replaced so the wake-up runs right away; urlopen is replaced so nothing leaves the machine.
@pytest.fixture
def wakes(monkeypatch):
    woken = []
    fake_thread = lambda target, args, daemon: SimpleNamespace(start=lambda: target(*args))  # noqa: E731
    monkeypatch.setattr(app_module.threading, "Thread", fake_thread)
    monkeypatch.setattr(app_module, "urlopen", lambda url, timeout: woken.append((url, timeout)) or io.BytesIO())
    monkeypatch.setitem(app_module.last_wake, "at", float("-inf"))
    return woken


# What it checks: POST /warm answers 202 at once and wakes the model (its /health) and rag (a real search).
# Why it matters: the first question after a quiet spell isn't slowed by services that were asleep.
def test_warm_wakes_the_model_and_rag_and_answers_at_once(wakes):
    response = client.post("/warm")
    assert (response.status_code, response.json()) == (202, {"status": "waking"})
    model_health = reliability.MODEL_URL.rsplit("/", 1)[0] + "/health"
    assert wakes == [(model_health, 60), (f"{rag.RAG_URL}/search?q=construction", 60)]


# What it checks: /warm calls 30 seconds apart wake the services only once; after 61 seconds they wake again.
# Why it matters: repeated page loads must not flood the model and rag with wake-up calls.
def test_warm_wakes_at_most_once_a_minute(wakes, monkeypatch):
    clock = iter([1000.0, 1030.0, 1061.0])
    monkeypatch.setattr(app_module, "monotonic", lambda: next(clock))  # only the api's clock, not the test client's
    for _ in range(3):
        assert client.post("/warm").status_code == 202
    assert len(wakes) == 4  # at 1000 s and 1061 s, not at 1030 s


# What it checks: a wake-up that fails (model down) only writes a wake_failed log line instead of raising.
# Why it matters: a down service must not crash the background wake-up.
def test_a_failed_wake_up_is_only_logged(monkeypatch, capsys):
    def down(url, timeout):
        raise URLError("model is down")
    monkeypatch.setattr(app_module, "urlopen", down)
    app_module.wake("model", "http://model:8001/health")
    line = json.loads(capsys.readouterr().out)
    assert (line["event"], line["service"]) == ("wake_failed", "model")


# What it checks: SEC to Widener and back is two legs; leg 2 leaves 8:18 (usual Bus 66 arrival) from return stops.
# Why it matters: riders with a stop on the way need each leg timed from when they actually get there.
def test_a_trip_with_a_stop_is_planned_leg_by_leg(gemini, services):
    gemini.trip = TripRequest(origin=SEC, stops=[WIDENER], destination=SEC, leave_at="08:00", route=None)
    data = client.post("/chat", json={"message": "SEC to Widener and back to the SEC"}).json()
    assert [(plan["trip"]["origin"], plan["trip"]["destination"], plan["trip"]["leave_at"]) for plan in data["trips"]] == [
        (SEC, WIDENER, "08:00"), (WIDENER, SEC, "08:18")]
    assert data["trips"][0]["focus"] == "Bus 66"
    assert [leg["leave_at"] for leg in gemini.facts()["trips"]] == ["8:00 AM", "8:18 AM"]
    model_calls = [json.loads(r.data) for r in services.requests if getattr(r, "full_url", "") == reliability.MODEL_URL]
    second_leg_model_call = model_calls[2]  # after leg 1's two buses
    assert (second_leg_model_call["start_id"], second_leg_model_call["stop_id"]) == ("22549", "2553")


# What it checks: a stop on the way we don't cover gets a reply only ("stop 1" not covered), with no outside calls.
# Why it matters: we don't plan half a trip, and the rider is told which place we can't reach.
def test_a_stop_we_dont_cover_gets_a_reply_only(gemini, services):
    gemini.trip = TripRequest(origin=SEC, stops=["other"], destination=WIDENER, leave_at="08:00", route=None)
    data = client.post("/chat", json={"message": "SEC to Logan Airport to Widener"}).json()
    assert data["trips"] == []
    assert gemini.facts()["not_covered"] == ["stop 1"]
    assert services.requests == []


# What it checks: Kendall to Waltham Center has no bus, two-bus trip or walk under an hour; later legs aren't planned.
# Why it matters: planning later legs after an impossible one would give riders a trip they can't make.
def test_a_leg_with_no_route_stops_the_planning(gemini):
    gemini.trip = TripRequest(origin="Kendall Square", stops=["Waltham Center"], destination=SEC, leave_at="08:00",
                              route=None)
    data = client.post("/chat", json={"message": "Kendall Square to Waltham Center to the SEC"}).json()
    assert data["trips"] == []
    assert [(leg["trip"], leg["routes"]) for leg in gemini.facts()["trips"]] == [
        ("Kendall Square to Waltham Center", [])]


# What it checks: Longwood to Central Square (no direct bus) gets two-bus trips; SEC to Widener (direct) gets none.
# Why it matters: riders get a way there when no bus goes direct, without simple trips cluttered by transfers.
def test_connections_are_offered_only_without_a_direct_bus(gemini, services):
    services.schedule.update({"70": ["2026-11-02T08:50:00-05:00"], "1": ["2026-11-02T08:55:00-05:00"]})
    services.arrival.update({"70": ("2026-11-02T09:01-05:00", "2026-11-02T09:12-05:00"),
                             "1": ("2026-11-02T09:30-05:00", "2026-11-02T09:40-05:00")})
    gemini.trip = TripRequest(origin="Longwood Medical Area", destination="Central Square", leave_at="08:00", route=None)
    data = client.post("/chat", json={"message": "Longwood to Central Square"}).json()
    names = {route["name"] for route in data["trips"][0]["routes"]}
    assert {"Bus 66 → Bus 70", "Bus 66 → Bus 1"} <= names
    assert gemini.facts()["trips"][0]["no_bus_nearby"] is True
    assert len(next(r for r in data["trips"][0]["routes"] if r["name"] == "Bus 66 → Bus 70")["bus"]) == 2

    gemini.trip = TripRequest(origin=SEC, destination=WIDENER, leave_at="08:00", route=None)
    data = client.post("/chat", json={"message": "SEC to Widener"}).json()
    assert not any("→" in route["name"] for route in data["trips"][0]["routes"])


# What it checks: with the MBTA down, walking still shows and Gemini is told both buses are out, to open with that.
# Why it matters: riders learn why only walking is offered instead of thinking no buses run.
def test_mbta_down_still_recommends_walking_and_says_why(gemini, services):
    services.fail["mbta"] = 4
    data = client.post("/chat", json={"message": "SEC to Widener at 8am"}).json()
    assert [r["name"] for r in data["trips"][0]["routes"]] == ["Walk"]
    assert gemini.facts()["trips"][0]["unavailable"] == ["Bus 66", "Bus 86"]


# What it checks: with the MBTA and Gemini both down, walking still shows and the fallback reply names the buses.
# Why it matters: riders still learn why the buses are missing even when the assistant can't write.
def test_mbta_and_gemini_down_names_the_missing_buses(gemini, services):
    services.fail["mbta"] = 4
    gemini.reply = None
    data = client.post("/chat", json={"message": "SEC to Widener at 8am"}).json()
    assert [r["name"] for r in data["trips"][0]["routes"]] == ["Walk"]
    assert data["reply"].startswith("Looks like the bus times for Bus 66 and Bus 86 can't be reached right now")
    assert data["reply"].endswith(ROUTES_ONLY)


# What it checks: no route to show (e.g. small talk) and the reply fails, so the "assistant is down" message is sent.
# Why it matters: riders would otherwise get an empty answer with no explanation.
def test_no_routes_and_no_reply_says_the_assistant_is_down(gemini):
    gemini.trip = TripRequest(origin=None, destination=None, leave_at=None, route=None)
    gemini.reply = None
    data = client.post("/chat", json={"message": "hi"}).json()
    assert (data["reply"], data["trips"]) == (UNAVAILABLE, [])


# Canaday Hall (a Harvard Yard dorm, near Widener) isn't in our list: Gemini marks it "other" with the name as written,
# and the address search finds it, so the trip is planned from its coordinates like a listed place.
CANADAY = [{"lat": "42.37508", "lon": "-71.11607", "display_name": "Canaday Hall, Harvard Yard, Cambridge"}]


# What it checks: a place not in our list (Canaday Hall) is found by address search and planned from its coordinates.
# Why it matters: riders can start from any dorm or building near our buses, not just our listed places.
def test_a_place_not_in_the_list_is_found_by_its_address(gemini, services):
    gemini.trip = TripRequest(origin="other", destination=SEC, leave_at="08:00", route=None,
                              origin_as_written="Canaday Hall", destination_as_written="the SEC")
    services.geo["Canaday Hall"] = CANADAY
    data = client.post("/chat", json={"message": "Canaday Hall to the SEC at 8am"}).json()
    assert data["trips"][0]["trip"]["origin"] == "Canaday Hall"
    assert data["trips"][0]["routes"]  # buses and walking, as for a listed place
    assert [u for u in services.urls() if u.startswith(places.GEOCODER_URL)] != []


# What it checks: a place not found, or found far from every stop of ours (Logan Airport), is marked not covered.
# Why it matters: riders are told we don't cover it instead of getting a route from the wrong place.
@pytest.mark.parametrize("answer", [[], [{"lat": "42.3656", "lon": "-71.0096", "display_name": "Logan Airport"}]])
def test_a_place_not_found_or_far_from_our_buses_is_not_covered(answer, gemini, services):
    gemini.trip = TripRequest(origin="other", destination=SEC, leave_at="08:00", route=None, origin_as_written="Somewhere")
    services.geo["Somewhere"] = answer
    data = client.post("/chat", json={"message": "Somewhere to the SEC"}).json()
    assert data["trips"] == [] and gemini.facts()["not_covered"] == ["start"]


# What it checks: address search down: not covered for now, but not remembered, so the next question searches again.
# Why it matters: one short outage would otherwise block that place for every later question.
def test_address_search_down_is_tried_again_next_time(gemini, services):
    gemini.trip = TripRequest(origin="other", destination=SEC, leave_at="08:00", route=None, origin_as_written="Canaday Hall")
    services.geo["Canaday Hall"] = CANADAY
    services.fail["geo"] = 1
    assert client.post("/chat", json={"message": "Canaday Hall to the SEC"}).json()["trips"] == []
    assert client.post("/chat", json={"message": "Canaday Hall to the SEC"}).json()["trips"] != []


# What it checks: the same place is searched once; later questions reuse the saved answer.
# Why it matters: the address search allows one request a second, so repeats would slow answers and hit its limit.
def test_a_place_is_searched_only_once(gemini, services):
    gemini.trip = TripRequest(origin="other", destination=SEC, leave_at="08:00", route=None, origin_as_written="Canaday Hall")
    services.geo["Canaday Hall"] = CANADAY
    for _ in range(2):
        client.post("/chat", json={"message": "Canaday Hall to the SEC"})
    assert sum(u.startswith(places.GEOCODER_URL) for u in services.urls()) == 1


# What it checks: for a typo ("connant hall") Gemini's corrected address is searched first and the typo isn't searched.
# Why it matters: riders who misspell a place still get a trip from the right spot, named as they wrote it.
def test_gemini_best_guess_address_is_searched_when_the_wording_isnt_found(gemini, services):
    gemini.trip = TripRequest(origin="other", destination=SEC, leave_at="08:00", route=None, origin_as_written="connant hall",
                              origin_search="Conant Hall, 36 Oxford St, Cambridge, MA")
    services.geo["Conant Hall, 36 Oxford St, Cambridge, MA"] = [{"lat": "42.37779", "lon": "-71.11488"}]
    data = client.post("/chat", json={"message": "connant hall to the SEC at 8"}).json()
    assert data["trips"][0]["trip"]["origin"] == "connant hall" and data["trips"][0]["routes"]
    assert "approximated" not in gemini.facts() and "not_covered" not in gemini.facts()
    assert [parse_qs(urlsplit(u).query)["q"][0] for u in services.urls() if u.startswith(places.GEOCODER_URL)] == [
        "Conant Hall, 36 Oxford St, Cambridge, MA"]  # found, so the typo itself isn't searched


# What it checks: if neither search finds it, the trip starts from Gemini's closest listed place and Gemini is told.
# Why it matters: riders still get a trip, and the reply can say it planned from the closest place it knows.
def test_closest_listed_place_is_the_last_resort(gemini, services):
    gemini.trip = TripRequest(origin="other", destination=SEC, leave_at="08:00", route=None, origin_as_written="my friend's dorm",
                              origin_search="Thayer Hall, Harvard Yard", origin_near=WIDENER)
    data = client.post("/chat", json={"message": "my friend's dorm to the SEC"}).json()
    assert data["trips"][0]["trip"]["origin"] == WIDENER
    assert gemini.facts()["approximated"] == [{"asked": "my friend's dorm", "used": WIDENER}]


# What it checks: a long guess the search misses is retried as name and town (Thayer Hall, Cambridge) before "thayer".
# Why it matters: "thayer" alone finds Thayer St in the South End, so riders would get a trip from the wrong place.
def test_a_long_guess_is_shortened_to_name_and_town(gemini, services):
    gemini.trip = TripRequest(origin="other", destination=SEC, leave_at="08:00", route=None, origin_as_written="thayer",
                              origin_search="Thayer Hall, Harvard University, Cambridge, MA")
    services.geo["Thayer Hall, Cambridge"] = [{"lat": "42.37497", "lon": "-71.11698"}]
    data = client.post("/chat", json={"message": "thayer to the SEC"}).json()
    assert data["trips"][0]["trip"]["origin"] == "thayer"
    assert [parse_qs(urlsplit(u).query)["q"][0] for u in services.urls() if u.startswith(places.GEOCODER_URL)] == [
        "Thayer Hall, Harvard University, Cambridge, MA", "Thayer Hall, Cambridge"]
