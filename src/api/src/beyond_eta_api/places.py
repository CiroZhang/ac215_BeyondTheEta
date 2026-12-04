# Looks up the places a rider names in our list and finds the bus trips the model can predict between them.
# plan_trip() in chat.py calls find_place() for the start and the destination, then bus_options(); reliability.py times each option.
import json
import os
import threading
import urllib.parse
import urllib.request
from math import cos, hypot, radians
from time import monotonic, sleep
from typing import NamedTuple

from .schemas import Place
from .stops_table import PLACES, RIDES, SHAPES, STOPS, WALKS

MAX_WALK_M = 900  # the farthest straight-line walk to or from a stop that still counts
DETOUR = 1.3  # streets make a walk about 1.3 times as long as the straight line
WALK_M_PER_MIN = 80  # a normal walking speed, about 4.8 km/h
ON_PATH_M = 150  # how close a street path must pass to a stop to count as going through it
TRANSFER_WALK_M = 300  # the farthest straight-line walk between two stops to change buses
MAX_TRANSFERS = 2  # how many two-bus options to time, the quickest first


# One bus that can make the trip: its route, where you get on and off, its line on the map from stop to stop, and the walks.
# bus_options() builds these; time_option() in reliability.py asks the MBTA and the model about each one.
class BusOption(NamedTuple):
    route: str
    start_id: str
    end_id: str
    line: list[list[float]]  # [latitude, longitude] points along the streets from the boarding stop to the last stop
    stops: list[str]  # the timepoint stops it passes, from the boarding stop to the last stop (for the construction search)
    walk_to_start: int  # minutes
    walk_from_end: int  # minutes
    walk_to_path: list[list[float]]  # points from the start to the boarding stop, along the streets
    walk_from_path: list[list[float]]  # points from the last stop to the destination
    direction: str = ""  # "Inbound" or "Outbound" (as in RIDES), so an alert for the other direction isn't shown

    @property
    def name(self) -> str:
        return f"Bus {self.route}"


# Two buses with one change: the first to the stop where you change (no walk at its end), a walk between the two stops
# (0 minutes at the same stop), and the second from there (no walk at its start). transfer_options() builds these.
class Transfer(NamedTuple):
    first: BusOption
    second: BusOption
    change_walk: int  # minutes
    change_path: list[list[float]]  # points from the first bus's last stop to the second bus's stop

    @property
    def name(self) -> str:
        return f"{self.first.name} → {self.second.name}"

    @property
    def stops(self) -> list[str]:
        return self.first.stops + self.second.stops

# Turns a Google encoded polyline (how the MBTA sends street paths) into [latitude, longitude] points.
# Each number is stored as the change from the previous point, in 5-bit chunks offset into printable characters.
# Used once at startup for SHAPES.
def decode_polyline(encoded: str) -> list[list[float]]:
    points, index, lat, lon = [], 0, 0, 0
    while index < len(encoded):
        change = []
        for _ in (0, 1):  # latitude, then longitude
            shift = result = 0
            while True:
                chunk = ord(encoded[index]) - 63
                index += 1
                result |= (chunk & 0x1F) << shift
                shift += 5
                if chunk < 0x20:  # the last chunk of this number
                    break
            change.append(~(result >> 1) if result & 1 else result >> 1)
        lat, lon = lat + change[0], lon + change[1]
        points.append([lat / 1e5, lon / 1e5])
    return points


# Every route's street paths as points, decoded once when the api starts.
STREET_PATHS = {route: [decode_polyline(encoded) for encoded in shapes] for route, shapes in SHAPES.items()}


# Gives a place from our list (PLACES in stops_table.py) with its coordinates, or None for "other" (a place we don't cover).
# plan_trip() calls it for the start and the destination that Gemini picked.
def find_place(name: str) -> Place | None:
    if name not in PLACES:
        return None
    lat, lon = PLACES[name]
    return Place(name=name, lat=lat, lon=lon)


# The OpenStreetMap address search (Nominatim: free, no key; at most one request a second, with a name for our app),
# limited to Greater Boston. A place it finds counts only if one of our stops is within NEAR_STOP_M.
GEOCODER_URL = os.environ.get("GEOCODER_URL", "https://nominatim.openstreetmap.org/search")
GEOCODER_AREA = "-71.30,42.45,-70.95,42.25"  # west, north, east, south
GEOCODER_GAP_S = 1.1
NEAR_STOP_M = 1500
places_found: dict[str, Place | None] = {}  # what each search gave, so the same place is never searched twice
geocoder_lock, geocoder_last = threading.Lock(), [float("-inf")]


# What it does: Looks up a place that isn't in our list (a dorm, a building, a street address) by what the user wrote,
#   with the OpenStreetMap address search in Greater Boston, and gives it back as a Place if one of our stops is close.
# In the project: plan_trip() in chat.py calls it when Gemini marks a start or destination "other"; bus_options() and
#   the walks then work from its coordinates like any listed place. Not found, too far from our buses, or the search
#   down: None, and the reply says the place isn't covered.
def search_place(text: str) -> Place | None:
    from .reliability import log_event  # here, not at the top: reliability.py imports this module
    key = " ".join(text.lower().split())
    if key in places_found:
        return places_found[key]
    query = urllib.parse.urlencode({"q": text, "format": "jsonv2", "limit": 1, "countrycodes": "us",
                                    "viewbox": GEOCODER_AREA, "bounded": 1})
    request = urllib.request.Request(f"{GEOCODER_URL}?{query}", headers={"User-Agent": "beyond-eta-api/0.1"})
    try:
        with geocoder_lock:  # one request at a time, at least GEOCODER_GAP_S apart
            wait = geocoder_last[0] + GEOCODER_GAP_S - monotonic()
            if wait > 0:
                sleep(wait)
            geocoder_last[0] = monotonic()
            with urllib.request.urlopen(request, timeout=4) as response:
                found = json.load(response)
    except (OSError, ValueError) as err:  # not remembered, so the next question tries again
        log_event("WARNING", "geocoder_failed", place=text, error=err)
        return None
    place = None
    if found:
        lat, lon = float(found[0]["lat"]), float(found[0]["lon"])
        nearest = min(meters((lat, lon), (s_lat, s_lon)) for _, s_lat, s_lon in STOPS.values())
        if nearest <= NEAR_STOP_M:
            place = Place(name=text.strip(), lat=lat, lon=lon)
        log_event("INFO", "place_searched", place=text, found=found[0].get("display_name", "")[:120],
                  nearest_stop_m=round(nearest), covered=place is not None)
    else:
        log_event("INFO", "place_searched", place=text, found=None)
    places_found[key] = place
    return place


# Gives the straight-line distance in metres between two (latitude, longitude) points, accurate enough over a few km.
# bus_options() uses it to find nearby stops, and plan_trip() for walking the whole way.
def meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    north = (a[0] - b[0]) * 111_320
    east = (a[1] - b[1]) * 111_320 * cos(radians(a[0]))
    return hypot(north, east)


# Gives the seconds and the path (place first) for walking between a place and a stop, along the streets (WALKS), or the
# straight-line estimate and a straight line when the pair isn't saved. make_option() uses it for both walks, reversing
# the path for the last; with path=False it skips decoding the path, for comparing many stops.
def place_walk(place: Place, stop_id: str, path: bool = True) -> tuple[int, list[list[float]]]:
    here, stop = [place.lat, place.lon], list(STOPS[stop_id][1:])
    saved = WALKS.get((place.name, stop_id))
    if saved is None:
        return walk_minutes(meters(here, stop)) * 60, [here, stop]
    seconds, encoded = saved
    return seconds, [here, *decode_polyline(encoded), stop] if path else []


# Walking seconds from a place to each stop within MAX_WALK_M (straight line) of it: the only stops it boards or leaves at.
# bus_options() and transfer_options() compare trips with these.
def walks_near(place: Place) -> dict[str, int]:
    return {stop: place_walk(place, stop, path=False)[0] for stop in STOPS
            if meters((place.lat, place.lon), STOPS[stop][1:]) <= MAX_WALK_M}


# Turns a straight-line distance into walking minutes: the distance times DETOUR, at WALK_M_PER_MIN, at least 1 minute.
# Used for the walks to and from the bus and for walking the whole way.
def walk_minutes(distance: float) -> int:
    return max(1, round(distance * DETOUR / WALK_M_PER_MIN))


# Cuts the part of a route's street path between two stops: from the path's point nearest the boarding stop to its point
# nearest the last stop. Uses the path (direction or variant) that passes both stops, in that order, most closely;
# gives None if none passes within ON_PATH_M of both. Called by bus_options().
def street_line(route: str, start_id: str, end_id: str) -> list[list[float]] | None:
    start, end = STOPS[start_id][1:], STOPS[end_id][1:]
    best = None
    for path in STREET_PATHS.get(route, []):
        near_start = min(range(len(path)), key=lambda i: meters(path[i], start))
        near_end = min(range(len(path)), key=lambda i: meters(path[i], end))
        off_start, off_end = meters(path[near_start], start), meters(path[near_end], end)
        if near_start < near_end and max(off_start, off_end) <= ON_PATH_M and (best is None or off_start + off_end < best[0]):
            best = (off_start + off_end, path[near_start:near_end + 1])
    return best[1] if best else None


# Builds one bus option from a trip the model knows: the timepoints it passes (from RIDES, ordered by their usual ride
# minutes), its line along the streets (or joining those timepoints), and the walks from the start and to the destination
# (none at an end given as None, where the bus meets another bus). Used by bus_options() and transfer_options().
def make_option(route: str, direction: str, start: str, end: str, origin: Place | None,
                destination: Place | None) -> BusOption:
    rides = RIDES[(route, direction)]
    via = sorted((stop for stop in STOPS if (start, stop) in rides and (stop, end) in rides),
                 key=lambda stop: rides[(start, stop)])
    stops = [start, *via, end]
    line = street_line(route, start, end) or [list(STOPS[stop][1:]) for stop in stops]
    to_seconds, to_path = place_walk(origin, start) if origin else (0, [])
    from_seconds, from_path = place_walk(destination, end) if destination else (0, [])
    return BusOption(route, start, end, line, stops, max(1, round(to_seconds / 60)) if origin else 0,
                     max(1, round(from_seconds / 60)) if destination else 0, to_path, from_path[::-1], direction)


# For each route, picks the trip the model knows with the least walking (along the streets): a boarding stop near the
# start and a stop near the destination, each within MAX_WALK_M. Gives one option per route that serves both places.
# Called by plan_leg() in chat.py.
def bus_options(origin: Place, destination: Place) -> list[BusOption]:
    to_start, from_end = walks_near(origin), walks_near(destination)
    best = {}
    for (route, direction), rides in RIDES.items():
        for start, end in rides:
            if start not in to_start or end not in from_end:
                continue
            walking = to_start[start] + from_end[end]
            if route not in best or walking < best[route][0]:
                best[route] = (walking, direction, start, end)
    return [make_option(route, direction, start, end, origin, destination)
            for route, (_, direction, start, end) in sorted(best.items(), key=lambda item: int(item[0]))]


# Finds two-bus trips with one change, for places no single bus connects: a first bus from near the start to a stop, then
# a different route from that stop (or one within TRANSFER_WALK_M) to near the destination. For each pair of routes it
# keeps the quickest by usual minutes (walks, rides from RIDES, the change walk), then the MAX_TRANSFERS quickest overall.
# Called by plan_leg() in chat.py when bus_options() finds nothing.
def transfer_options(origin: Place, destination: Place) -> list[Transfer]:
    to_start, from_end = walks_near(origin), walks_near(destination)
    firsts = [(route, direction, start, end, minutes) for (route, direction), rides in RIDES.items()
              for (start, end), minutes in rides.items() if start in to_start]
    seconds = [(route, direction, start, end, minutes) for (route, direction), rides in RIDES.items()
               for (start, end), minutes in rides.items() if end in from_end]
    best = {}
    for route1, direction1, start, change_from, ride1 in firsts:
        for route2, direction2, change_to, end, ride2 in seconds:
            gap = meters(STOPS[change_from][1:], STOPS[change_to][1:])
            if route2 == route1 or gap > TRANSFER_WALK_M:
                continue
            change = walk_minutes(gap) if gap > 30 else 0
            minutes = (to_start[start] + from_end[end]) / 60 + ride1 + change + ride2
            if (route1, route2) not in best or minutes < best[(route1, route2)][0]:
                best[(route1, route2)] = (minutes, (route1, direction1, start, change_from), (route2, direction2, change_to, end), change)

    transfers = []
    for _, first, second, change in sorted(best.values(), key=lambda found: found[0])[:MAX_TRANSFERS]:
        change_path = [list(STOPS[first[3]][1:]), list(STOPS[second[2]][1:])] if change else []
        transfers.append(Transfer(make_option(*first, origin, None), make_option(*second, None, destination), change, change_path))
    return transfers
