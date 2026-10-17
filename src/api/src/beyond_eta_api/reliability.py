"""Route options and their reliability.

Bus departures come from the MBTA schedule (Monday's, for now). Ride times are sample numbers
until Ciro's model produces real ones: usual (median) and latest (90th percentile) minutes.
Bus legs carry the model's input fields (route, start_id, end_id, scheduled_time).
"""
import json
import logging
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from math import sqrt
from zoneinfo import ZoneInfo

from .stops_table import STOPS_TABLE, WALK_STREETS

log = logging.getLogger(__name__)
MBTA_SCHEDULES = "https://api-v3.mbta.com/schedules"
BOSTON = ZoneInfo("America/New_York")

Z90 = 1.2816  # standard normal 90th percentile

PLACES = {"SEC": "Science and Engineering Complex", "Widener": "Widener Library"}

# Approximate SEC -> Widener path as (lat, lon); real geometry will come from the routing source
PATH = [[42.3634, -71.1255], [42.3651, -71.1264], [42.3683, -71.1238], [42.3699, -71.1219],
        [42.3718, -71.1197], [42.3730, -71.1190], [42.3734, -71.1167]]

# Per bus: Google's estimate, past trips, and sample ride times (minutes)
BUSES = {"66": {"google": 17, "trips": 1240, "med": 11, "p90": 24},
         "86": {"google": 20, "trips": 980, "med": 12, "p90": 17}}
WALK = {"google": 31, "med": 31, "p90": 33}


def trip_path(origin: str) -> list[list[float]]:
    return PATH if origin == "SEC" else PATH[::-1]


def hhmm(minute: int) -> str:
    return f"{minute // 60 % 24:02d}:{minute % 60:02d}"


def next_monday() -> date:
    today = datetime.now(BOSTON).date()
    return today + timedelta(days=-today.weekday() % 7)


def departures(stop_id: str, route: str, after: int, n: int = 3) -> list[int]:
    """The next n scheduled departures (minutes after midnight) of the route from the stop, on Monday."""
    query = urllib.parse.urlencode({
        "filter[stop]": stop_id, "filter[route]": route, "filter[date]": next_monday(),
        "filter[min_time]": hhmm(after), "sort": "departure_time", "page[limit]": n})
    try:
        with urllib.request.urlopen(f"{MBTA_SCHEDULES}?{query}", timeout=5) as response:
            schedule = json.load(response)["data"]
    except OSError as err:
        log.warning("MBTA schedule call failed: %s", err)
        return []
    times = [s["attributes"]["departure_time"] for s in schedule]
    return [int(t[11:13]) * 60 + int(t[14:16]) for t in times if t]


def walk(to: str, minutes: int) -> dict:
    return {"label": f"Walk to {to}", "med": minutes, "p90": minutes + 1}


def trip_routes(origin: str, destination: str, leave: int) -> list[dict]:
    """The route options for a trip leaving at minute `leave`, built from the stops table.

    Empty if the trip isn't covered. A bus with no departure within the hour (or no MBTA answer) is left out.
    """
    if not any(key[:2] == (origin, destination) for key in STOPS_TABLE):
        return []
    routes = []
    for bus, info in BUSES.items():
        stops = STOPS_TABLE.get((origin, destination, bus))
        at_stop = leave + stops["walk_to_start"] if stops else 0
        times = departures(stops["start_id"], bus, at_stop) if stops else []
        if not times or times[0] - at_stop > 60:  # no bus within the hour
            continue
        wait = times[0] - at_stop
        routes.append({"name": f"Bus {bus}", "bus": [1, 5], "google": info["google"],
                       "trips": info["trips"], "departures": [hhmm(t) for t in times],
                       "street_names": stops["street_names"], "legs": [
            walk(stops["start"], stops["walk_to_start"]),
            {"label": f"Bus {bus} to {stops['end']}", "med": wait + info["med"],
             "p90": wait + info["p90"], "route": bus, "start_id": stops["start_id"],
             "end_id": stops["end_id"], "scheduled_time": hhmm(times[0])},
            walk(PLACES[destination], stops["walk_from_end"])]})
    routes.append({"name": "Walk", "bus": None, "google": WALK["google"], "departures": [],
                   "trips": None, "street_names": WALK_STREETS, "legs": [
        {"label": f"Walk to {PLACES[destination]}", "med": WALK["med"], "p90": WALK["p90"]}]})
    return routes


def score(route: dict) -> dict:
    """Usual (median) and latest (90th percentile) trip time, treating legs as independent."""
    med = sum(leg["med"] for leg in route["legs"])
    sd = sqrt(sum(((leg["p90"] - leg["med"]) / Z90) ** 2 for leg in route["legs"]))
    p90 = round(med + Z90 * sd)
    spread = p90 - med
    level = "High" if spread <= 3 else "Medium" if spread <= 7 else "Low"
    return {**route, "med": med, "p90": p90, "level": level}


def ranked_routes(origin: str, destination: str, leave: int) -> list[dict]:
    """All route options for the trip, the one you can count on most (earliest latest arrival) first.

    origin and destination are keys of PLACES; only SEC <-> Widener has routes so far.
    """
    routes = [score(r) for r in trip_routes(origin, destination, leave)]
    return sorted(routes, key=lambda r: (r["p90"], r["med"]))
