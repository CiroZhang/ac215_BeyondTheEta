# Fixed stand-ins for Gemini, the MBTA, Ciro's model and Leo's rag
# Every test uses them, so tests run offline, cost nothing and never call a real service
import io
import json
import urllib.request
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from beyond_eta_api import chat, rag, reliability
from beyond_eta_api.schemas import TripRequest

# The next buses after 8:04 at either start stop
SCHEDULE = {"66": ["08:04", "08:14", "08:24"], "86": ["08:08", "08:28", "08:48"]}
# Ciro's model: usual arrival and the top of its range, for each bus
ARRIVAL = {"66": ("08:13", "08:20"), "86": ("08:16", "08:23")}
PASSAGES = [
    {"text": " ".join(f"word{i}" for i in range(40)), "report": "2025 Week of May 5", "page": 2,
     "url": "https://example.org/may5.pdf"},
    {"text": "Lane closure on Mount Auburn Street", "report": "2025 Week of June 9", "page": 1,
     "url": "https://example.org/june9.pdf"},
    {"text": "Sidewalk work on Garden Street", "report": "2024 Week of April 1", "page": 3,
     "url": "https://example.org/april1.pdf"},
]


# Answers the api's web requests: MBTA schedules, model predictions and rag searches
# Keeps every request so tests can check what was asked
class Services:
    def __init__(self):
        self.schedule = {bus: list(times) for bus, times in SCHEDULE.items()}  # None = a bus ending its trip
        self.arrival = dict(ARRIVAL)
        self.requests = []

    def urlopen(self, request, timeout=None):
        self.requests.append(request)
        url = getattr(request, "full_url", request)
        if url.startswith("https://api-v3.mbta.com/schedules"):
            bus = parse_qs(urlsplit(url).query)["filter[route]"][0]
            body = {"data": [{"attributes": {"departure_time": f"2026-11-02T{t}:00-05:00" if t else None}}
                             for t in self.schedule[bus]]}
        elif url == reliability.MODEL_URL:
            usual, latest = self.arrival[json.loads(request.data)["route"]]
            body = [{"arrival": {"predicted": f"2026-11-02T{usual}:00-05:00",
                                 "range": ["2026-11-02T08:00:00-05:00", f"2026-11-02T{latest}:00-05:00"]}}]
        elif url.startswith(f"{rag.RAG_URL}/search"):
            body = PASSAGES
        else:
            raise AssertionError(f"unexpected request to {url}")
        return io.BytesIO(json.dumps(body).encode())

    def urls(self) -> list[str]:
        return [getattr(r, "full_url", r) for r in self.requests]


# Answers both Gemini calls: reading the message (trip) and writing the reply (reply)
# trip = None stands for Gemini being unreachable
class Gemini:
    def __init__(self):
        self.trip = TripRequest(origin="SEC", destination="Widener", leave_at="08:00", route=None)
        self.reply = "Take Bus 66."
        self.calls = []

    def ask(self, instructions, contents, schema=None):
        self.calls.append(contents)
        if schema:
            return SimpleNamespace(parsed=self.trip) if self.trip else None
        return SimpleNamespace(text=self.reply)

    # What the writing call was given
    def facts(self) -> dict:
        return json.loads(self.calls[-1])


@pytest.fixture(autouse=True)
def services(monkeypatch):
    fake = Services()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)  # reliability.py
    monkeypatch.setattr(rag, "urlopen", fake.urlopen)
    return fake


@pytest.fixture(autouse=True)
def gemini(monkeypatch):
    fake = Gemini()
    monkeypatch.setattr(chat, "ask", fake.ask)
    return fake
