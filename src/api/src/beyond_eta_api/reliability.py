# Builds every route option for a trip and works out how reliable each one is.
# chat_reply() calls ranked_routes(); this file asks the MBTA for schedules and Ciro's model for arrivals.
import json
import os
import urllib.parse
import urllib.request
from datetime import date, datetime, time, timedelta
from math import sqrt
from zoneinfo import ZoneInfo

from .schemas import Leg, Route
from .stops_table import STOPS_TABLE

BOSTON = ZoneInfo("America/New_York")
PLACES = {"SEC": "Science and Engineering Complex", "Widener": "Widener Library"}

# An approximate line on the map from the SEC to Widener, which the page draws (reversed for the other direction).
# chat_reply() puts it in the Trip; a bus route's bus=[1, 5] marks the part of it covered by bus.
PATH = [
    [42.3634, -71.1255],
    [42.3651, -71.1264],
    [42.3683, -71.1238],
    [42.3699, -71.1219],
    [42.3718, -71.1197],
    [42.3730, -71.1190],
    [42.3734, -71.1167],
]

# The address of Ciro's model: its name on the Docker network, unless the MODEL_URL setting gives another (on Cloud Run).
# bus_arrival() sends its prediction requests here.
MODEL_URL = os.environ.get("MODEL_URL", "http://model:8001/predict")

BUSES = ["66", "86"]

# Estimates for walking the whole way: 31 usual minutes and 33 latest minutes.
# trip_routes() uses it for the Walk route.
WALK = {"med": 31, "p90": 33}


# Turns a clock time like "14:24" into minutes after midnight (864); times before 3:00 count as late that night (01:30 becomes 1530).
# chat_reply() uses it for the leave time and route_reply_facts() for the next bus; MBTA and model timestamps go through service_minutes().
def to_minute(clock: str) -> int:
    minute = int(clock[:2]) * 60 + int(clock[3:5])
    if minute < 3 * 60:
        minute += 24 * 60
    return minute


# Turns a full MBTA or model timestamp into minutes since midnight of the chosen Monday, keeping the date (Tuesday 03:02 is 1622).
# departures() and bus_arrival() call it with the service_day that trip_routes() chose.
def service_minutes(timestamp: str, service_day: date) -> int:
    midnight = datetime.combine(service_day, time.min, tzinfo=BOSTON)
    event_time = datetime.fromisoformat(timestamp)
    elapsed = event_time - midnight
    return int(elapsed.total_seconds() // 60)


# Turns minutes after midnight back into a 24-hour clock time like "14:24", wrapping late-night minutes (25:30 becomes "01:30").
# Used for the departure times sent to the page and the scheduled time sent to Ciro's model.
def hhmm(minute: int) -> str:
    return f"{minute // 60 % 24:02d}:{minute % 60:02d}"


# Gives the date of the coming Monday (today, if it is Monday), because every schedule and prediction uses Monday for now.
# trip_routes() calls it once per trip and passes the date to every MBTA and model request.
def monday() -> date:
    today = datetime.now(BOSTON).date()
    days_until_monday = -today.weekday() % 7
    return today + timedelta(days=days_until_monday)


# Asks the MBTA for the next 3 buses on a route that leave a stop after a given time, using Monday's timetable.
# Called by trip_routes(); the first time goes to bus_arrival(), and an empty list means no more buses that night.
def departures(stop_id: str, route: str, after: int, service_day: date) -> list[int]:
    # After midnight is written 24:00 and up, like the MBTA's own timetable.
    earliest_time = f"{after // 60:02d}:{after % 60:02d}"
    query = urllib.parse.urlencode({
        "filter[stop]": stop_id,
        "filter[route]": route,
        "filter[date]": str(service_day),
        "filter[min_time]": earliest_time,
        "sort": "departure_time",
        "page[limit]": 3,
    })
    with urllib.request.urlopen(f"https://api-v3.mbta.com/schedules?{query}", timeout=5) as response:
        schedule = json.load(response)["data"]

    times = []
    for bus in schedule:
        departure_time = bus["attributes"]["departure_time"]
        # A bus that ends its trip at this stop has no departure time.
        if departure_time is not None:
            times.append(service_minutes(departure_time, service_day))
    return times


# Asks Ciro's model when a scheduled bus will actually reach the stop where you get off, as a usual and a latest time.
# Called by trip_routes() with the next bus from departures(); a bus after midnight is sent with Tuesday's date.
def bus_arrival(route: str, start_id: str, stop_id: str, scheduled: int, service_day: date) -> tuple[int, int]:
    day = service_day + timedelta(days=scheduled // (24 * 60))
    trip = {"route": route, "start_id": start_id, "stop_id": stop_id, "scheduled": f"{day}T{hhmm(scheduled)}"}
    request = urllib.request.Request(MODEL_URL, data=json.dumps(trip).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        arrival = json.load(response)[0]["arrival"]
    usual = service_minutes(arrival["predicted"], service_day)
    latest = service_minutes(arrival["range"][1], service_day)
    return usual, latest


# Makes one walking leg to a place, where the latest time is the usual time plus 1 minute.
# trip_routes() uses it for the walk to the bus stop and the walk from the stop to the destination.
def walk(to: str, minutes: int) -> Leg:
    return Leg(label=f"Walk to {to}", med=minutes, p90=minutes + 1)


# Finishes a route: adds up its legs' usual minutes, combines their spreads into a latest time, and rates the gap High, Medium or Low.
# Called by trip_routes() for every route; bus is the part of PATH covered by bus (None for walking), times are departures in minutes.
def score(name: str, bus: list[int] | None, times: list[int], legs: list[Leg]) -> Route:
    usual = sum(leg.med for leg in legs)
    squared_spreads = [(leg.p90 - leg.med) ** 2 for leg in legs]
    latest = round(usual + sqrt(sum(squared_spreads)))
    gap = latest - usual
    if gap <= 3:
        level = "High"
    elif gap <= 7:
        level = "Medium"
    else:
        level = "Low"

    return Route(
        name=name,
        bus=bus,
        departures=[hhmm(t) for t in times],
        legs=legs,
        med=usual,
        p90=latest,
        level=level,
    )


# Builds a route for each bus that still runs that night, plus one for walking the whole way, counting the wait at the stop in the ride.
# Called by ranked_routes(); gets bus times from departures() and arrival times from bus_arrival(), then hands each route to score().
def trip_routes(origin: str, destination: str, leave: int) -> list[Route]:
    stops = STOPS_TABLE.get((origin, destination))
    if not stops:
        return []

    service_day = monday()
    at_stop = leave + stops["walk_to_start"]
    routes = []
    for bus in BUSES:
        times = departures(stops["start_id"], bus, at_stop, service_day)
        if not times:
            continue

        usual, latest = bus_arrival(bus, stops["start_id"], stops["end_id"], times[0], service_day)
        legs = [
            walk(stops["start"], stops["walk_to_start"]),
            Leg(label=f"Bus {bus} to {stops['end']}", med=usual - at_stop, p90=latest - at_stop),
            walk(PLACES[destination], stops["walk_from_end"]),
        ]
        routes.append(score(name=f"Bus {bus}", bus=[1, 5], times=times, legs=legs))

    walking_leg = Leg(label=f"Walk to {PLACES[destination]}", **WALK)
    routes.append(score(name="Walk", bus=None, times=[], legs=[walking_leg]))
    return routes


# Gives every route for a trip, sorted so the one with the earliest latest arrival comes first (ties go to the earlier usual arrival).
# Called by chat_reply() in chat.py; gets the routes from trip_routes(), which gives none for a trip we don't cover.
def ranked_routes(origin: str, destination: str, leave: int) -> list[Route]:
    routes = trip_routes(origin, destination, leave)
    return sorted(routes, key=lambda route: (route.p90, route.med))
