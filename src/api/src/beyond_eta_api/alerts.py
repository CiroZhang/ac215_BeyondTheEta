# MBTA service alerts that matter to the routes we propose, and nothing else.
# chat_reply() calls trip_alerts() for each leg's routes; the alerts go to Gemini (only when there are some) and to the page.
import json
import urllib.parse
import urllib.request
from datetime import date, datetime, time, timedelta
from time import monotonic

from pydantic import ValidationError

from .places import BusOption, Transfer
from .reliability import BOSTON, FAILED, log_event, mbta_request
from .schemas import ROUTES, Alert

ALERTS_URL = "https://api-v3.mbta.com/alerts"
DIRECTIONS = {0: "Outbound", 1: "Inbound"}  # the MBTA's direction_id for buses, as RIDES names the directions
TIMEOUT_S = 4  # the alerts are extra: a slow MBTA shouldn't hold up the reply
CACHE_S = 120  # one MBTA call every 2 minutes at most, for all our routes, whatever the number of chats
alerts_found = {"at": None, "data": None}  # the last answer (None: the MBTA couldn't be reached) and when it came


# What it does: Gets every MBTA alert on our routes (current and upcoming), remembered for 2 minutes. None when the MBTA
#   can't be reached; that is remembered too, so a down MBTA isn't asked again on every chat.
# In the project: trip_alerts() picks the ones that touch a proposed route from this list.
def all_alerts() -> list[dict] | None:
    now = monotonic()
    if alerts_found["at"] is not None and now - alerts_found["at"] < CACHE_S:
        return alerts_found["data"]
    query = urllib.parse.urlencode({"filter[route]": ",".join(ROUTES),
                                    "fields[alert]": "header,effect,informed_entity,active_period"})
    try:
        with urllib.request.urlopen(mbta_request(f"{ALERTS_URL}?{query}"), timeout=TIMEOUT_S) as response:
            data = json.load(response)["data"]
    except FAILED as err:
        log_event("WARNING", "alerts", error=err)
        data = None
    alerts_found.update(at=now, data=data)
    return data


# What it does: Whether an alert is in effect at a given moment (an alert without periods always is).
# In the project: keeps a detour that starts next week, or a delay already over, out of a trip's alerts.
def active(alert: dict, when: datetime) -> bool:
    periods = alert["attributes"].get("active_period") or []
    return not periods or any(
        datetime.fromisoformat(p["start"]) <= when and (not p.get("end") or when < datetime.fromisoformat(p["end"]))
        for p in periods)


# What it does: The buses of one proposed route: one for a direct bus, two for a change, none for walking.
# In the project: an alert counts for a route when it touches one of these buses.
def buses(option: BusOption | Transfer) -> list[BusOption]:
    return [option.first, option.second] if isinstance(option, Transfer) else [option]


# What it does: Whether an alert touches one bus of a trip. An alert for the whole route (a delay, a detour) does, in
#   the bus's direction (or both); one for a stop (moved, closed, skipped) only if it is the stop where you get on or
#   off. One for a single trip (a cancelled bus) doesn't: we can't tell whether it is the rider's bus.
# In the project: the rule that keeps the alerts relevant, so the rider and Gemini don't get the whole MBTA list.
def touches(alert: dict, bus: BusOption) -> bool:
    for entity in alert["attributes"].get("informed_entity") or []:
        if entity.get("route") != bus.route or entity.get("trip"):
            continue
        direction = DIRECTIONS.get(entity.get("direction_id"))
        if direction and bus.direction and direction != bus.direction:
            continue
        if entity.get("stop") in (None, bus.start_id, bus.end_id):
            return True
    return False


# What it does: The alerts in effect when the leg starts that touch one of its proposed routes, each with the routes it
#   affects. None when the MBTA couldn't be reached (the page then says so; Gemini isn't told anything).
# In the project: chat_reply() calls it per leg with the options it shows and merges the legs' alerts.
def trip_alerts(options: list[BusOption | Transfer], day: date, leave_minutes: int) -> list[Alert] | None:
    data = all_alerts()
    if data is None:
        return None
    when = datetime.combine(day, time.min, tzinfo=BOSTON) + timedelta(minutes=leave_minutes)
    found = []
    for alert in data:
        try:  # one alert the MBTA sent in an unexpected shape is skipped; the others, and the chat, carry on
            if not active(alert, when):
                continue
            affects = [option.name for option in options if any(touches(alert, bus) for bus in buses(option))]
            if affects:
                effect = alert["attributes"]["effect"].replace("_", " ").capitalize()
                found.append(Alert(id=str(alert.get("id", "")), affects=affects, effect=effect,
                                   header=alert["attributes"]["header"]))
        except (KeyError, TypeError, ValueError, AttributeError, ValidationError) as err:
            log_event("WARNING", "alert_unreadable", alert=str(alert.get("id")) if isinstance(alert, dict) else None,
                      error=err)
    return found
