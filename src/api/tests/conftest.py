# Supplies fixed answers in place of Gemini, the MBTA, Ciro's model and Leo's rag, so every test runs offline and free.
# pytest loads this file first; its fixtures swap out the api's outside calls before each test and put them back after.
import io
import json
import urllib.request
from datetime import date
from types import SimpleNamespace
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from beyond_eta_api import alerts, chat, places, rag, reliability
from beyond_eta_api.places import bus_options, find_place, meters, walk_minutes
from beyond_eta_api.schemas import TripRequest
from beyond_eta_api.stops_table import PLACES, RIDES

# The trip most tests use. Between these two places the code finds Bus 66 and Bus 86, both from N Harvard St @
# Western Ave (2561) to Harvard (76123), with a 5-minute walk at each end (WALKS); walking the whole way takes 25.
SEC = "Harvard Science and Engineering Complex"
WIDENER = "Widener Library"

# The service day every test trip uses (a Monday). The MBTA writes times with seconds; Ciro's model writes minutes only.
SERVICE_DAY = date(2026, 11, 2)
SCHEDULE = {
    "66": ["2026-11-02T08:05:00-05:00", "2026-11-02T08:15:00-05:00", "2026-11-02T08:25:00-05:00"],
    "86": ["2026-11-02T08:09:00-05:00", "2026-11-02T08:29:00-05:00", "2026-11-02T08:49:00-05:00"],
}
# Each pair is the model's predicted arrival and the top of its range.
ARRIVAL = {
    "66": ("2026-11-02T08:13-05:00", "2026-11-02T08:20-05:00"),
    "86": ("2026-11-02T08:16-05:00", "2026-11-02T08:23-05:00"),
}
# When each bus's first trip is due at the stop where you get off, by the MBTA timetable (used when the model fails).
TIMETABLE = {"66": "2026-11-02T08:12:00-05:00", "86": "2026-11-02T08:15:00-05:00"}
# What Leo's rag answers to any search, judged as if today were 11/25/2026 (TODAY): a recent report naming Harvard
# Square, a recent one naming Mount Auburn Street, an old one, and a recent one that names no street we use.
TODAY = date(2026, 11, 25)
PASSAGES = [
    {"text": "Sidewalk work at Harvard Square " + " ".join(f"word{i}" for i in range(36)), "report": "2026 Week of November 9",
     "page": 2, "url": "https://example.org/nov9.pdf"},
    {"text": "Lane closure on Mount Auburn Street at University Road", "report": "2026 Week of November 16", "page": 1,
     "url": "https://example.org/nov16.pdf"},
    {"text": "Sidewalk work on Garden Street", "report": "2024 Week of April 1", "page": 3,
     "url": "https://example.org/april1.pdf"},
    {"text": "Paving the Massachusetts Hall walkway", "report": "2026 Week of November 16", "page": 4,
     "url": "https://example.org/nov16.pdf"},
]


# Answers the api's web requests with the fixed MBTA schedules, model predictions and rag passages above.
# It keeps every request, so tests can check the stop IDs, times and search question the api sent.
# fail["mbta"], fail["alerts"], fail["model"] or fail["rag"] = n makes the next n requests to that service fail.
class Services:
    def __init__(self):
        self.schedule = {bus: list(times) for bus, times in SCHEDULE.items()}  # None = a bus ending its trip
        self.arrival = dict(ARRIVAL)
        self.fail = {}
        self.alerts = []  # the MBTA's alerts (as its API sends them): none unless a test adds some
        self.geo = {}  # what the address search answers, by search text: [] (nothing) unless a test adds a place
        self.requests = []
        self.timeouts = []

    def urlopen(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        url = getattr(request, "full_url", request)  # a plain URL, or a Request with a body (the model call)
        service = ("alerts" if url.startswith(alerts.ALERTS_URL) else "mbta" if "mbta.com" in url else "model" if url == reliability.MODEL_URL
                   else "walk" if url.startswith(reliability.WALK_ROUTER_URL)
                   else "geo" if url.startswith(places.GEOCODER_URL) else "rag")
        if self.fail.get(service, 0) > 0:
            self.fail[service] -= 1
            raise URLError(f"{service} is down")
        query = parse_qs(urlsplit(url).query)
        if service == "alerts":
            return io.BytesIO(json.dumps({"data": self.alerts}).encode())
        if service == "geo":
            return io.BytesIO(json.dumps(self.geo.get(query["q"][0], [])).encode())
        if url.startswith("https://api-v3.mbta.com/schedules") and "filter[trip]" in query:
            bus = query["filter[trip]"][0].split("-")[0]  # trip IDs here are "<bus>-<n>"
            body = {"data": [{"attributes": {"arrival_time": TIMETABLE[bus]}}]}
        elif url.startswith("https://api-v3.mbta.com/schedules"):
            bus = query["filter[route]"][0]
            body = {"data": [{"attributes": {"departure_time": t}, "relationships": {"trip": {"data": {"id": f"{bus}-{n}"}}}}
                             for n, t in enumerate(self.schedule[bus])]}
        elif service == "walk":
            # The walking router answers 25 minutes between the SEC and Widener (what the real one said on 11/26),
            # otherwise our straight-line estimate, and no path (the map then joins the two places).
            start, end = (list(map(float, point.split(","))) for point in urlsplit(url).path.split("/")[-1].split(";"))
            ends = {(start[1], start[0]), (end[1], end[0])}
            minutes = 25 if ends == {PLACES[SEC], PLACES[WIDENER]} else walk_minutes(meters((start[1], start[0]), (end[1], end[0])))
            body = {"code": "Ok", "routes": [{"duration": minutes * 60, "geometry": ""}]}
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
        self.trip = TripRequest(origin=SEC, destination=WIDENER, leave_at="08:00", route=None)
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


# Replaces the MBTA, the model, rag and today's date for every test.
# reliability.py and rag.py then reach the Services object above instead of the internet.
@pytest.fixture(autouse=True)
def services(monkeypatch):
    fake = Services()
    monkeypatch.setattr(chat, "service_day", lambda leave: (SERVICE_DAY, "today"))
    monkeypatch.setattr(reliability, "sleep", lambda seconds: None)  # no real 1-second wait before a retry
    monkeypatch.setattr(rag, "today", lambda: TODAY)  # which construction reports count as recent
    monkeypatch.setattr(reliability, "walks_found", {})  # no walk remembered from an earlier test
    # The behaviour tests are written around the first four routes (the fake MBTA below has their timetables), so they
    # plan trips with those routes' part of the trip table; test_places.py checks the whole 30-route table.
    monkeypatch.setattr(places, "RIDES", {k: v for k, v in RIDES.items() if k[0] in ("1", "66", "70", "86")})
    monkeypatch.setattr(places, "sleep", lambda seconds: None)  # no real wait between address searches
    monkeypatch.setattr(alerts, "alerts_found", {"at": None, "data": None})  # no MBTA alerts remembered from an earlier test
    monkeypatch.setattr(places, "places_found", {})  # no address search remembered from an earlier test
    monkeypatch.setattr(reliability, "PARALLEL", 1)  # one bus at a time, so the requests come in a fixed order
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


# Gives what trip_routes() and ranked_routes() need for a trip between two listed places, the way plan_leg() builds it:
# the two places and the bus options between them.
def trip_between(start: str, end: str) -> tuple:
    origin, destination = find_place(start), find_place(end)
    return origin, destination, bus_options(origin, destination)
