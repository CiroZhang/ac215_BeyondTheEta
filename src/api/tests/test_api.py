# The endpoints the page calls, run through FastAPI with the real chat and route code
import json
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from beyond_eta_api import chat
from beyond_eta_api.app import app
from beyond_eta_api.chat import UNAVAILABLE
from beyond_eta_api.reliability import PATH
from beyond_eta_api.schemas import TripRequest

client = TestClient(app)


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


# SEC -> Widener at 8:00, worked out by hand:
# Bus 66: walk 4 (latest 5), reach the stop 8:04, arrive 8:13 (latest 8:20) so ride 9 (16), walk 3 (4)
#   usual 16, latest 16 + sqrt(1² + 7² + 1²) = 23.1 -> 23, gap 7 -> Medium
# Bus 86: ride 12 (19), usual 19, latest 26, Medium. Walk: usual 31, latest 33, gap 2 -> High
def test_chat_ranks_routes_by_latest_arrival(gemini):
    data = client.post("/chat", json={"message": "SEC to Widener at 8am"}).json()
    assert data["reply"] == "Take Bus 66."
    assert [(r["name"], r["med"], r["p90"], r["level"]) for r in data["routes"]] == [
        ("Bus 66", 16, 23, "Medium"), ("Bus 86", 19, 26, "Medium"), ("Walk", 31, 33, "High")]
    assert data["routes"][0]["departures"] == ["08:04", "08:14", "08:24"]
    assert [r["bus"] for r in data["routes"]] == [[1, 5], [1, 5], None]  # the page draws the bus part from this
    assert "no_more_buses" not in gemini.facts()
    assert data["focus"] == "Bus 66"
    assert data["trip"] == {"origin": "Science and Engineering Complex", "destination": "Widener Library",
                            "leave_at": "08:00", "path": PATH}
    # the first 2 construction passages, cut to 30 words, with their report, page and link
    assert [n["url"] for n in data["notices"]] == ["https://example.org/may5.pdf", "https://example.org/june9.pdf"]
    assert data["notices"][0]["text"] == " ".join(f"word{i}" for i in range(30)) + " …"
    assert data["notices"][1] == {"text": "Lane closure on Mount Auburn Street …", "report": "2025 Week of June 9",
                                  "page": 1, "url": "https://example.org/june9.pdf"}


def test_reverse_trip_uses_the_other_stops_and_reverses_the_map_line(gemini, services):
    gemini.trip = TripRequest(origin="Widener", destination="SEC", leave_at="08:00", route=None)
    data = client.post("/chat", json={"message": "Widener to SEC at 8am"}).json()
    assert data["trip"]["path"] == PATH[::-1]
    model = json.loads(services.requests[1].data)
    assert (model["start_id"], model["stop_id"]) == ("22549", "2553")
    assert [leg["label"] for leg in data["routes"][0]["legs"]] == [
        "Walk to Harvard Sq @ Garden St", "Bus 66 to N Harvard St @ S Campus Dr", "Walk to Science and Engineering Complex"]


def test_asked_route_is_shown_and_searched_for_construction(gemini, services):
    gemini.trip = TripRequest(origin="SEC", destination="Widener", leave_at="08:00", route="Bus 86")
    data = client.post("/chat", json={"message": "How is Bus 86?"}).json()
    assert data["focus"] == "Bus 86"
    assert data["routes"][0]["name"] == "Bus 66"  # still ranked first
    assert quote("Bus 86 to Harvard Upper Busway") in services.urls()[-1]
    assert gemini.facts()["asked_about"] == "Bus 86"


# Small talk, or a place we don't cover (like "MIT to Widener")
@pytest.mark.parametrize("origin, destination", [(None, None), ("other", "Widener")])
def test_message_without_a_trip_we_cover_gets_a_reply_only(origin, destination, gemini, services):
    gemini.trip = TripRequest(origin=origin, destination=destination, leave_at=None, route=None)
    gemini.reply = "Hi! I compare routes between the SEC and Widener."
    data = client.post("/chat", json={"message": "hi"}).json()
    assert data == {"reply": "Hi! I compare routes between the SEC and Widener.",
                    "trip": None, "routes": [], "focus": None, "notices": []}
    assert services.requests == []


def test_unreachable_gemini_gives_the_fixed_message(gemini, services):
    gemini.trip = None
    data = client.post("/chat", json={"message": "SEC to Widener at 8am"}).json()
    assert data["reply"] == UNAVAILABLE
    assert data["routes"] == []
    assert len(gemini.calls) == 1
    assert services.requests == []


def test_routes_still_show_if_gemini_fails_to_write(gemini):
    gemini.reply = None
    data = client.post("/chat", json={"message": "SEC to Widener at 8am"}).json()
    assert data["reply"] == UNAVAILABLE
    assert [r["name"] for r in data["routes"]] == ["Bus 66", "Bus 86", "Walk"]


# Leave 1:40 AM, reach the stop 1:44: Bus 66 still has a 1:50 trip, Bus 86 is done for the night
# Bus 66 ride 1:44 -> 1:59 (latest 2:06) = 15 (22), so usual 22, latest 29: still ahead of walking
def test_late_night_leaves_out_buses_that_stopped_and_tells_gemini(gemini, services):
    gemini.trip = TripRequest(origin="SEC", destination="Widener", leave_at="01:40", route=None)
    services.schedule = {"66": ["01:50"], "86": []}
    services.arrival["66"] = ("01:59", "02:06")
    data = client.post("/chat", json={"message": "SEC to Widener at 1:40am"}).json()
    assert [(r["name"], r["med"], r["p90"]) for r in data["routes"]] == [("Bus 66", 22, 29), ("Walk", 31, 33)]
    assert gemini.facts()["no_more_buses"] == ["Bus 86"]
    assert gemini.facts()["routes"][0]["arrive_usual"] == "2:02 AM"

    services.schedule["66"] = []
    data = client.post("/chat", json={"message": "SEC to Widener at 1:40am"}).json()
    assert [r["name"] for r in data["routes"]] == ["Walk"]
    assert gemini.facts()["no_more_buses"] == ["Bus 66", "Bus 86"]


def test_message_is_trimmed_and_history_passed_to_gemini(gemini):
    history = [{"role": "user", "text": "SEC to Widener"}, {"role": "app", "text": "When?"}]
    client.post("/chat", json={"message": "  at 8am  ", "history": history})
    assert gemini.calls[0] == "Conversation so far\nuser: SEC to Widener\napp: When?\n\nNew message\nat 8am"
    assert gemini.facts()["conversation"] == "user: SEC to Widener\napp: When?"  # for the reply too


# No time in the message means leaving now, on Boston's 24-hour clock (8 PM here)
def test_no_time_given_means_now_in_boston(gemini, services, monkeypatch):
    monkeypatch.setattr(chat, "datetime", SimpleNamespace(now=lambda tz: datetime(2026, 11, 2, 20, 0, tzinfo=tz)))
    gemini.trip = TripRequest(origin="SEC", destination="Widener", leave_at=None, route=None)
    services.schedule = {"66": ["20:06"], "86": ["20:10"]}
    services.arrival = {"66": ("20:15", "20:22"), "86": ("20:19", "20:26")}
    data = client.post("/chat", json={"message": "SEC to Widener"}).json()
    assert data["trip"]["leave_at"] == "20:00"
    assert gemini.facts()["leave_at"] == "8:00 PM"
    assert "filter%5Bmin_time%5D=20%3A04" in services.urls()[0]  # buses after reaching the stop at 8:04 PM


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


def test_longest_allowed_message_is_accepted():
    assert client.post("/chat", json={"message": "x" * 500}).status_code == 200


# The page at localhost:8080 may call the api at localhost:8000 (the browser checks first)
def test_page_is_allowed_to_call_the_api():
    response = client.options("/chat", headers={"Origin": "http://localhost:8080", "Access-Control-Request-Method": "POST"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:8080"
