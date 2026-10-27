# Builds the route options for a trip
# Scores how reliable each one is
import json
import os
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from math import sqrt
from zoneinfo import ZoneInfo

from .schemas import Leg, Route
from .stops_table import STOPS_TABLE

BOSTON = ZoneInfo("America/New_York")
PLACES = {"SEC": "Science and Engineering Complex", "Widener": "Widener Library"}

# Approximate map line, SEC -> Widener
PATH = [[42.3634, -71.1255], [42.3651, -71.1264], [42.3683, -71.1238], [42.3699, -71.1219],
        [42.3718, -71.1197], [42.3730, -71.1190], [42.3734, -71.1167]]

# Ciro's model: its name on the Docker network, or the MODEL_URL setting when given (Cloud Run)
MODEL_URL = os.environ.get("MODEL_URL", "http://model:8001/predict")

BUSES = ["66", "86"]

# Walking the whole way, an estimate in minutes
WALK = {"med": 31, "p90": 33}


# Turns a clock time like "14:24" into minutes after midnight
# Lets us add and compare times
# Times before 3:00 count as late that night (1:30 is 25:30), the way the MBTA schedules them
def to_minute(hhmm: str) -> int:
    minute = int(hhmm[:2]) * 60 + int(hhmm[3:5])
    return minute + 24 * 60 if minute < 3 * 60 else minute


# Turns minutes after midnight back into a clock time like "14:24"
# The format the page and the model use
def hhmm(minute: int) -> str:
    return f"{minute // 60 % 24:02d}:{minute % 60:02d}"


# Gives the date of the coming Monday, or today if it is Monday
# All schedules and predictions use that day for now
def monday() -> str:
    today = datetime.now(BOSTON).date()
    return str(today + timedelta(days=-today.weekday() % 7))


# Asks the MBTA for the next 3 scheduled buses from a stop after a given time
# Uses the Monday timetable, where times after midnight are written 24:00 and up
# Gives back nothing if no more buses leave that night
def departures(stop_id: str, route: str, after: int) -> list[int]:
    query = urllib.parse.urlencode({
        "filter[stop]": stop_id, "filter[route]": route, "filter[date]": monday(),
        "filter[min_time]": f"{after // 60:02d}:{after % 60:02d}", "sort": "departure_time", "page[limit]": 3})
    with urllib.request.urlopen(f"https://api-v3.mbta.com/schedules?{query}", timeout=5) as response:
        schedule = json.load(response)["data"]
    # a bus that ends its trip at this stop has no departure time
    return [to_minute(s["attributes"]["departure_time"][11:16]) for s in schedule if s["attributes"]["departure_time"]]


# Asks Ciro's model when a scheduled bus will really reach the stop where you get off
# Gives back the usual and latest arrival, in minutes after midnight
# A bus after midnight is sent with Tuesday's date
def bus_arrival(route: str, start_id: str, stop_id: str, scheduled: int) -> tuple[int, int]:
    day = date.fromisoformat(monday()) + timedelta(days=scheduled // (24 * 60))
    trip = {"route": route, "start_id": start_id, "stop_id": stop_id,
            "scheduled": f"{day}T{hhmm(scheduled)}"}
    request = urllib.request.Request(MODEL_URL, json.dumps(trip).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        arrival = json.load(response)[0]["arrival"]
    return to_minute(arrival["predicted"][11:16]), to_minute(arrival["range"][1][11:16])


# Makes one walking leg
# The latest time is the usual time plus 1 minute
def walk(to: str, minutes: int) -> Leg:
    return Leg(label=f"Walk to {to}", med=minutes, p90=minutes + 1)


# Adds up the legs' usual times, and combines their spreads into a latest time
# Rates the route High, Medium or Low by the gap between the two, and gives back the finished route
def score(name: str, bus: list[int] | None, times: list[str], legs: list[Leg]) -> Route:
    med = sum(leg.med for leg in legs)
    p90 = round(med + sqrt(sum((leg.p90 - leg.med) ** 2 for leg in legs)))
    level = "High" if p90 - med <= 3 else "Medium" if p90 - med <= 7 else "Low"
    return Route(name=name, bus=bus, departures=times, legs=legs, med=med, p90=p90, level=level)


# Builds one bus route: walk to the stop, ride, walk to the destination
# The ride runs from reaching the stop to Ciro's predicted arrival, so the wait is included
def bus_route(bus: str, stops: dict, destination: str, at_stop: int, times: list[int],
              usual: int, latest: int) -> Route:
    return score(f"Bus {bus}", [1, 5], [hhmm(t) for t in times], [
        walk(stops["start"], stops["walk_to_start"]),
        Leg(label=f"Bus {bus} to {stops['end']}", med=usual - at_stop, p90=latest - at_stop),
        walk(PLACES[destination], stops["walk_from_end"])])


# Builds one route per bus in BUSES that still runs that night, plus walking the whole way
# Each bus uses the next scheduled departure and Ciro's predicted arrival for it
# Gives back nothing if we don't cover the trip
def trip_routes(origin: str, destination: str, leave: int) -> list[Route]:
    stops = STOPS_TABLE.get((origin, destination))
    if not stops:
        return []
    at_stop = leave + stops["walk_to_start"]
    routes = []
    for bus in BUSES:
        times = departures(stops["start_id"], bus, at_stop)
        if not times:
            continue
        usual, latest = bus_arrival(bus, stops["start_id"], stops["end_id"], times[0])
        routes.append(bus_route(bus, stops, destination, at_stop, times, usual, latest))
    routes.append(score("Walk", None, [], [Leg(label=f"Walk to {PLACES[destination]}", **WALK)]))
    return routes


# Puts the route with the earliest latest arrival first
def ranked_routes(origin: str, destination: str, leave: int) -> list[Route]:
    return sorted(trip_routes(origin, destination, leave), key=lambda r: (r.p90, r.med))
