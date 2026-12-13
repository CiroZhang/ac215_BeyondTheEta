# Checks the facts Gemini writes the reply from, clock formatting, and the settings ask_gemini() sends to Vertex AI.
# The last two tests run the real ask_gemini() with Google's client replaced, so nothing reaches Gemini.
import json
from types import SimpleNamespace

import pytest
from conftest import SEC, WIDENER

from beyond_eta_api import chat
from beyond_eta_api.chat import (
    MODEL,
    PlannedLeg,
    ask_gemini,
    build_reply_facts,
    format_clock_time,
)
from beyond_eta_api.reliability import score
from beyond_eta_api.schemas import Leg, Notice, Trip, TripRequest

TRIP = TripRequest(origin=SEC, destination=WIDENER, leave_at="08:00", route=None)
PLANNED = Trip(origin=SEC, destination=WIDENER, leave_at="08:00")
NOTICE = Notice(
    text="Lane closure …",
    report="2025 Week of June 9",
    page=1,
    url="https://example.org/june9.pdf",
)


# Makes a one-leg route with the given usual and latest minutes for the facts tests below.
def route(name, typical_minutes, latest_minutes, departures=()):
    leg = Leg(label=f"{name} leg", med=typical_minutes, p90=latest_minutes)
    return score(name=name, path=[], bus=None, times=list(departures), legs=[leg])


# A planned leg of the SEC -> Widener trip leaving at 8:00, with the given routes and bus problems.
def planned(routes, unavailable=(), finished=()):
    return PlannedLeg(PLANNED, list(routes), list(unavailable), list(finished), False, 480)


# The facts for a one-leg trip, with only the routes and bus problems changing between tests.
def facts_for(*legs, notices=(), problems=None):
    return build_reply_facts(conversation="", message="SEC to Widener at 8am", trip_request=TRIP, leave_day="tomorrow",
                             legs=list(legs), notices=list(notices), problems=problems or {})


def test_reply_facts_include_computed_clock_times_and_notices():
    reply_facts = facts_for(planned([route("Bus 66", 16, 23, departures=[484, 494])], finished=["Bus 86"]),
                            notices=[NOTICE])
    assert reply_facts["leave_day"] == "tomorrow"
    leg = reply_facts["trips"][0]
    assert (leg["trip"], leg["leave_at"]) == ("Harvard Science and Engineering Complex to Widener Library", "8:00 AM")
    assert leg["routes"] == [{
        "name": "Bus 66",
        "usual_min": 16,
        "latest_min": 23,
        "reliability": "Medium",
        "arrive_usual": "8:16 AM",
        "arrive_latest": "8:23 AM",
        "next_bus": "8:04 AM",
        "steps": ["Bus 66 leg"],
        "role": "recommended",
    }]
    assert reply_facts["construction_passages"] == [NOTICE.model_dump()]
    assert leg["no_more_buses"] == ["Bus 86"]
    json.dumps(reply_facts)  # The Vertex request must accept these facts as ordinary JSON.


def test_unavailable_buses_are_named_and_not_called_finished_for_the_night():
    timetable_bus = score(name="Bus 66", path=[], bus=[[1, 2]], times=[484],
                          legs=[Leg(label="Bus 66 leg", med=8, p90=8)], predicted=False)
    leg = facts_for(planned([route("Walk", 31, 33), timetable_bus], unavailable=["Bus 86"]))["trips"][0]
    assert leg["unavailable"] == ["Bus 86"]
    assert "no_more_buses" not in leg
    assert leg["routes"][1]["reliability"] == "timetable only"


def test_roles_mark_the_recommended_and_the_faster_but_riskier_route():
    steady_walk = route("Walk", 20, 21)
    quicker_bus = route("Bus 66", 15, 25)
    slower_walk = route("Walk", 31, 33)
    walk_first = facts_for(planned([steady_walk, quicker_bus]))["trips"][0]["routes"]
    assert [route.get("role") for route in walk_first] == ["recommended", "usually faster but riskier"]
    # The quickest route is already first: no route is called faster
    bus_first = facts_for(planned([quicker_bus, slower_walk]))["trips"][0]["routes"]
    assert [route.get("role") for route in bus_first] == ["recommended", None]


# A trip with a stop has one entry per leg, each with its own start time; problems sit at the top level.
def test_each_leg_has_its_own_facts_and_problems_stay_on_top():
    second = PlannedLeg(Trip(origin=WIDENER, destination=SEC, leave_at="08:17"), [], [], [], True, 497)
    reply_facts = facts_for(planned([route("Bus 66", 17, 24)]), second, problems={"missing": ["start"]})
    assert [(leg["trip"], leg["leave_at"]) for leg in reply_facts["trips"]] == [
        (f"{SEC} to {WIDENER}", "8:00 AM"), (f"{WIDENER} to {SEC}", "8:17 AM")]
    assert reply_facts["trips"][1]["no_bus_nearby"] is True
    assert reply_facts["missing"] == ["start"]


@pytest.mark.parametrize("minutes, expected", [
    (0, "12:00 AM"),
    (480, "8:00 AM"),
    (720, "12:00 PM"),
    (1335, "10:15 PM"),
    (1470, "12:30 AM"),
])
def test_format_clock_time(minutes, expected):
    assert format_clock_time(minutes) == expected


# Runs the real ask_gemini() with a fake Google client that hands back the settings it received.
def test_ask_gemini_uses_vertex_ai_in_our_project(monkeypatch):
    client_settings = {}

    def generate_content(model, contents, config):
        return SimpleNamespace(model=model, contents=contents, config=config)

    def client(**kwargs):
        client_settings.update(kwargs)
        return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))

    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "test-project")
    monkeypatch.setattr(chat.genai, "Client", client)
    answer = ask_gemini("instructions", "message", schema=TripRequest)

    assert client_settings["vertexai"] is True
    assert client_settings["project"] == "test-project"
    assert client_settings["location"] == "global"
    assert client_settings["http_options"].timeout == 15000
    assert answer.model == MODEL
    assert answer.contents == "message"
    assert answer.config.system_instruction == "instructions"
    assert answer.config.response_mime_type == "application/json"
    assert answer.config.response_schema == TripRequest
    assert answer.config.temperature == 0


def test_ask_gemini_returns_none_when_vertex_fails(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "test-project")

    def broken(**kwargs):
        raise RuntimeError("503 overloaded")

    monkeypatch.setattr(chat.genai, "Client", broken)
    assert ask_gemini("instructions", "message") is None


# The integration tests (tests/integration/) set GEMINI_BASE_URL so the api asks a fake Gemini instead of Vertex AI.
def test_ask_gemini_uses_the_stand_in_when_gemini_base_url_is_set(monkeypatch):
    client_settings = {}

    def client(**kwargs):
        client_settings.update(kwargs)
        return SimpleNamespace(models=SimpleNamespace(generate_content=lambda model, contents, config: "answer"))

    monkeypatch.setattr(chat, "GEMINI_BASE_URL", "http://fakes:9000/gemini")
    monkeypatch.setattr(chat.genai, "Client", client)
    assert ask_gemini("instructions", "message") == "answer"
    assert "vertexai" not in client_settings
    assert client_settings["http_options"].base_url == "http://fakes:9000/gemini"
    assert client_settings["http_options"].timeout == 15000
