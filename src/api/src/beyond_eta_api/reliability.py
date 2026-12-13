# Builds every route option for a trip and works out how reliable each one is.
# chat_reply() calls ranked_routes(); this file asks the MBTA for schedules and Ciro's model for arrivals.
import json
import os
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from math import sqrt
from time import sleep
from zoneinfo import ZoneInfo

from .places import BusOption, Transfer, decode_polyline, meters, walk_minutes
from .schemas import Leg, Place, Route
from .stops_table import STOPS

BOSTON = ZoneInfo("America/New_York")

# The address of Ciro's model: its name on the Docker network, unless the MODEL_URL setting gives another (on Cloud Run).
# bus_arrival() sends its prediction requests here.
MODEL_URL = os.environ.get("MODEL_URL", "http://model:8001/predict")

# Errors that mean a call to the MBTA or the model failed: no connection, a timeout, an HTTP error, or an answer
# without the fields we read. trip_routes() catches these and falls back instead of failing the whole chat.
FAILED = (OSError, ValueError, KeyError, IndexError, TypeError)

# Walking the whole way is offered only up to this many minutes.
MAX_WALK_MIN = 60

# The OpenStreetMap walking router (fair use, no key) for walking the whole way, and how this api names itself to it.
WALK_ROUTER_URL = os.environ.get("WALK_ROUTER_URL", "https://routing.openstreetmap.de/routed-foot/route/v1/foot")
USER_AGENT = "beyond-eta-api/0.1"
walks_found = {}  # (place, place) -> (minutes, path); places don't move, so each walk is asked for once

# How long to wait for the model. A sleeping model takes about 30 s to start on Cloud Run, so the first try may time
# out, and fetch_json()'s second try reaches the model once it is up.
MODEL_TIMEOUT_S = 30

# Optional MBTA V3 key, from the environment only (on Cloud Run: from Secret Manager). Without one the MBTA allows 20
# requests a minute; with one, 1,000.
MBTA_KEY = os.environ.get("MBTA_API_KEY", "")

# The MBTA V3 API's address. Only the integration tests (tests/integration/) set MBTA_URL, to a stand-in MBTA.
MBTA_URL = os.environ.get("MBTA_URL", "https://api-v3.mbta.com")


# What it does: Gives an MBTA request with our key attached when one is set, else the plain URL.
# In the project: departures() and timetable_arrival() send their MBTA schedule lookups through it.
def mbta_request(url: str) -> str | urllib.request.Request:
    return urllib.request.Request(url, headers={"x-api-key": MBTA_KEY}) if MBTA_KEY else url

# How many bus options are timed at once (each needs an MBTA call and a model call). The tests set it to 1.
PARALLEL = 4


# Turns a clock time like "14:24" into minutes after midnight (864); times before 3:00 count as late that night (01:30 becomes 1530).
# chat_reply() uses it for the leave time and route_reply_facts() for the next bus; MBTA and model timestamps go through service_minutes().
def to_minute(clock: str) -> int:
    minute = int(clock[:2]) * 60 + int(clock[3:5])
    if minute < 3 * 60:
        minute += 24 * 60
    return minute


# Turns a full MBTA or model timestamp into minutes since midnight of the service day, keeping the date (the next day's 03:02 is 1622).
# departures() and bus_arrival() call it with the date service_day() chose.
def service_minutes(timestamp: str, service_day: date) -> int:
    midnight = datetime.combine(service_day, time.min, tzinfo=BOSTON)
    event_time = datetime.fromisoformat(timestamp)
    elapsed = event_time - midnight
    return int(elapsed.total_seconds() // 60)


# Turns minutes after midnight back into a 24-hour clock time like "14:24", wrapping late-night minutes (25:30 becomes "01:30").
# Used for the departure times sent to the page and the scheduled time sent to Ciro's model.
def hhmm(minute: int) -> str:
    return f"{minute // 60 % 24:02d}:{minute % 60:02d}"


# Gives today's date in Boston. construction_notices() in rag.py uses it to keep recent reports and ChatLimit in
# ratelimit.py to start the daily count again at midnight; the tests replace it.
def today() -> date:
    return datetime.now(BOSTON).date()


# Gives the MBTA service date for a leave time, and "today" or "tomorrow" for the reply. Buses until 3 AM belong to
# the day before, and a time over 30 minutes ago means the next day. chat_reply() calls it once per message.
def service_day(leave: int) -> tuple[date, str]:
    now = datetime.now(BOSTON)
    day = now.date()
    now_minute = now.hour * 60 + now.minute
    if now_minute < 3 * 60:
        day -= timedelta(days=1)
        now_minute += 24 * 60
    if leave < now_minute - 30:
        day += timedelta(days=1)

    # The leave time's own date: 1:30 AM on Monday's service day is Tuesday.
    leave_date = day + timedelta(days=leave // (24 * 60))
    return day, "today" if leave_date == now.date() else "tomorrow"


# Writes one log line as JSON, which Cloud Logging stores as searchable fields (severity, event and the rest); an error
# given as a field is written as its type and message. Used for every chat (chat.py) and for every retried or failed
# call to Gemini, the MBTA, the model, rag and the walking router.
def log_event(severity: str, event: str, **fields) -> None:
    fields = {key: f"{type(value).__name__}: {value}" if isinstance(value, Exception) else value
              for key, value in fields.items()}
    print(json.dumps({"severity": severity, "event": event, **fields}), flush=True)


# Sends one request (a URL, or a Request with a body) and reads its JSON answer, trying once more after 1 second.
# departures(), bus_arrival() and timetable_arrival() use it; a second failure goes up to trip_routes().
def fetch_json(request: str | urllib.request.Request, timeout: float):
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except (OSError, ValueError) as err:
        # Without the query, which is long and the same as in the request's own log.
        url = getattr(request, "full_url", request).split("?")[0]
        log_event("WARNING", "retry", url=url, error=err)
        sleep(1)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


# Asks the MBTA for the next 3 buses on a route that leave a stop after a given time, using that day's timetable.
# Called by trip_routes(); gives each bus's time and MBTA trip ID, and an empty list means no more buses that night.
def departures(stop_id: str, route: str, after: int, service_day: date) -> list[tuple[int, str]]:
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
    schedule = fetch_json(mbta_request(f"{MBTA_URL}/schedules?{query}"), timeout=5)["data"]

    buses = []
    for bus in schedule:
        departure_time = bus["attributes"]["departure_time"]
        # A bus that ends its trip at this stop has no departure time.
        if departure_time is not None:
            buses.append((service_minutes(departure_time, service_day), bus["relationships"]["trip"]["data"]["id"]))
    return buses


# Asks Ciro's model when a scheduled bus will actually reach the stop where you get off, as a usual and a latest time.
# Called by trip_routes() with the next bus from departures(); a bus after midnight is sent with the next day's date.
def bus_arrival(route: str, start_id: str, stop_id: str, scheduled: int, service_day: date) -> tuple[int, int]:
    day = service_day + timedelta(days=scheduled // (24 * 60))
    trip = {"route": route, "start_id": start_id, "stop_id": stop_id, "scheduled": f"{day}T{hhmm(scheduled)}"}
    request = urllib.request.Request(MODEL_URL, data=json.dumps(trip).encode(), headers={"Content-Type": "application/json"})
    arrival = fetch_json(request, timeout=MODEL_TIMEOUT_S)[0]["arrival"]
    usual = service_minutes(arrival["predicted"], service_day)
    latest = service_minutes(arrival["range"][1], service_day)
    return usual, latest


# Asks the MBTA when one bus trip is due, by its timetable, at the stop where you get off (minutes after midnight).
# trip_routes() uses it only when Ciro's model can't be reached, so that bus still shows, without a prediction.
def timetable_arrival(trip_id: str, stop_id: str, service_day: date) -> int:
    query = urllib.parse.urlencode({"filter[trip]": trip_id, "filter[stop]": stop_id, "filter[date]": str(service_day)})
    stop_times = fetch_json(mbta_request(f"{MBTA_URL}/schedules?{query}"), timeout=5)["data"]
    return service_minutes(stop_times[0]["attributes"]["arrival_time"], service_day)


# Gives the minutes and the path for walking the whole way between two places, along the streets, from the walking
# router; remembered after the first time. If the router can't be reached (logged), the straight-line estimate and a
# straight line, not remembered, so the next chat asks again. trip_routes() calls it once per trip.
def walk_route(origin: Place, destination: Place) -> tuple[int, list[list[float]]]:
    key = (origin.name, destination.name)
    if key not in walks_found:
        start, end = [origin.lat, origin.lon], [destination.lat, destination.lon]
        url = f"{WALK_ROUTER_URL}/{origin.lon},{origin.lat};{destination.lon},{destination.lat}?overview=full&geometries=polyline"
        try:
            route = fetch_json(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=4)["routes"][0]
        except FAILED as err:
            log_event("WARNING", "walk_router_failed", error=err)
            return walk_minutes(meters(start, end)), [start, end]
        path = [start, *decode_polyline(route["geometry"]), end]
        walks_found[key] = (max(1, round(route["duration"] / 60)), path)
        walks_found[(destination.name, origin.name)] = (walks_found[key][0], path[::-1])
    return walks_found[key]


# Makes one walking leg to a place; the latest time adds 1 minute per 15 (at least 1), so 4 becomes 5 and 31 becomes 33.
# trip_routes() uses it for the walks to and from the bus stop and for walking the whole way.
def walk(to: str, minutes: int) -> Leg:
    return Leg(label=f"Walk to {to}", med=minutes, p90=minutes + max(1, round(minutes / 15)))


# Finishes a route: adds up its legs' usual minutes, combines their spreads into a latest time, and rates the gap High, Medium or Low.
# Called by trip_routes() for every route; path is its map line, bus the part of path covered by bus (None for walking),
# times are departures in minutes. A bus timed by the timetable alone (predicted=False) gets no level: nothing measured its spread.
def score(name: str, path: list[list[float]], bus: list[int] | None, times: list[int], legs: list[Leg],
          predicted: bool = True) -> Route:
    usual = sum(leg.med for leg in legs)
    squared_spreads = [(leg.p90 - leg.med) ** 2 for leg in legs]
    latest = round(usual + sqrt(sum(squared_spreads)))
    gap = latest - usual
    level = None if not predicted else "High" if gap <= 3 else "Medium" if gap <= 7 else "Low"

    return Route(
        name=name,
        path=path,
        bus=bus,
        departures=[hhmm(t) for t in times],
        legs=legs,
        med=usual,
        p90=latest,
        level=level,
    )


# Finds the next bus on an option leaving after you reach its stop, and when it reaches the stop where you get off: the
# model's usual and latest times, or, if the model fails (logged), the MBTA timetable's time for both. Gives (the
# departures, scheduled, usual, latest, predicted), or None when no more buses run that night. MBTA failures are passed on.
def next_bus(option: BusOption, at_stop: int, service_day: date) -> tuple[list[int], int, int, int, bool] | None:
    buses = departures(option.start_id, option.route, at_stop, service_day)
    if not buses:
        return None
    scheduled, trip_id = buses[0]
    times = [minute for minute, _ in buses]
    try:
        usual, latest = bus_arrival(option.route, option.start_id, option.end_id, scheduled, service_day)
        return times, scheduled, usual, latest, True
    except FAILED as err:
        log_event("ERROR", "model_failed", bus=option.name, error=err)
        on_timetable = timetable_arrival(trip_id, option.end_id, service_day)
        return times, scheduled, on_timetable, on_timetable, False


# The steps for riding one bus: the wait at the stop (by the timetable, so it has no spread; left out when the bus is due
# as you reach the stop, unless a note must be shown) and the ride, which carries the model's spread.
def bus_steps(option: BusOption, at_stop: int, scheduled: int, usual: int, latest: int, wait_note: str = "") -> list[Leg]:
    steps = []
    if scheduled > at_stop or wait_note:
        steps.append(Leg(label=f"Wait for {option.name}{wait_note}", med=scheduled - at_stop, p90=scheduled - at_stop))
    end_name = STOPS[option.end_id][0]
    steps.append(Leg(label=f"{option.name} to {end_name}", med=usual - scheduled, p90=latest - scheduled))
    return steps


# Times one bus option and builds its route: the walk, the wait and the ride, the walk to the destination, and its map line.
# Gives None when no more buses run that night. Called by trip_routes(), which handles an MBTA failure.
def time_option(option: BusOption, destination: Place, leave: int, service_day: date) -> Route | None:
    at_stop = leave + option.walk_to_start
    found = next_bus(option, at_stop, service_day)
    if found is None:
        return None
    times, scheduled, usual, latest, predicted = found

    legs = [walk(STOPS[option.start_id][0], option.walk_to_start),
            *bus_steps(option, at_stop, scheduled, usual, latest),
            walk(destination.name, option.walk_from_end)]
    # The map line: the walk to the stop, the bus along the streets, the walk to the destination; bus marks the bus part.
    path = [*option.walk_to_path, *option.line, *option.walk_from_path]
    bus = [[len(option.walk_to_path), len(option.walk_to_path) + len(option.line) - 1]]
    return score(option.name, path, bus, times, legs, predicted)


# Times a two-bus trip: the first bus as in time_option(), then the next second bus leaving after the first usually
# arrives plus the walk between stops. If the first bus's latest arrival would miss that second bus, the connection is
# tight: the wait step says so and the route is rated Low. Gives None when either bus has no more trips that night.
def time_transfer(transfer: Transfer, destination: Place, leave: int, service_day: date) -> Route | None:
    first, second = transfer.first, transfer.second
    at_stop = leave + first.walk_to_start
    found1 = next_bus(first, at_stop, service_day)
    if found1 is None:
        return None
    times, scheduled1, usual1, latest1, predicted1 = found1
    at_change = usual1 + transfer.change_walk
    found2 = next_bus(second, at_change, service_day)
    if found2 is None:
        return None
    _, scheduled2, usual2, latest2, predicted2 = found2

    tight = latest1 + transfer.change_walk > scheduled2
    legs = [walk(STOPS[first.start_id][0], first.walk_to_start), *bus_steps(first, at_stop, scheduled1, usual1, latest1)]
    if transfer.change_walk:
        legs.append(walk(STOPS[second.start_id][0], transfer.change_walk))
    note = f" (a late {first.name} can miss it)" if tight else ""
    legs += [*bus_steps(second, at_change, scheduled2, usual2, latest2, note), walk(destination.name, second.walk_from_end)]
    # The map line: walk, first bus, the walk between stops, second bus, walk; bus marks the two bus parts.
    path = [*first.walk_to_path, *first.line, *transfer.change_path, *second.line, *second.walk_from_path]
    first_bus = len(first.walk_to_path)
    second_bus = first_bus + len(first.line) + len(transfer.change_path)
    bus = [[first_bus, first_bus + len(first.line) - 1], [second_bus, second_bus + len(second.line) - 1]]
    route = score(transfer.name, path, bus, times, legs, predicted1 and predicted2)
    if tight and route.level:
        route.level = "Low"
    return route


# Builds a route for each bus option (one bus, or two with a change) that still runs that night, plus walking the whole
# way (walk_route()) if it takes at most an hour. Called by ranked_routes(); time_option() and time_transfer() time the
# buses, several options at once, while walk_route() asks for the walk. An option whose MBTA call fails is unavailable
# (logged); one with no more buses that night is finished. Gives the routes, the unavailable options, and the finished ones.
def trip_routes(origin: Place, destination: Place, options: list[BusOption | Transfer], leave: int,
                service_day: date) -> tuple[list[Route], list[str], list[str]]:
    def time_any(option: BusOption | Transfer) -> Route | str:
        timer = time_transfer if isinstance(option, Transfer) else time_option
        try:
            return timer(option, destination, leave, service_day) or "finished"
        except FAILED as err:
            log_event("ERROR", "mbta_failed", bus=option.name, error=err)
            return "unavailable"

    routes, unavailable, finished = [], [], []
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        timed = pool.map(time_any, options)
        whole_walk = pool.submit(walk_route, origin, destination)
        for option, result in zip(options, timed, strict=True):  # in the options' order
            if result == "unavailable":
                unavailable.append(option.name)
            elif result == "finished":
                finished.append(option.name)
            else:
                routes.append(result)

    walk_all, path = whole_walk.result()
    if walk_all <= MAX_WALK_MIN:
        routes.append(score("Walk", path, None, [], [walk(destination.name, walk_all)]))
    return routes, unavailable, finished


# Gives every route for a trip, sorted so the one with the earliest latest arrival comes first (ties go to the earlier
# usual arrival), with buses that have no prediction last; also passes on the unavailable and finished buses.
# Called by chat_reply() in chat.py with the bus options from places.py and the date from service_day().
def ranked_routes(origin: Place, destination: Place, options: list[BusOption | Transfer], leave: int,
                  service_day: date) -> tuple[list[Route], list[str], list[str]]:
    routes, unavailable, finished = trip_routes(origin, destination, options, leave, service_day)
    return sorted(routes, key=lambda route: (route.level is None, route.p90, route.med)), unavailable, finished
