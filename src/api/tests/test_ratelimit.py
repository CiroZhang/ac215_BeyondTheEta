# Checks the chat limit (ratelimit.py): refusing past the per-minute and per-day caps, and the 429 the page receives.
# The clock is replaced with a fake one, so the tests don't wait a real minute or a real day.
from datetime import date

import pytest
from fastapi.testclient import TestClient

from beyond_eta_api import ratelimit
from beyond_eta_api.app import app
from beyond_eta_api.ratelimit import ChatLimit

client = TestClient(app)


# Stands in for the clock: `seconds` for the minute window, `day` for the daily count.
class Clock:
    def __init__(self):
        self.seconds = 1000.0
        self.day = date(2026, 11, 16)


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: fake.seconds)
    monkeypatch.setattr(ratelimit, "today", lambda: fake.day)
    return fake


def test_per_minute_cap_then_room_again_after_a_minute(clock):
    limit = ChatLimit(per_minute=2, per_day=100)
    assert limit.allow() is None and limit.allow() is None
    assert "minute" in limit.allow()  # third chat within the same minute
    clock.seconds += 60
    assert limit.allow() is None  # the first two have left the window


def test_per_day_cap_resets_the_next_day(clock):
    limit = ChatLimit(per_minute=100, per_day=2)
    assert limit.allow() is None and limit.allow() is None
    clock.seconds += 3600
    assert "today" in limit.allow()
    clock.day = date(2026, 11, 17)
    assert limit.allow() is None


def test_refused_chat_does_not_count(clock):
    limit = ChatLimit(per_minute=1, per_day=100)
    assert limit.allow() is None
    assert limit.allow() is not None
    assert limit.today == 1  # only the answered chat counts toward the day


# Over the limit, /chat answers 429 with a message for the page, and never calls Gemini or the services.
def test_chat_answers_429_over_the_limit(chat_limit, gemini, services, monkeypatch):
    monkeypatch.setattr(chat_limit, "per_minute", 1)
    assert client.post("/chat", json={"message": "SEC to Widener at 8am"}).status_code == 200
    gemini.calls.clear()
    services.requests.clear()
    response = client.post("/chat", json={"message": "SEC to Widener at 8am"})
    assert response.status_code == 429
    assert response.json() == {"detail": "Too many requests right now. Please try again in a minute."}
    assert gemini.calls == [] and services.requests == []


# /health is never limited, so the uptime check keeps working when the chat limit is reached.
def test_health_is_not_limited(chat_limit, monkeypatch):
    monkeypatch.setattr(chat_limit, "per_minute", 0)
    assert client.get("/health").json() == {"status": "ok"}
