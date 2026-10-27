# Checks the facts Gemini writes the reply from, clock formatting, and the settings ask_gemini() sends to Vertex AI.
# The last two tests run the real ask_gemini() with Google's client replaced, so nothing reaches Gemini.
import json
from types import SimpleNamespace

import pytest

from beyond_eta_api import chat
from beyond_eta_api.chat import (
    MODEL,
    ask_gemini,
    build_reply_facts,
    format_clock_time,
)
from beyond_eta_api.reliability import score
from beyond_eta_api.schemas import Leg, Notice, TripRequest

TRIP = TripRequest(origin="SEC", destination="Widener", leave_at="08:00", route=None)
NOTICE = Notice(
    text="Lane closure …",
    report="2025 Week of June 9",
    page=1,
    url="https://example.org/june9.pdf",
)


# Makes a one-leg route with the given usual and latest minutes for the facts tests below.
def route(name, typical_minutes, latest_minutes, departures=()):
    leg = Leg(label=f"{name} leg", med=typical_minutes, p90=latest_minutes)
    return score(name=name, bus=None, times=list(departures), legs=[leg])


def test_reply_facts_include_computed_clock_times_and_notices():
    bus_route = route("Bus 66", 16, 23, departures=[484, 494])
    reply_facts = build_reply_facts(
        conversation="",
        message="SEC to Widener at 8am",
        trip_request=TRIP,
        leave_minutes=480,
        routes=[bus_route],
        notices=[NOTICE],
    )

    assert reply_facts["leave_at"] == "8:00 AM"
    assert reply_facts["trip"] == "Science and Engineering Complex to Widener Library"
    assert reply_facts["routes"] == [{
        "name": "Bus 66",
        "usual_min": 16,
        "latest_min": 23,
        "reliability": "Medium",
        "arrive_usual": "8:16 AM",
        "arrive_latest": "8:23 AM",
        "next_bus": "8:04 AM",
        "steps": ["Bus 66 leg"],
    }]
    assert reply_facts["construction_passages"] == [NOTICE.model_dump()]
    assert reply_facts["no_more_buses"] == ["Bus 86"]
    json.dumps(reply_facts)  # The Vertex request must accept these facts as ordinary JSON.


def test_faster_alternative_only_when_the_fastest_is_not_first():
    steady_walk = route("Walk", 20, 21)
    quicker_bus = route("Bus 66", 15, 25)
    slower_walk = route("Walk", 31, 33)

    walk_recommended = build_reply_facts(
        conversation="", message="", trip_request=TRIP, leave_minutes=480,
        routes=[steady_walk, quicker_bus], notices=[],
    )
    bus_recommended = build_reply_facts(
        conversation="", message="", trip_request=TRIP, leave_minutes=480,
        routes=[quicker_bus, slower_walk], notices=[],
    )

    assert walk_recommended["faster_alternative"] == "Bus 66"
    assert "faster_alternative" not in bus_recommended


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
