from fastapi.testclient import TestClient

from beyond_eta_api.app import app
from beyond_eta_api.chat import chat_reply, fmt
from beyond_eta_api.reliability import ranked_routes, score

client = TestClient(app)


def chat(message):
    return client.post("/chat", json={"message": message})


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_score_combines_legs_and_labels_reliability():
    bus66 = score({"legs": [{"med": 4, "p90": 5}, {"med": 11, "p90": 24}, {"med": 3, "p90": 4}]})
    assert (bus66["med"], bus66["p90"], bus66["level"]) == (18, 31, "Low")
    walk = score({"legs": [{"med": 31, "p90": 33}]})
    assert walk["level"] == "High"


def test_routes_are_ranked_by_latest_arrival():
    routes = ranked_routes()
    assert [r["name"] for r in routes] == ["Bus 86", "Bus 66", "Walk"]
    assert [r["p90"] for r in routes] == sorted(r["p90"] for r in routes)


def test_trip_question_returns_reply_routes_and_trip():
    body = chat("How do I get from the SEC to Widener Library?").json()
    assert body["focus"] == "Bus 86"
    assert len(body["routes"]) == 3
    assert len(body["trip"]["leave_at"]) == 5  # "HH:MM", Boston time


def test_reply_times_follow_the_leave_time():
    reply = chat_reply("How do I get from the SEC to Widener Library?", leave_at="15:20")["reply"]
    assert "3:41 PM and 3:46 PM" in reply


def test_follow_up_about_one_route_focuses_it():
    body = chat("what about the 66?").json()
    assert body["focus"] == "Bus 66"
    assert body["reply"].startswith("Bus 66: usually 18 min, up to 31 min")


def test_off_topic_message_returns_no_routes():
    body = chat("hi").json()
    assert body["routes"] == [] and body["trip"] is None


def test_bad_requests_are_rejected():
    assert chat("").status_code == 422
    assert chat("   ").status_code == 422
    assert chat("x" * 501).status_code == 422


def test_fmt_wraps_past_midnight():
    assert fmt(23 * 60 + 55 + 21) == "12:16 AM"
