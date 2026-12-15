"""Integration tests against the running services, over HTTP, the way the browser and the api reach them.

They need the stack in tests/integration/docker-compose.yml up (README.md here); CI starts it on every pull request
(the `integration` job in .github/workflows/ci.yml). The frontend, api, model and rag are the real images; Gemini, the MBTA, the
walking router and the address search are stand-ins (fakes.py), and Gemini is the api's fake (GEMINI_MODE=fake), so the answers are the same every run.
Only the Python standard library, so: uvx pytest tests/integration
"""
import json
import os
import urllib.error
import urllib.request
from datetime import date, timedelta

import pytest

FRONTEND = os.environ.get("FRONTEND_URL", "http://localhost:8080")
API = os.environ.get("API_URL", "http://localhost:8000")
MODEL = os.environ.get("MODEL_URL", "http://localhost:8001")
RAG = os.environ.get("RAG_URL", "http://localhost:8002")
FAKES = os.environ.get("FAKES_URL", "http://localhost:9000")
DEMO = "(Demo mode: this reply was written without Gemini.)"  # how the api's fake Gemini ends every reply
SEC, WIDENER = "Harvard Science and Engineering Complex", "Widener Library"


# What it does: Sends one request and gives back (status, body), the body read as JSON when it is JSON.
def call(method: str, url: str, body: dict | None = None) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as err:
        status, raw = err.code, err.read()
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode()


def chat(message: str) -> dict:
    status, body = call("POST", f"{FRONTEND}/chat", {"message": message, "history": []})
    assert status == 200, body
    return body


# --- frontend (nginx) ---

# nginx serves the page at /app, as riders open it.
def test_frontend_serves_the_page():
    status, page = call("GET", f"{FRONTEND}/app")
    assert status == 200
    assert "<html" in page.lower()


# nginx forwards /health and /warm to the running api (the uptime check and the page's wake-up call).
def test_frontend_forwards_health_and_warm_to_the_api():
    assert call("GET", f"{FRONTEND}/health") == (200, {"status": "ok"})
    status, body = call("POST", f"{FRONTEND}/warm")
    assert (status, body) == (202, {"status": "waking"})


# --- api ---

# The running api serves its OpenAPI contract with the three endpoints the page uses.
def test_api_publishes_its_contract():
    status, spec = call("GET", f"{API}/openapi.json")
    assert status == 200
    assert {"/chat", "/health", "/warm"} <= set(spec["paths"])


# A trip question sent to nginx goes through every service: (fake) Gemini reads it, the MBTA timetable, the model's
# predicted range and rating, rag's construction notice, the MBTA alerts, and Gemini writes the reply.
def test_chat_plans_a_trip_through_every_service():
    body = chat("from SEC to Widener Library at 8am")

    assert body["reply"].endswith(DEMO) and "Bus" in body["reply"]  # (fake) Gemini wrote the reply
    plan = body["trips"][0]
    assert (plan["trip"]["origin"], plan["trip"]["destination"]) == (SEC, WIDENER)  # Gemini read the message
    names = [route["name"] for route in plan["routes"]]
    assert "Walk" in names
    buses = [route for route in plan["routes"] if route["bus"]]
    assert buses, names
    assert all(route["departures"] for route in buses)  # the MBTA's timetable was read
    # the model service answered: Bus 66 or 86 (in the sample model) has a predicted range and rating
    predicted = [r for r in buses if r["level"] is not None and r["name"] in ("Bus 66", "Bus 86")]
    assert predicted, [(r["name"], r["level"]) for r in buses]
    assert all(r["p90"] >= r["med"] > 0 for r in predicted)
    assert plan["focus"] in ("Bus 66", "Bus 86")  # the fake walk is 40 minutes, so a bus is recommended
    # rag answered: last week's report on Harvard Square, where these buses stop
    assert any("Harvard Square" in notice["text"] for notice in body["notices"]), body["notices"]
    assert body["alerts"] == []  # the MBTA was asked and has none

    _, requests = call("GET", f"{FAKES}/requests")
    paths = [r["path"] for r in requests]
    assert "/mbta/schedules" in paths and "/mbta/alerts" in paths
    assert any(p.startswith("/walk/") for p in paths)


# A message naming no places gets a reply asking where to go, and no trip.
def test_small_talk_gets_a_reply_and_no_trip():
    body = chat("hello, what can you do?")
    assert body["reply"].startswith("Tell me where you're going")
    assert body["trips"] == []


# Requests the api can't use (no message, empty, over 500 characters, a bad history) get 422.
@pytest.mark.parametrize("payload", [{}, {"message": ""}, {"message": "x" * 501}, {"message": "hi", "history": "no"}])
def test_chat_rejects_bad_requests(payload):
    status, _ = call("POST", f"{FRONTEND}/chat", payload)
    assert status == 422


# --- model ---

# The model service's /health names the model folder it loaded.
def test_model_health_names_the_model_served():
    status, body = call("GET", f"{MODEL}/health")
    assert status == 200
    assert body["status"] in ("ok", "degraded")  # degraded only means MBTA or weather didn't answer the model
    assert body["model_version"]


# POST /predict for Bus 66 from N Harvard St @ Western Ave to Harvard gives an arrival inside its 80% range.
def test_model_predicts_an_arrival_with_a_range():
    tomorrow = date.today() + timedelta(days=1)
    trip = {"route": "66", "start_id": "2561", "stop_id": "76123", "scheduled": f"{tomorrow}T08:15"}
    status, body = call("POST", f"{MODEL}/predict", trip)
    assert status == 200, body
    arrival = body[0]["arrival"]
    low, high = arrival["range"]
    assert low <= arrival["predicted"] <= high


# A stop the model doesn't know gets 400, not a server error.
def test_model_rejects_an_unknown_stop():
    trip = {"route": "66", "start_id": "no-such-stop", "stop_id": "76123", "scheduled": "2026-12-14T08:15"}
    assert call("POST", f"{MODEL}/predict", trip)[0] == 400


# --- rag ---

# rag finds last week's report for a street question, and /version names the index (one report).
def test_rag_finds_the_report_and_names_its_index():
    status, passages = call("GET", f"{RAG}/search?q=Construction%20on%20Harvard%20Sq")
    assert status == 200
    assert passages and {"text", "report", "page", "url"} <= set(passages[0])
    status, version = call("GET", f"{RAG}/version")
    assert status == 200
    assert version["index_version"] and version["reports"] == 1


# An empty search question gets 422.
def test_rag_rejects_an_empty_question():
    assert call("GET", f"{RAG}/search?q=")[0] == 422
