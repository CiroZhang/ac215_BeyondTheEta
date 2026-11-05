# Runs the conversation: Gemini reads each message, the code builds the routes, and Gemini writes the reply.
# app.py's /chat calls chat_reply(), which uses reliability.py for the routes and rag.py for construction notices.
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


# Sends one request to Gemini through Vertex AI in our Google Cloud project and gives back its answer.
# chat_reply() calls it twice, to read the message and to write the reply; it gives back None if Gemini can't be reached.
def ask_gemini(instructions: str, contents: str, schema: type | None = None):
    config = types.GenerateContentConfig(
        system_instruction=instructions,
        temperature=0,
        response_mime_type="application/json" if schema else None,
        response_schema=schema,
    )
    try:
        client = genai.Client(
            vertexai=True,
            project=os.environ["GOOGLE_CLOUD_PROJECT"],
            location="global",
            http_options=types.HttpOptions(timeout=15000),
        )
        return client.models.generate_content(model=MODEL, contents=contents, config=config)
    except Exception as err:  # noqa: BLE001
        log.warning("Gemini call failed: %s", err)
        return None


# Turns minutes after midnight into a time people read, like "2:24 PM", wrapping late-night minutes (1470 becomes "12:30 AM").
# route_reply_facts() and build_reply_facts() use it for every clock time they give Gemini.
def format_clock_time(total_minutes: int) -> str:
    hour, minute = divmod(total_minutes % (24 * 60), 60)
    period = "AM" if hour < 12 else "PM"
    return f"{hour % 12 or 12}:{minute:02d} {period}"


# Describes one route for Gemini: its usual and latest minutes and arrival times, its reliability, its next bus and its steps.
# build_reply_facts() calls it for each route, counting from the trip's leave time.
def route_reply_facts(route: Route, leave_minutes: int) -> dict:
    next_bus = None
    if route.departures:
        next_bus = format_clock_time(to_minute(route.departures[0]))
    return {
        "name": route.name,
        "usual_min": route.med,
        "latest_min": route.p90,
        "reliability": route.level,
        "arrive_usual": format_clock_time(leave_minutes + route.med),
        "arrive_latest": format_clock_time(leave_minutes + route.p90),
        "next_bus": next_bus,
        "steps": [leg.label for leg in route.legs],
    }


# Collects everything Gemini needs to write the reply: the conversation, the routes with their clock times, and the notices.
# Called by chat_reply() before the writing request; working out the times here means Gemini never calculates them.
def build_reply_facts(conversation: str, message: str, trip_request: TripRequest, leave_minutes: int,
                      routes: list[Route], notices: list[Notice]) -> dict:
    reply_facts = {
        "conversation": conversation,
        "message": message,
        "leave_at": format_clock_time(leave_minutes),
        "asked_about": trip_request.route,
        "routes": [route_reply_facts(route, leave_minutes) for route in routes],
        "construction_passages": [notice.model_dump() for notice in notices],
    }
    if routes:
        reply_facts["trip"] = f"{PLACES[trip_request.origin]} to {PLACES[trip_request.destination]}"

        # Routes are ranked by latest arrival, so the route with the shortest usual trip may come later.
        fastest_route = min(routes, key=lambda route: route.med)
        if fastest_route is not routes[0]:
            reply_facts["faster_alternative"] = fastest_route.name

        # trip_routes() leaves out a bus that has no more trips that night.
        route_names = [route.name for route in routes]
        stopped_buses = [f"Bus {bus}" for bus in BUSES if f"Bus {bus}" not in route_names]
        if stopped_buses:
            reply_facts["no_more_buses"] = stopped_buses
    return reply_facts


# Answers one chat message with a reply, the trip, the ranked routes and any construction notices.
# Called by chat() in app.py; asks Gemini to read the message, gets routes from ranked_routes() and notices from construction_notices(), then asks Gemini to write the reply.
def chat_reply(message: str, history: list[Turn]) -> ChatResponse:
    # Gemini reads the new message together with the conversation so far.
    conversation = "\n".join(f"{turn.role}: {turn.text}" for turn in history)
    reading = ask_gemini(READ, f"Conversation so far\n{conversation}\n\nNew message\n{message}", schema=TripRequest)
    if reading is None or reading.parsed is None:
        return ChatResponse(reply=UNAVAILABLE)
    trip_request = reading.parsed

    # Use the leave time from the message, or the current Boston time when none was given.
    leave_at = trip_request.leave_at or datetime.now(BOSTON).strftime("%H:%M")
    leave_minutes = to_minute(leave_at)
    routes = ranked_routes(trip_request.origin, trip_request.destination, leave_minutes)

    # Show the recommended route, unless the user asked about another route that is available.
    selected_route = None
    if routes:
        selected_route = routes[0]
        for route in routes:
            if route.name == trip_request.route:
                selected_route = route
    notices = construction_notices(selected_route) if selected_route else []

    # Gemini writes the reply from the computed facts only.
    reply_facts = build_reply_facts(conversation, message, trip_request, leave_minutes, routes, notices)
    writing = ask_gemini(WRITE, json.dumps(reply_facts))
    reply = UNAVAILABLE
    if writing is not None and writing.text:
        reply = writing.text.strip()

    # Small talk or a trip we don't cover: the reply only, with the other fields left empty.
    if not routes:
        return ChatResponse(reply=reply)
    map_path = PATH if trip_request.origin == "SEC" else PATH[::-1]
    trip = Trip(origin=PLACES[trip_request.origin], destination=PLACES[trip_request.destination],
                leave_at=leave_at, path=map_path)
    return ChatResponse(reply=reply, trip=trip, routes=routes, focus=selected_route.name, notices=notices)
