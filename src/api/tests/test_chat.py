# The facts Gemini writes from, clock formatting, and how Gemini is called through Vertex AI
import json
from types import SimpleNamespace

from beyond_eta_api import chat
from beyond_eta_api.chat import MODEL, ask, facts, fmt
from beyond_eta_api.reliability import score
from beyond_eta_api.schemas import Leg, Notice, TripRequest

TRIP = TripRequest(origin="SEC", destination="Widener", leave_at="08:00", route=None)
NOTICE = Notice(text="Lane closure …", report="2025 Week of June 9", page=1, url="https://example.org/june9.pdf")


def route(name, med, p90, departures=()):
    return score(name, None, list(departures), [Leg(label=f"{name} leg", med=med, p90=p90)])


def test_facts_give_clock_times_so_gemini_never_calculates():
    out = facts("", "SEC to Widener at 8am", TRIP, 480, [route("Bus 66", 16, 23, [484, 494])], [NOTICE])
    assert out["leave_at"] == "8:00 AM"
    assert out["trip"] == "Science and Engineering Complex to Widener Library"
    assert out["routes"] == [{"name": "Bus 66", "usual_min": 16, "latest_min": 23, "reliability": "Medium",
                              "arrive_usual": "8:16 AM", "arrive_latest": "8:23 AM", "next_bus": "8:04 AM",
                              "steps": ["Bus 66 leg"]}]
    assert out["construction_passages"] == [NOTICE.model_dump()]
    assert out["no_more_buses"] == ["Bus 86"]
    json.dumps(out)  # what is sent to Gemini must be plain JSON


def test_faster_alternative_only_when_the_fastest_is_not_first():
    steady, quick = route("Walk", 20, 21), route("Bus 66", 15, 25)
    assert facts("", "", TRIP, 480, [steady, quick], [])["faster_alternative"] == "Bus 66"
    assert "faster_alternative" not in facts("", "", TRIP, 480, [quick, route("Walk", 31, 33)], [])


def test_fmt_reads_like_a_clock():
    assert [fmt(m) for m in (0, 480, 720, 1335, 1470)] == ["12:00 AM", "8:00 AM", "12:00 PM", "10:15 PM", "12:30 AM"]


# The real ask(), with Google's client replaced by one that hands back what it was sent
def test_ask_uses_gemini_through_vertex_ai_in_our_project(monkeypatch):
    made = {}

    def client(**kwargs):
        made.update(kwargs)
        sent = lambda model, contents, config: SimpleNamespace(model=model, contents=contents, config=config)
        return SimpleNamespace(models=SimpleNamespace(generate_content=sent))

    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "test-project")
    monkeypatch.setattr(chat.genai, "Client", client)
    answer = ask("instructions", "message", schema=TripRequest)
    assert (made["vertexai"], made["project"], made["location"]) == (True, "test-project", "global")
    assert (answer.model, answer.contents) == (MODEL, "message")
    # Gemini answers in JSON shaped like TripRequest, the same way every time, within 15 s
    assert (answer.config.response_mime_type, answer.config.response_schema) == ("application/json", TripRequest)
    assert answer.config.temperature == 0 and made["http_options"].timeout == 15000


def test_ask_gives_nothing_when_gemini_fails(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "test-project")

    def broken(**kwargs):
        raise RuntimeError("503 overloaded")

    monkeypatch.setattr(chat.genai, "Client", broken)
    assert ask("instructions", "message") is None
