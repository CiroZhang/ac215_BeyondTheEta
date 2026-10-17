"""The /chat harness: Gemini reads the message, the code computes the routes, Gemini writes the reply.

The route numbers sent to the page always come from reliability.py, never from Gemini's text.
"""
import json
import logging
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from google import genai
from google.genai import types

from .reliability import PLACES, ranked_routes, trip_path
from .schemas import TripRequest

log = logging.getLogger(__name__)
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
BOSTON = ZoneInfo("America/New_York")  # the container's own clock is UTC

READ = """You read one message sent to a campus transit app and fill in the trip fields.
Known places: "SEC" (Science and Engineering Complex, in Allston) and "Widener" (Widener Library, in Harvard Yard). Any other place is "other".
- about_trip: true if the message asks about getting somewhere or about a route, else false.
- origin, destination: the places named. If only one is named, the other is the other known place.
- leave_at: the leave time as 24-hour "HH:MM" if the message gives one, else null.
- route: "Bus 66", "Bus 86" or "Walk" if the message asks about one of them, else null."""

WRITE = """You write the reply for Beyond the ETA, an app that shows how reliable each way of getting across campus is.
Use only the facts in the JSON you're given. Never invent times, routes or delays.
"usual" is the median trip time and "latest" is the 90th percentile: 9 in 10 past trips were this fast or faster.
Routes are listed most dependable first. If the user asked about one route, answer about that route. Otherwise recommend the first route, If faster_alternative is given, say that route is usually faster but can take longer. Otherwise don't call any route faster.
Use the clock times given, including next_bus (the scheduled bus to catch). Don't calculate new ones. Mention construction passages only if given.
Two or three short sentences, plain text, no markdown."""

HELP = ("I can compare bus and walking routes between the SEC and Widener Library and tell you "
        "how reliable each one is. Try asking about a trip.")
ONLY_TWO_PLACES = "For now I only know trips between the SEC and Widener Library, in either direction."
UNAVAILABLE = "I can't reach Gemini right now. Please try again in a minute."


def ask(instructions: str, contents: str, schema: type | None = None):
    """One Gemini call. None if there is no key or the call fails."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        log.warning("No GEMINI_API_KEY set")
        return None
    config = types.GenerateContentConfig(
        system_instruction=instructions, temperature=0,
        response_mime_type="application/json" if schema else None, response_schema=schema)
    try:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=15_000))  # ms
        return client.models.generate_content(model=MODEL, contents=contents, config=config)
    except Exception as err:  # noqa: BLE001  network, quota, bad key
        log.warning("Gemini call failed: %s", err)
        return None


def fmt(minute: int) -> str:
    h, m = divmod(minute % (24 * 60), 60)
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def chat_reply(message: str) -> dict:
    response = ask(READ, message, schema=TripRequest)
    request = response.parsed if response else None
    if request is None:
        return {"reply": UNAVAILABLE}
    if not request.about_trip:
        return {"reply": HELP}
    valid_time = re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", request.leave_at or "")
    leave_at = request.leave_at if valid_time else datetime.now(BOSTON).strftime("%H:%M")
    leave = int(leave_at[:2]) * 60 + int(leave_at[3:])
    routes = ranked_routes(request.origin, request.destination, leave)
    if not routes:
        return {"reply": ONLY_TWO_PLACES}
    focus = next((r for r in routes if r["name"] == request.route), routes[0])
    facts = {
        "message": message, "leave_at": fmt(leave), "asked_about": request.route,
        "trip": f"{PLACES[request.origin]} to {PLACES[request.destination]}",
        "routes": [{"name": r["name"], "usual_min": r["med"], "latest_min": r["p90"],
                    "reliability": r["level"], "arrive_usual": fmt(leave + r["med"]),
                    "arrive_latest": fmt(leave + r["p90"]),
                    "next_bus": r["departures"][:1]} for r in routes],
        "construction_passages": [],  # Leo's RAG search plugs in here, using the routes' street_names
    }
    fastest = min(routes, key=lambda r: r["med"])
    if fastest is not routes[0]:
        facts["faster_alternative"] = fastest["name"]
    response = ask(WRITE, json.dumps(facts))
    reply = (response.text.strip() if response and response.text else
             f"{focus['name']}: usually {focus['med']} min, up to {focus['p90']} min.")
    trip = {"origin": PLACES[request.origin], "destination": PLACES[request.destination],
            "leave_at": leave_at, "path": trip_path(request.origin)}
    return {"reply": reply, "trip": trip, "routes": routes, "focus": focus["name"]}
