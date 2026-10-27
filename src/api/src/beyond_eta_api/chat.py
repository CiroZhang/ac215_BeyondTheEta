# The steps behind /chat
# Gemini reads the message, reliability.py builds the routes, rag.py finds construction notices, Gemini writes the reply
import json
import logging
import os
from datetime import datetime

from google import genai
from google.genai import types

from .rag import construction_notices
from .reliability import BOSTON, BUSES, PATH, PLACES, ranked_routes, to_minute
from .schemas import ChatResponse, Notice, Route, Trip, TripRequest, Turn

log = logging.getLogger(__name__)
MODEL = "gemini-3.5-flash-lite"

READ = """You read one message sent to a campus transit app and fill in the trip fields.
Known places: "SEC" (Science and Engineering Complex, in Allston) and "Widener" (Widener Library, in Harvard Yard). Any other place is "other".
- origin, destination: the places named in the new message. If only one is named, the other is the other known place. If none are named, use the trip from the conversation. If there is no trip at all, null.
- leave_at: the leave time as 24-hour "HH:MM" from the new message, else from the trip in the conversation, else null.
- route: "Bus 66", "Bus 86" or "Walk" if the message asks about one of them, else null."""

WRITE = """You write the reply for Beyond the ETA, an app that compares how reliable the bus and walking routes between the SEC and Widener Library are, in either direction.
Use only the facts in the JSON you're given. Never invent times, routes or delays.
Answer the new message using the conversation. Don't repeat the last answer. If the message isn't about the trip, reply briefly and kindly, then offer to help with the trip.
If routes is empty, there is no trip to show. Say in a friendly way what the app can do.
"usual" is the typical trip time and "latest" is the time 9 in 10 trips beat.
routes lists every option for the trip, sorted by latest arrival, earliest first. If the user asked about one route, answer about that route. Otherwise recommend the first route. If faster_alternative is given, say that route is usually faster but can take longer. Otherwise don't call any route faster.
Use the clock times given, including next_bus (the scheduled bus to catch). Don't calculate new ones.
If no_more_buses is given, tell the user those buses have no more trips scheduled that night.
construction_passages are past reports found by text search and may not apply. Mention one only if it names a street on the route, with its report date.
Two or three short sentences, plain text, no markdown."""

UNAVAILABLE = "I can't reach Gemini right now. Please try again in a minute."


# Sends one request to Gemini and gives back its answer
# Uses Gemini through Vertex AI in our Google Cloud project
# Gives back nothing if Gemini can't be reached
def ask(instructions: str, contents: str, schema: type | None = None):
    config = types.GenerateContentConfig(
        system_instruction=instructions, temperature=0,
        response_mime_type="application/json" if schema else None, response_schema=schema)
    try:
        client = genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location="global", http_options=types.HttpOptions(timeout=15000))
        return client.models.generate_content(model=MODEL, contents=contents, config=config)
    except Exception as err:  # noqa: BLE001
        log.warning("Gemini call failed: %s", err)
        return None


# Turns minutes after midnight into a time people read, like "2:24 PM"
# Used for the times in Gemini's reply
def fmt(minute: int) -> str:
    h, m = divmod(minute % (24 * 60), 60)
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


# Collects the facts Gemini writes the reply from
# Clock times are worked out here, so Gemini never calculates them
def facts(conversation: str, message: str, request: TripRequest, leave: int,
          routes: list[Route], notices: list[Notice]) -> dict:
    out = {
        "conversation": conversation, "message": message, "leave_at": fmt(leave),
        "asked_about": request.route,
        "routes": [{"name": r.name, "usual_min": r.med, "latest_min": r.p90,
                    "reliability": r.level, "arrive_usual": fmt(leave + r.med),
                    "arrive_latest": fmt(leave + r.p90),
                    "next_bus": fmt(to_minute(r.departures[0])) if r.departures else None,
                    "steps": [leg.label for leg in r.legs]}
                   for r in routes],
        "construction_passages": [n.model_dump() for n in notices],
    }
    if routes:
        out["trip"] = f"{PLACES[request.origin]} to {PLACES[request.destination]}"
        fastest = min(routes, key=lambda r: r.med)
        if fastest is not routes[0]:
            out["faster_alternative"] = fastest.name
        # buses left out of routes because they have no more trips that night
        names = [r.name for r in routes]
        gone = [f"Bus {bus}" for bus in BUSES if f"Bus {bus}" not in names]
        if gone:
            out["no_more_buses"] = gone
    return out


# Runs every step for one chat message
# Gemini reads the message and the conversation, the code builds and scores the routes
# rag.py finds construction notices, and Gemini writes the reply from all of that
def chat_reply(message: str, history: list[Turn]) -> ChatResponse:
    conversation = "\n".join(f"{t.role}: {t.text}" for t in history)
    response = ask(READ, f"Conversation so far\n{conversation}\n\nNew message\n{message}", schema=TripRequest)
    request = response.parsed if response else None
    if request is None:
        return ChatResponse(reply=UNAVAILABLE)
    leave_at = request.leave_at or datetime.now(BOSTON).strftime("%H:%M")
    leave = to_minute(leave_at)
    routes = ranked_routes(request.origin, request.destination, leave)
    focus = next((r for r in routes if r.name == request.route), routes[0]) if routes else None
    notices = construction_notices(focus) if focus else []
    response = ask(WRITE, json.dumps(facts(conversation, message, request, leave, routes, notices)))
    reply = response.text.strip() if response and response.text else UNAVAILABLE
    if not routes:
        return ChatResponse(reply=reply)
    trip = Trip(origin=PLACES[request.origin], destination=PLACES[request.destination],
                leave_at=leave_at, path=PATH if request.origin == "SEC" else PATH[::-1])
    return ChatResponse(reply=reply, trip=trip, routes=routes, focus=focus.name, notices=notices)
