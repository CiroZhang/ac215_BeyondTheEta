# Supplies fixed answers in place of Gemini, the MBTA, Ciro's model and Leo's rag, so every test runs offline and free.
# pytest loads this file first; its fixtures swap out the api's outside calls before each test and put them back after.
import io
import json
import urllib.request
from datetime import date
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from beyond_eta_api import chat, rag, reliability
from beyond_eta_api.schemas import TripRequest

# The Monday every test trip uses. The MBTA writes times with seconds; Ciro's model writes minutes only.
SERVICE_DAY = date(2026, 11, 2)
SCHEDULE = {
    "66": ["2026-11-02T08:04:00-05:00", "2026-11-02T08:14:00-05:00", "2026-11-02T08:24:00-05:00"],
    "86": ["2026-11-02T08:08:00-05:00", "2026-11-02T08:28:00-05:00", "2026-11-02T08:48:00-05:00"],
}
# Each pair is the model's predicted arrival and the top of its range.
ARRIVAL = {
    "66": ("2026-11-02T08:13-05:00", "2026-11-02T08:20-05:00"),
    "86": ("2026-11-02T08:16-05:00", "2026-11-02T08:23-05:00"),
}
PASSAGES = [
    {"text": " ".join(f"word{i}" for i in range(40)), "report": "2025 Week of May 5", "page": 2,
     "url": "https://example.org/may5.pdf"},
    {"text": "Lane closure on Mount Auburn Street", "report": "2025 Week of June 9", "page": 1,
     "url": "https://example.org/june9.pdf"},
    {"text": "Sidewalk work on Garden Street", "report": "2024 Week of April 1", "page": 3,
     "url": "https://example.org/april1.pdf"},
]


# Answers the api's web requests with the fixed MBTA schedules, model predictions and rag passages above.
# It keeps every request, so tests can check the stop IDs, times and search question the api sent.
class Services:
    def __init__(self):
        self.schedule = {bus: list(times) for bus, times in SCHEDULE.items()}  # None = a bus ending its trip
        self.arrival = dict(ARRIVAL)
        self.requests = []

    def urlopen(self, request, timeout=None):
        self.requests.append(request)
        url = getattr(request, "full_url", request)  # a plain URL, or a Request with a body (the model call)
        if url.startswith("https://api-v3.mbta.com/schedules"):
            bus = parse_qs(urlsplit(url).query)["filter[route]"][0]
            body = {"data": [{"attributes": {"departure_time": t}} for t in self.schedule[bus]]}
        elif url == reliability.MODEL_URL:
            usual, latest = self.arrival[json.loads(request.data)["route"]]
            body = [{"arrival": {"predicted": usual, "range": [usual, latest]}}]  # the api ignores the low end
        elif url.startswith(f"{rag.RAG_URL}/search"):
            body = PASSAGES
        else:
            raise AssertionError(f"unexpected request to {url}")
        return io.BytesIO(json.dumps(body).encode())

    def urls(self) -> list[str]:
        return [getattr(r, "full_url", r) for r in self.requests]


# Answers both Gemini calls: reading the message gives back `trip`, writing the reply gives back `reply`.
# trip or reply set to None stands for Gemini being unreachable; unreadable stands for an answer that doesn't fit TripRequest.
class Gemini:
    def __init__(self):
        self.trip = TripRequest(origin="SEC", destination="Widener", leave_at="08:00", route=None)
        self.reply = "Take Bus 66."
        self.unreadable = False
        self.calls = []

    def ask_gemini(self, instructions, contents, schema=None):
        self.calls.append(contents)
        if schema:
            if self.trip is None:
                return None
            return SimpleNamespace(parsed=None if self.unreadable else self.trip)
        return None if self.reply is None else SimpleNamespace(text=self.reply)

    # Gives back the facts the writing call received, so tests can check the numbers Gemini was given.
    def facts(self) -> dict:
        return json.loads(self.calls[-1])


# Replaces the MBTA, the model, rag and the Monday date for every test.
# reliability.py and rag.py then reach the Services object above instead of the internet.
@pytest.fixture(autouse=True)
def services(monkeypatch):
    fake = Services()
    monkeypatch.setattr(reliability, "monday", lambda: SERVICE_DAY)
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)  # reliability.py
    monkeypatch.setattr(rag, "urlopen", fake.urlopen)
    return fake


# Replaces Gemini for every test.
# chat_reply() then calls the Gemini object above instead of Vertex AI.
@pytest.fixture(autouse=True)
def gemini(monkeypatch):
    fake = Gemini()
    monkeypatch.setattr(chat, "ask_gemini", fake.ask_gemini)
    return fake


# Starts every test with the chat limit's counts at zero (ratelimit.py), so tests don't use up each other's limit.
# The api's limit object lives in app.py and would otherwise keep counting across tests.
@pytest.fixture(autouse=True)
def chat_limit():
    from beyond_eta_api.app import limit
    limit.reset()
    return limit
