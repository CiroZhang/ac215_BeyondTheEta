# Builds the route options for a trip
# Scores how reliable each one is
import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from math import sqrt
from zoneinfo import ZoneInfo

from .stops_table import STOPS_TABLE, WALK_STREETS

BOSTON = ZoneInfo("America/New_York")
Z90 = 1.2816  # 90th percentile of a normal distribution
PLACES = {"SEC": "Science and Engineering Complex", "Widener": "Widener Library"}

# Approximate map line, SEC -> Widener
PATH = [[42.3634, -71.1255], [42.3651, -71.1264], [42.3683, -71.1238], [42.3699, -71.1219],
        [42.3718, -71.1197], [42.3730, -71.1190], [42.3734, -71.1167]]

# Sample numbers (minutes) until Ciro's model is connected
BUSES = {"66": {"google": 17, "trips": 1240, "med": 11, "p90": 24},
         "86": {"google": 20, "trips": 980, "med": 12, "p90": 17}}
WALK = {"google": 31, "med": 31, "p90": 33}


# Turns a clock time like "14:24" into minutes after midnight
# Lets us add and compare times
def to_minute(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


# Turns minutes after midnight back into a clock time like "14:24"
# The format the page and the model use
def hhmm(minute: int) -> str:
    return f"{minute // 60 % 24:02d}:{minute % 60:02d}"


# Gives the map line for the trip
# Flips it when the trip starts at Widener
def trip_path(origin: str) -> list[list[float]]:
    return PATH if origin == "SEC" else PATH[::-1]


# Asks the MBTA for the next 3 scheduled buses from a stop after a given time
# Uses the Monday timetable
def departures(stop_id: str, route: str, after: int) -> list[int]:
    today = datetime.now(BOSTON).date()
    monday = today + timedelta(days=-today.weekday() % 7)
    query = urllib.parse.urlencode({
        "filter[stop]": stop_id, "filter[route]": route, "filter[date]": monday,
        "filter[min_time]": hhmm(after), "sort": "departure_time", "page[limit]": 3})
    with urllib.request.urlopen(f"https://api-v3.mbta.com/schedules?{query}", timeout=5) as response:
        schedule = json.load(response)["data"]
    return [to_minute(s["attributes"]["departure_time"][11:16]) for s in schedule]


# Makes one walking leg
# The latest time is the usual time plus 1 minute
def walk(to: str, minutes: int) -> dict:
    return {"label": f"Walk to {to}", "med": minutes, "p90": minutes + 1}


# Builds one route per bus in the stops table, plus walking the whole way
# Each bus uses the next scheduled departure, so the wait is included
# Gives back nothing if we don't cover the trip
def trip_routes(origin: str, destination: str, leave: int) -> list[dict]:
    routes = []
    for (start, end, bus), stops in STOPS_TABLE.items():
        if (start, end) != (origin, destination):
            continue
        at_stop = leave + stops["walk_to_start"]
        times = departures(stops["start_id"], bus, at_stop)
        if not times:
            continue
        wait = times[0] - at_stop
        info = BUSES[bus]
        routes.append({"name": f"Bus {bus}", "bus": [1, 5], "google": info["google"],
                       "trips": info["trips"], "departures": [hhmm(t) for t in times],
                       "street_names": stops["street_names"], "legs": [
            walk(stops["start"], stops["walk_to_start"]),
            {"label": f"Bus {bus} to {stops['end']}", "med": wait + info["med"],
             "p90": wait + info["p90"], "route": bus, "start_id": stops["start_id"],
             "end_id": stops["end_id"], "scheduled_time": hhmm(times[0])},
            walk(PLACES[destination], stops["walk_from_end"])]})
    if routes:
        routes.append({"name": "Walk", "bus": None, "google": WALK["google"], "trips": None,
                       "departures": [], "street_names": WALK_STREETS, "legs": [
            {"label": f"Walk to {PLACES[destination]}", "med": WALK["med"], "p90": WALK["p90"]}]})
    return routes


# Adds up the legs into a usual and a latest trip time
# Rates the route High, Medium or Low by the gap between the two
def score(route: dict) -> dict:
    med = sum(leg["med"] for leg in route["legs"])
    sd = sqrt(sum(((leg["p90"] - leg["med"]) / Z90) ** 2 for leg in route["legs"]))
    p90 = round(med + Z90 * sd)
    level = "High" if p90 - med <= 3 else "Medium" if p90 - med <= 7 else "Low"
    return {**route, "med": med, "p90": p90, "level": level}


# Scores every route for the trip
# Puts the one you can count on most first
def ranked_routes(origin: str, destination: str, leave: int) -> list[dict]:
    routes = [score(r) for r in trip_routes(origin, destination, leave)]
    return sorted(routes, key=lambda r: (r["p90"], r["med"]))
