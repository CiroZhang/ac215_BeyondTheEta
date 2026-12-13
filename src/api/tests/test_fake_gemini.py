# Checks the fake Gemini used for local demos (GEMINI_MODE=fake): reading places, times and buses from a message, and
# writing a reply from the facts. No network: it is plain Python.
import json

from beyond_eta_api import chat, fake_gemini
from beyond_eta_api.chat import ask_gemini  # the real one; conftest replaces chat.ask_gemini for every test
from beyond_eta_api.schemas import TripRequest


# Wraps a message the way chat_reply() sends it to Gemini.
def contents(message, conversation=""):
    return f"Conversation so far\n{conversation}\n\nNew message\n{message}"


# What it checks: "from X to Y at 8:30am" gives the start, destination and 24-hour leave time.
# Why it matters: the local demo must plan the trip the rider typed, with no Google login.
def test_reads_from_to_and_time():
    trip = fake_gemini.read_trip(contents("from Harvard Square to MIT at 8:30am"))
    assert (trip.origin, trip.destination, trip.leave_at) == ("Harvard Square", "MIT", "08:30")


# What it checks: nicknames become listed places, and "to" marks the destination even when it comes first.
# Why it matters: riders write "the MFA" or "SEC", and Gemini's reading handles both, so the fake should too.
def test_reads_nicknames_and_word_order():
    trip = fake_gemini.read_trip(contents("bus 66 to the MFA from harvard yard 5pm"))
    assert (trip.origin, trip.destination, trip.route, trip.leave_at) == (
        "Harvard Yard", "Museum of Fine Arts", "Bus 66", "17:00")


# What it checks: a follow-up with only a time keeps the places from the rider's earlier message.
# Why it matters: "what about 6pm?" is a common follow-up; without this the demo would ask for the places again.
def test_follow_up_keeps_earlier_trip():
    trip = fake_gemini.read_trip(contents("what about 6pm?", "user: Harvard Square to Nubian Square"))
    assert (trip.origin, trip.destination, trip.leave_at) == ("Harvard Square", "Nubian Square", "18:00")


# What it checks: the reply names the recommended route and its usual and latest arrival, from the facts only.
# Why it matters: like Gemini, the fake must never invent numbers; it copies the times the code worked out.
def test_writes_recommended_route():
    facts = {"leave_day": "today", "trips": [{"trip": "A to B", "leave_at": "8:00 AM", "routes": [
        {"name": "Bus 1", "role": "recommended", "arrive_usual": "8:20 AM", "arrive_latest": "8:31 AM", "next_bus": "8:04 AM"},
        {"name": "Walk", "arrive_usual": "8:40 AM", "arrive_latest": "8:42 AM", "next_bus": None}]}]}
    reply = fake_gemini.write_reply(facts)
    assert "take Bus 1, next bus at 8:04 AM" in reply and "8:20 AM" in reply and "8:31 AM" in reply
    assert fake_gemini.NOTE in reply


# What it checks: with GEMINI_MODE=fake, ask_gemini() answers without creating a Google client.
# Why it matters: this switch is what lets `docker compose up` run with no Google Cloud login or credentials.
def test_ask_gemini_uses_fake_mode(monkeypatch):
    monkeypatch.setenv("GEMINI_MODE", "fake")
    monkeypatch.setattr(chat.genai, "Client", lambda **_: (_ for _ in ()).throw(AssertionError("called Google")))
    reading = ask_gemini(chat.READ, contents("SEC to Widener"), schema=TripRequest)
    assert reading.parsed.destination == "Widener Library"
    writing = ask_gemini(chat.WRITE, json.dumps({"missing": ["start"]}))
    assert "start" in writing.text
