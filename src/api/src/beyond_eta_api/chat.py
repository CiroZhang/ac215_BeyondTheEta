# Runs the conversation: Gemini reads each message, the code builds the routes, and Gemini writes the reply.
# app.py's /chat calls chat_reply(), which uses reliability.py for the routes, rag.py for construction notices and
# alerts.py for the MBTA alerts on the proposed routes.
import json
import os
from datetime import date, datetime
from itertools import pairwise
from time import perf_counter
from typing import NamedTuple

from google import genai
from google.genai import types

from .alerts import trip_alerts
from .places import BusOption, Transfer, bus_options, find_place, search_place, transfer_options
from .rag import construction_notices
from .reliability import BOSTON, hhmm, log_event, ranked_routes, service_day, to_minute
from .schemas import ROUTES, Alert, ChatResponse, Notice, Place, Route, Trip, TripPlan, TripRequest, Turn
from .stops_table import NICKNAMES, PLACES

MODEL = "gemini-3.5-flash-lite"

READ = """You read one message sent to a Boston-area transit app and fill in the trip fields.
- origin, destination: the start and the final destination, each exactly as named in the list of places below. Match what the user wrote to the closest place in the list, including nicknames and a place right next to a listed one. A place the list doesn't cover is "other". Take them from the new message; a place it doesn't name comes from the trip in the conversation. If there is none, or the user's place could mean several places in the list (like "the hospital"), use null.
- origin_as_written, destination_as_written: the start and the final destination exactly as the user wrote them (like "Canaday Hall" or "1 Oxford St"), whether or not they are in the list; null when not given.
- origin_search, destination_search: when that place is "other", try your best to say where it is, from what you know, as "<correctly spelled name>, <town>" so a map search finds it (fix typos and nicknames: "connant hall" is "Conant Hall, Cambridge"; "thayer" for a Harvard student is "Thayer Hall, Cambridge"; "the quad" is "Radcliffe Quadrangle, Cambridge"), or "<street address>, <town>" for an address. null when the place is in the list or you have no idea where it is.
- origin_near, destination_near: when that place is "other" and you know roughly where it is, the place in the list closest to it (within about a 20-minute walk), else null. It is only used if the address search finds nothing.
- stops: places the user wants to go through on the way, in order, named the same way (for "A to B to C", B), else an empty list.
- leave_at: the leave time as 24-hour "HH:MM" from the new message, else from the trip in the conversation, else null.
- route: "Bus <number>" (one of """ + ", ".join(ROUTES) + """) or "Walk" if the message asks about one of them, else null.

Places: """ + "; ".join(PLACES) + """
Nicknames: """ + "; ".join(f"{nickname} = {name}" for nickname, name in NICKNAMES.items())

WRITE = """You write the reply for Beyond the ETA, an app that compares how reliable bus and walking routes are for trips around Cambridge, Allston and Boston, using """ + str(len(ROUTES)) + """ MBTA bus routes (""" + ", ".join(ROUTES) + """).
Use only the facts in the JSON you're given. Never invent times, routes or delays.
Answer the new message using the conversation. Don't repeat the last answer. If the message isn't about the trip, reply briefly and kindly, then offer to help with the trip.
If missing is given, ask for those places (the start, the destination). If the message named a place that could mean several, ask which one.
If approximated is given, a place wasn't found exactly, so the trip was planned from or to the closest place the app knows: say so briefly ("I planned it from Harvard Square, the closest place I know to ...").
Never say the app isn't set up for a place, or doesn't cover it, unless not_covered says so.
If not_covered is given, say the app doesn't cover that place (the start, a stop, the destination) yet. It covers places near its bus routes: Harvard Square and the whole Harvard campus, Cambridge, Somerville, Allston, Brighton, Brookline, Longwood, the Fenway, Mission Hill, Jamaica Plain, Roxbury, Back Bay, Central Square, MIT, Watertown, Belmont, Arlington and Waltham.
If trips is empty and none of these apply, there is no trip to show. Say in a friendly way what the app can do.
The Coverage button at the top of the page lists the areas the app covers and the buses in each. Point to it when a place isn't covered or the user asks what is covered.
trips lists the legs of the trip in order: one leg for a simple trip, more when the user stops on the way. Each later leg starts when you'd usually arrive by the recommended route of the leg before.
For each leg:
- routes lists every option, sorted by latest arrival, earliest first. A route's role, when given, says how to describe it: "recommended" is the surest to get there in time; "usually faster but riskier" is usually quicker but can take longer. If the user asked about one route, answer about that route. Otherwise start with the recommended route, by name, and mention a "usually faster but riskier" route after it. Describe any other route only by its times. Never call a route faster, slower, safer or riskier unless its role says so.
- A route named like "Bus 66 → Bus 1" takes two buses with one change; its steps say where to change. If a wait step says a late bus can miss the next one, mention that the connection is tight.
- If no_bus_nearby is given, say no single bus of ours connects that leg's two places directly (offer any two-bus routes instead). If its routes is empty, say there is no route for that leg, so the rest of the trip wasn't planned.
- If no_more_buses is given, say those buses have no more trips scheduled that night. If unavailable is given, start the reply by saying it looks like the bus times for those buses can't be reached right now (the MBTA isn't answering), then recommend the routes that are given (often walking).
- A route whose reliability is "timetable only" has no prediction: say its times come from the MBTA timetable and may be off.
"usual" is the typical trip time and "latest" is the time 9 in 10 trips beat.
Use the clock times given, including next_bus (the scheduled bus to catch). Don't calculate new ones.
leave_at is when the rider leaves, not a time to arrive by. leave_day is "today" or "tomorrow". If it is "tomorrow", say the times are for tomorrow.
service_alerts, when given, are the MBTA's alerts in effect now on the buses of these routes; affects names the routes each one touches. If one touches the route you recommend or describe, mention it in a short clause in your own words (e.g. "the 66 has a posted delay"). If it is a big delay or a detour on the recommended route, suggest the next route instead.
construction_passages are Cambridge construction reports from the last four weeks that name a street the bus uses. If there are any, mention the most relevant one in a short clause, with its report week.
Two or three short sentences for one leg, about two per leg for more, plain text, no markdown."""

# What the rider sees when Gemini (Vertex AI) can't be reached. Without Gemini the message can't be read, so nothing else
# can be shown: the assistant is down. If the routes were already found and only the reply failed, they still show.
UNAVAILABLE = "Sorry, the trip assistant is down right now. Please come back in a few minutes."
ROUTES_ONLY = "I can't write a summary right now, but here are the routes I found."


# What it does: The reply when Gemini can't write one: "the assistant is down" if no route was found, otherwise
#   ROUTES_ONLY, opened by a note naming any buses the MBTA didn't answer for (e.g. "Looks like the bus times for Bus 66
#   and Bus 86 can't be reached right now...").
# In the project: chat_reply() uses it so a rider whose buses are unavailable still sees why only walking is shown,
#   even when Gemini is down too.
def fallback_reply(legs: list["PlannedLeg"], plans: list[TripPlan]) -> str:
    if not plans:
        return UNAVAILABLE
    down = [name for leg in legs for name in leg.unavailable]
    if not down:
        return ROUTES_ONLY
    names = ", ".join(down[:-1]) + f" and {down[-1]}" if len(down) > 1 else down[0]
    return (f"Looks like the bus times for {names} can't be reached right now (the MBTA isn't answering), so they're "
            f"left out. {ROUTES_ONLY}")


# Where Gemini is asked: Vertex AI in our Google Cloud project, unless GEMINI_BASE_URL names a stand-in. Only the
# integration tests (tests/integration/) set it: CI has no Google Cloud credentials, so they run a fake Gemini.
GEMINI_BASE_URL = os.environ.get("GEMINI_BASE_URL", "")


# What it does: Gives the Gemini client: Vertex AI in our project, or the stand-in at GEMINI_BASE_URL when it is set.
# In the project: ask_gemini() makes one for each request; 15-second timeout either way.
def gemini_client() -> genai.Client:
    if GEMINI_BASE_URL:
        return genai.Client(api_key="integration-test",
                            http_options=types.HttpOptions(base_url=GEMINI_BASE_URL, timeout=15000))
    return genai.Client(
        vertexai=True,
        project=os.environ["GOOGLE_CLOUD_PROJECT"],
        location="global",
        http_options=types.HttpOptions(timeout=15000),
    )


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
        client = gemini_client()
        return client.models.generate_content(model=MODEL, contents=contents, config=config)
    except Exception as err:  # noqa: BLE001
        log_event("ERROR", "gemini_failed", error=err)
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
    next_bus = format_clock_time(to_minute(route.departures[0])) if route.departures else None
    return {
        "name": route.name,
        "usual_min": route.med,
        "latest_min": route.p90,
        "reliability": route.level or "timetable only",
        "arrive_usual": format_clock_time(leave_minutes + route.med),
        "arrive_latest": format_clock_time(leave_minutes + route.p90),
        "next_bus": next_bus,
        "steps": [leg.label for leg in route.legs],
    }


# The result of planning one leg: its trip, ranked routes, the buses whose times couldn't be reached, the buses with no
# more trips that night, whether no bus connects its two places, when it starts, and its bus options (with their stops).
# plan_leg() builds it; plan_trip() collects them.
class PlannedLeg(NamedTuple):
    trip: Trip
    routes: list[Route]
    unavailable: list[str]
    finished: list[str]
    no_bus_nearby: bool
    leave_minutes: int
    options: list[BusOption | Transfer] = []


# Describes one leg for Gemini: its places, its routes with their clock times and roles, and what is missing or unavailable.
# build_reply_facts() calls it for each leg.
def leg_reply_facts(leg: PlannedLeg) -> dict:
    facts = {
        "trip": f"{leg.trip.origin} to {leg.trip.destination}",
        "leave_at": format_clock_time(leg.leave_minutes),
        "routes": [route_reply_facts(route, leg.leave_minutes) for route in leg.routes],
    }
    if leg.routes:
        # Each route's role is decided here, so Gemini never has to compare routes: the first is recommended, and
        # the route with the shortest usual trip, when it isn't the first (routes are ranked by latest arrival), is
        # usually faster but riskier.
        facts["routes"][0]["role"] = "recommended"
        fastest = min(range(len(leg.routes)), key=lambda i: leg.routes[i].med)
        if fastest != 0:
            facts["routes"][fastest]["role"] = "usually faster but riskier"
    if leg.no_bus_nearby:
        facts["no_bus_nearby"] = True
    if leg.finished:
        facts["no_more_buses"] = leg.finished
    if leg.unavailable:
        facts["unavailable"] = leg.unavailable
    return facts


# Collects everything Gemini needs to write the reply: the conversation, each leg with its routes and clock times, the
# notices, and any problem finding the trip (problems: missing, not_covered, or approximated when a place was replaced
# by the closest listed one).
# Called by chat_reply() before the writing request; working out the times here means Gemini never calculates them.
def build_reply_facts(conversation: str, message: str, trip_request: TripRequest, leave_day: str,
                      legs: list[PlannedLeg], notices: list[Notice], problems: dict,
                      alerts: list[Alert] | None = None) -> dict:
    # Alerts only when there are some, so Gemini isn't given anything to talk about when nothing is wrong.
    extra = {"service_alerts": [a.model_dump(include={"affects", "effect", "header"}) for a in alerts]} if alerts else {}
    return {
        "conversation": conversation,
        "message": message,
        "leave_day": leave_day,
        "asked_about": trip_request.route,
        "trips": [leg_reply_facts(leg) for leg in legs],
        "construction_passages": [notice.model_dump() for notice in notices],
        **extra,
        **problems,
    }


# Plans one leg between two places: the buses the model knows between them (or two-bus trips with one change when no
# single bus connects them), plus walking the whole way, ranked.
# Called by plan_trip() for each leg, with the time that leg starts.
def plan_leg(origin: Place, destination: Place, leave_minutes: int, day: date) -> PlannedLeg:
    trip = Trip(origin=origin.name, destination=destination.name, leave_at=hhmm(leave_minutes))
    options = bus_options(origin, destination)
    # Two buses with one change only when no single bus connects the places.
    all_options = options or transfer_options(origin, destination)
    routes, unavailable, finished = ranked_routes(origin, destination, all_options, leave_minutes, day)
    return PlannedLeg(trip, routes, unavailable, finished, not options, leave_minutes, all_options)


# What it does: Shortens a long address to its first part and its town ("Thayer Hall, Harvard University, Cambridge, MA"
#   becomes "Thayer Hall, Cambridge"), the form the address search finds best; None when there is nothing to shorten.
# In the project: plan_trip() searches this when Gemini's full guess isn't found, before the words as written.
def short_address(text: str | None) -> str | None:
    parts = [part.strip() for part in (text or "").split(",") if part.strip()]
    if parts and parts[-1].upper() in ("MA", "MASSACHUSETTS", "USA", "US"):
        parts = parts[:-1]
    return f"{parts[0]}, {parts[-1]}" if len(parts) > 2 else None


# Looks up the start, any stops and the destination in our list, then plans each leg in order. A later leg starts when
# you'd usually arrive by the recommended route of the leg before; after a leg with no route, the rest isn't planned.
# Called by chat_reply(). With neither end named (small talk) there is no trip; with one missing, the reply asks for it.
def plan_trip(trip_request: TripRequest, leave_minutes: int, day: date) -> tuple[list[PlannedLeg], dict]:
    if not trip_request.origin and not trip_request.destination:
        return [], {}
    missing = [end for end, name in (("start", trip_request.origin), ("destination", trip_request.destination)) if not name]
    if missing:
        return [], {"missing": missing}

    names = [trip_request.origin, *trip_request.stops, trip_request.destination]
    labels = ["start", *[f"stop {n}" for n in range(1, len(trip_request.stops) + 1)], "destination"]
    # A place not in our list ("other"), e.g. a dorm or a street address, is looked up with the address search.
    # Gemini's full, corrected address is searched first (a bare "thayer" would find Thayer St in the South End, not
    # Thayer Hall), then the words as written; as a last resort the listed place Gemini says is closest is used (the
    # reply then says so).
    blank = [None] * len(trip_request.stops)
    written = [trip_request.origin_as_written, *blank, trip_request.destination_as_written]
    guessed = [trip_request.origin_search, *blank, trip_request.destination_search]
    nearby = [trip_request.origin_near, *blank, trip_request.destination_near]
    places, approximated = [], []
    for name, text, guess, near in zip(names, written, guessed, nearby, strict=True):
        place = find_place(name)
        if place is None and name == "other":
            for query in dict.fromkeys(q for q in (guess, short_address(guess), text) if q):  # each different text once
                place = search_place(query)
                if place is not None:
                    place = place.model_copy(update={"name": text or query})
                    break
            if place is None and near and find_place(near):
                place = find_place(near)
                approximated.append({"asked": text or guess, "used": near})
        places.append(place)
    not_covered = [label for label, place in zip(labels, places, strict=True) if place is None]
    if not_covered:
        return [], {"not_covered": not_covered}

    legs = []
    for origin, destination in pairwise(places):
        leg = plan_leg(origin, destination, leave_minutes, day)
        legs.append(leg)
        if not leg.routes:
            break
        leave_minutes += leg.routes[0].med
    return legs, {"approximated": approximated} if approximated else {}


# Answers one chat message with a reply, the trip, the ranked routes and any construction notices.
# Called by chat() in app.py; asks Gemini to read the message, gets routes from ranked_routes() and notices from construction_notices(), then asks Gemini to write the reply.
def chat_reply(message: str, history: list[Turn]) -> ChatResponse:
    started = perf_counter()
    # Gemini reads the new message together with the conversation so far.
    conversation = "\n".join(f"{turn.role}: {turn.text}" for turn in history)
    reading = ask_gemini(READ, f"Conversation so far\n{conversation}\n\nNew message\n{message}", schema=TripRequest)
    if reading is None or reading.parsed is None:
        log_event("INFO", "chat", trip_read=False, seconds=round(perf_counter() - started, 2))
        return ChatResponse(reply=UNAVAILABLE)
    trip_request = reading.parsed

    # Use the leave time from the message, or the current Boston time when none was given.
    leave_at = trip_request.leave_at or datetime.now(BOSTON).strftime("%H:%M")
    leave_minutes = to_minute(leave_at)
    # Today's MBTA timetable, or tomorrow's if that time has already passed.
    day, leave_day = service_day(leave_minutes)

    # Find the places, then the routes for each leg.
    legs, problems = plan_trip(trip_request, leave_minutes, day)

    # Each leg shows its recommended route, unless the user asked about another route that leg has. Construction
    # reports are searched for the stops of the buses shown (a walk has none).
    plans, shown_stops, alerts = [], [], {}
    alerts_reached = True
    for leg in legs:
        if leg.routes:
            # The MBTA alerts that touch this leg's proposed routes, merged across legs (one alert can touch several).
            names = {route.name for route in leg.routes}
            found = trip_alerts([o for o in leg.options if o.name in names], day, leg.leave_minutes)
            if found is None:
                alerts_reached = False
            for alert in found or []:
                if alert.id in alerts:
                    alerts[alert.id].affects += [n for n in alert.affects if n not in alerts[alert.id].affects]
                else:
                    alerts[alert.id] = alert
            asked = [route for route in leg.routes if route.name == trip_request.route]
            focus = (asked or leg.routes)[0].name
            plans.append(TripPlan(trip=leg.trip, routes=leg.routes, focus=focus))
            shown_stops += next((option.stops for option in leg.options if option.name == focus), [])
    notices = construction_notices(shown_stops)

    # Gemini writes the reply from the computed facts only.
    alert_list = list(alerts.values())
    reply_facts = build_reply_facts(conversation, message, trip_request, leave_day, legs, notices, problems, alert_list)
    writing = ask_gemini(WRITE, json.dumps(reply_facts))
    if writing is not None and writing.text:
        reply = writing.text.strip()
    else:  # Gemini failed only for the reply: the routes still show, with a note if some buses were unavailable
        reply = fallback_reply(legs, plans)

    # One log line per chat, so a bad answer can be traced to Gemini, the MBTA, the model or rag in Cloud Logging.
    log_event("INFO", "chat", trip_read=True, origin=trip_request.origin, stops=trip_request.stops,
              destination=trip_request.destination, leave_at=leave_at, leave_day=leave_day, problems=list(problems),
              legs=[{"trip": f"{leg.trip.origin} to {leg.trip.destination}", "leave_at": leg.trip.leave_at,
                     "routes": [{"name": r.name, "usual": r.med, "latest": r.p90, "level": r.level} for r in leg.routes],
                     "unavailable": leg.unavailable, "no_more_buses": leg.finished} for leg in legs],
              notices=len(notices), alerts=len(alert_list) if alerts_reached else None, reply_written=writing is not None and bool(writing.text), seconds=round(perf_counter() - started, 2))

    # Small talk, a missing or unknown place, or no route: the reply only, with an empty trips list.
    return ChatResponse(reply=reply, trips=plans, notices=notices, alerts=alert_list if alerts_reached else None)
