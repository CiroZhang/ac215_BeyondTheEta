"""Live inputs at prediction time: where this bus is now (MBTA V3 API) and the weather forecast (Open-Meteo).
Every call is best-effort: if a service is slow or down, the prediction goes on without that input."""
import json
import logging
import os
import time
import urllib.parse
import urllib.request

import pandas as pd

log = logging.getLogger(__name__)
MBTA = "https://api-v3.mbta.com"
MBTA_KEY = os.environ.get("MBTA_API_KEY", "")  # optional: without a key MBTA allows 20 requests a minute
WEATHER_URL = ("https://api.open-meteo.com/v1/forecast?latitude=42.37&longitude=-71.12&forecast_days=7"
               "&hourly=temperature_2m,precipitation,snowfall&timezone=America%2FNew_York")
HEAVY_SNOW_CM_H = 0.5  # above this, buses ran about twice as late in 2025 (improvements.ipynb)
TIMEOUT_S = 4
FAILS_BEFORE_PAUSE = 3  # after this many failures in a row, stop calling that service for PAUSE_S
PAUSE_S = 60
_cache: dict[str, tuple[float, object]] = {}


# What it does: The error get_json() raises instead of calling an outside API that has failed 3 times in a row, until
#   its 60-second pause is over.
# In the project: predict.live_inputs() catches it like any other MBTA failure, so the rider still gets a prediction
#   (from the forest without live data) instead of waiting on a timeout.
class SourceDown(Exception):
    """Raised instead of calling a service that failed FAILS_BEFORE_PAUSE times in a row, until PAUSE_S has passed."""


# What the service knows about each outside API, from the real calls it made (no extra requests). GET /health shows it.
# The pause means a down MBTA costs one 4 s timeout per minute instead of 4 s on every rider's request.
_status: dict[str, dict] = {name: {"ok": None, "last_ok": None, "last_error": None, "last_error_at": None,
                                   "failures_in_a_row": 0, "paused_until": None, "latency_ms": None}
                            for name in ("mbta", "weather")}


# What it does: Says whether a URL is an MBTA call or a weather (Open-Meteo) call.
# In the project: Lets get_json() record each call's success or failure under the right API, which is what /health
#   reports.
def source_of(url: str) -> str:
    return "mbta" if url.startswith(MBTA) else "weather"


# What it does: Returns the current time as a UTC string like 2026-12-01T04:30:00Z.
# In the project: Timestamps each outside API's last success and last failure, shown by /health.
def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# What it does: Returns, for MBTA and weather, what the service learned from its real calls: whether the last one
#   worked, when it last worked, the last error, failures in a row, response time, and whether calls are paused.
# In the project: GET /health returns it without making any new request, so the health check stays fast but still
#   shows when an outside API is failing.
def status() -> dict:
    out = {}
    for name, s in _status.items():
        paused = s["paused_until"] is not None and time.time() < s["paused_until"]
        out[name] = {k: v for k, v in s.items() if k != "paused_until"} | {"paused": paused}
    return out


# What it does: Downloads a JSON page from MBTA or Open-Meteo and caches it for ttl_s seconds. Each real call updates
#   that API's status, and after 3 failures in a row the API is paused for 60 seconds.
# In the project: Every outside call in the model service goes through here. The cache keeps us under MBTA's
#   20-requests-a-minute limit, and the pause stops a down API from slowing every rider's request.
def get_json(url: str, ttl_s: float):
    """GET a JSON document, cached for ttl_s seconds."""
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < ttl_s:
        return hit[1]
    s = _status[source_of(url)]
    if s["paused_until"] is not None and time.time() < s["paused_until"]:
        raise SourceDown(f"{source_of(url)} paused after {s['failures_in_a_row']} failures in a row: {s['last_error']}")
    headers = {"x-api-key": MBTA_KEY} if MBTA_KEY and url.startswith(MBTA) else {}
    t0 = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT_S) as response:
            data = json.loads(response.read())
    except Exception as e:
        s.update(ok=False, last_error=f"{type(e).__name__}: {e}"[:300], last_error_at=_now_iso(),
                 failures_in_a_row=s["failures_in_a_row"] + 1, latency_ms=round(1000 * (time.time() - t0)))
        if s["failures_in_a_row"] >= FAILS_BEFORE_PAUSE:
            s["paused_until"] = time.time() + PAUSE_S
            log.error("%s failed %d times in a row; pausing calls for %d s", source_of(url), s["failures_in_a_row"], PAUSE_S)
        raise
    s.update(ok=True, last_ok=_now_iso(), failures_in_a_row=0, paused_until=None,
             latency_ms=round(1000 * (time.time() - t0)))
    _cache[url] = (time.time(), data)
    return data


# Calls each outside API once, now, with a tiny request (no cache, ignores a pause): GET /health/dependencies.
# For checking by hand or from an uptime check; the model still answers when either is down, just without that input.
def probe() -> dict:
    checks = {"mbta": f"{MBTA}/routes/1", "weather": WEATHER_URL}
    out = {}
    for name, url in checks.items():
        _cache.pop(url, None)
        _status[name]["paused_until"] = None
        try:
            get_json(url, 0)
            out[name] = {"ok": True, "latency_ms": _status[name]["latency_ms"]}
        except Exception as e:  # noqa: BLE001 - reported, not raised
            out[name] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300], "latency_ms": _status[name]["latency_ms"]}
    return out


# Asks the MBTA V3 API for one kind of record (schedules or vehicles) with filters, e.g. route=1, and returns the rows.
# Used by find_trip() and trip_state(): the two lookups that turn a rider's trip into a live reading.
def mbta(path: str, ttl_s: float, **filters) -> list[dict]:
    query = urllib.parse.urlencode({f"filter[{k}]": v for k, v in filters.items()})
    return get_json(f"{MBTA}/{path}?{query}", ttl_s)["data"]


# Live step 1: finds MBTA's trip ID for the bus the rider means (route, their stop, the timetable time).
# Called by predict.live_inputs(); without a trip ID there is no live reading and the forest without live data answers.
def find_trip(route: str, stop: str, scheduled: pd.Timestamp) -> str | None:
    """Today's MBTA trip on this route that is scheduled to leave `stop` within a minute of `scheduled`."""
    lo, hi = scheduled - pd.Timedelta(minutes=1), scheduled + pd.Timedelta(minutes=1)
    rows = mbta("schedules", 3600, route=route, stop=stop, date=scheduled.strftime("%Y-%m-%d"),
                min_time=lo.strftime("%H:%M"), max_time=hi.strftime("%H:%M"))
    for row in rows:
        t = row["attributes"]["departure_time"] or row["attributes"]["arrival_time"]
        if t and abs(pd.Timestamp(t) - scheduled) <= pd.Timedelta(minutes=1):
            return row["relationships"]["trip"]["data"]["id"]
    return None


# Live step 2: gets that trip's stop-by-stop timetable and the bus now running it (position, status, last update).
# Its output goes to trip_features() and not_started(); vehicles are cached 15 s, timetables 1 h.
def trip_state(route: str, trip_id: str) -> tuple[list[dict], dict | None]:
    """The trip's scheduled stops (in order) and its bus right now, if the bus is out."""
    stops = [{"seq": r["attributes"]["stop_sequence"], "stop_id": r["relationships"]["stop"]["data"]["id"],
              "time": pd.Timestamp(r["attributes"]["arrival_time"] or r["attributes"]["departure_time"])}
             for r in mbta("schedules", 3600, trip=trip_id)]
    vehicles = [v for v in mbta("vehicles", 15, route=route)
                if (v["relationships"].get("trip", {}).get("data") or {}).get("id") == trip_id]
    return sorted(stops, key=lambda s: s["seq"]), (vehicles[0]["attributes"] if vehicles else None)


# Live step 3: turns the bus's position into the 3 live model inputs (how late, how old the reading, timepoints away).
# These are the inputs that make the 5/15/30-min forests better than the no-live one; built to match features.py.
def trip_features(stops: list[dict], bus: dict | None, target_stop: str, timepoint_order: dict[str, int],
                  now: pd.Timestamp) -> dict | None:
    """The model's three 'this trip' inputs: how late the bus is, how old that reading is, and how many timepoints it
    is from the target stop. None until the bus has passed a timepoint, as in training.
    Training reads the delay at the last timepoint passed; live, we read it where the bus is now (at a stop: its
    last update minus that stop's scheduled time; between stops: minus the middle of the two scheduled times),
    which is fresher. The timepoint count is the same as in training."""
    if bus is None or target_stop not in timepoint_order:
        return None
    seq_now, stopped = bus["current_stop_sequence"], bus["current_status"] == "STOPPED_AT"
    passed_up_to = seq_now if stopped else seq_now - 1
    target = next((s for s in stops if s["stop_id"] == target_stop), None)
    if target is None or passed_up_to >= target["seq"]:
        return None  # not on this trip, or the bus is already past the stop
    first_seq = stops[0]["seq"]
    passed = [s for s in stops if s["seq"] <= passed_up_to and s["stop_id"] in timepoint_order
              and not (stopped and s["seq"] == first_seq == seq_now)]  # still waiting at the first stop: not started
    if not passed:
        return None
    by_seq = {s["seq"]: s["time"] for s in stops}
    seen = pd.Timestamp(bus["updated_at"])
    if stopped or seq_now - 1 not in by_seq:
        expected = by_seq[seq_now]
    else:
        expected = by_seq[seq_now - 1] + (by_seq[seq_now] - by_seq[seq_now - 1]) / 2
    return {"live_trip_delay": (seen - expected).total_seconds() / 60,
            "live_trip_age_min": max((now - seen).total_seconds() / 60, 0.1),
            "live_trip_stops_ago": timepoint_order[target_stop] - timepoint_order[passed[-1]["stop_id"]]}


# Checks whether MBTA confirms the trip hasn't begun yet (no bus on it, or its bus still waiting at the first stop).
# Lets a live forest answer with empty live inputs, as in training; any other missing reading uses the no-live forest.
def not_started(stops: list[dict], bus: dict | None, now: pd.Timestamp) -> bool:
    """True when MBTA shows the trip has not begun: no bus on it and its first stop is still ahead, or its bus is
    waiting at the first stop. Only then do 'no live reading' and the training data's 'trip not started' mean the same."""
    if not stops:
        return False
    if bus is None:
        return stops[0]["time"] > now
    return bus["current_status"] == "STOPPED_AT" and bus["current_stop_sequence"] == stops[0]["seq"]


# Gets the Open-Meteo forecast for the hour the bus is due, with a heavy-snow flag (0.5 cm/h or more).
# Added to the /predict answer as "weather" for the rider only; not a model input, and the api doesn't use it yet.
def weather_at(when: pd.Timestamp) -> dict | None:
    """Forecast for the hour the bus is due (Open-Meteo, Cambridge). Information for the rider; the model does not
    use it, because weather did not lower the error in testing."""
    try:
        hourly = get_json(WEATHER_URL, 1800)["hourly"]
        hour = when.tz_convert("America/New_York").strftime("%Y-%m-%dT%H:00")
        if hour not in hourly["time"]:
            return None
        i = hourly["time"].index(hour)
        snow = hourly["snowfall"][i]
        return {"hour": hour, "temperature_c": hourly["temperature_2m"][i], "precipitation_mm": hourly["precipitation"][i],
                "snowfall_cm": snow, "heavy_snow": bool(snow is not None and snow >= HEAVY_SNOW_CM_H)}
    except Exception as e:  # noqa: BLE001 - weather is optional
        log.warning("weather unavailable: %s", e)
        return None
