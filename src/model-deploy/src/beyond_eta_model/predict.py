import json
import logging
import os
from functools import cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from . import live, predlog

# weights/ sits at the service root (src/model-deploy/weights, /app/weights in the container): stop details, ride
# times and the Milestone 2 models, all small and in git.
WEIGHTS = Path(os.environ.get("WEIGHTS_DIR", Path(__file__).resolve().parents[2] / "weights"))
# The live model is NOT in the image: LIVE_MODEL_DIR is one model folder (live_forest.json + 4 forests). On Cloud Run
# it is in the bucket, mounted read-only at /models; the pipeline switches models by changing this one setting.
# Locally it defaults to weights/, where you download a model folder by hand.
LIVE_DIR = Path(os.environ.get("LIVE_MODEL_DIR", WEIGHTS))
CATEGORICAL = ["route", "direction_id", "stop_id", "standard_type", "point_type", "day_of_week"]
NUMERIC = ["time_point_order", "hour_sin", "hour_cos", "sched_min"]
REQUIRED = ["route", "start_id", "stop_id", "scheduled"]
TZ = "America/New_York"
log = logging.getLogger(__name__)


# Reads a JSON file from weights/ (stop details, ride times, ranges, live-forest settings) and keeps it in memory.
# Every prediction uses these; serve.py loads them once at startup so requests don't read the disk.
@cache
def load(name: str) -> dict:
    return json.loads((WEIGHTS / name).read_text())


# Loads one saved Milestone 2 model (.joblib) from weights/, which is in the image, and keeps it in memory.
# Used for ?model=random_forest and ?model=mlp; the live forests are loaded by load_live() instead.
@cache
def load_model(name: str):
    return joblib.load(WEIGHTS / f"{name}.joblib")


# Loads live_forest.json and the 4 forests it names (5, 15, 30 min and "none") from LIVE_MODEL_DIR, once.
# The default model: serve.py calls it at startup (~1.5 GB, hence 2 GiB on Cloud Run), predict() uses it every request.
@cache
def load_live() -> tuple[dict, dict]:
    """The live forests (live_model.ipynb / train_live.py): settings, and one forest per horizon plus 'none'."""
    meta = json.loads((LIVE_DIR / "live_forest.json").read_text())
    return meta, {name: joblib.load(LIVE_DIR / f"live_forest_{name}.joblib") for name in meta["shift"]}


# The live model's version, shown in every answer and in the prediction log: the pipeline run that trained it, or for
# the first live model (trained in live_model.ipynb, no run ID) its data snapshot.
def model_version() -> str:
    meta = load_live()[0]
    return meta.get("run_id") or meta["snapshot_id"]


# Chooses which forest answers from how far ahead the bus is: round up to 5/15/30, and past 30 min use "none".
# This is the horizon rule tested in live_model.ipynb section 3; called by live_forest_predict() for each stop.
def pick_forest(minutes_ahead: float, meta: dict) -> str:
    """The forest for the next horizon up (its live data is then fresher than it expects, never staler), and the one
    without live data beyond no_live_after_min. Rounding down or to the nearest broke coverage (live_model.ipynb, 3)."""
    if minutes_ahead > meta["no_live_after_min"]:
        return "none"
    return str(min(h for h in meta["horizons"] if h >= minutes_ahead))


# Builds the 10 basic model inputs (route, stop, direction, stop type, day, time of day...) for each stop.
# Shared by every model (live forests and Milestone 2); must match training exactly or predictions go wrong.
def features(rows: pd.DataFrame) -> pd.DataFrame:
    """Same features as model-training/baseline.ipynb, from the scheduled time in Boston local time."""
    local = pd.to_datetime(rows["scheduled"], utc=True).dt.tz_convert(TZ)
    out = rows.assign(
        sched_min=local.dt.hour * 60 + local.dt.minute,
        day_of_week=local.dt.dayofweek.astype(str),
        time_point_order=rows["time_point_order"].astype(int),
    )
    out["hour_sin"] = np.sin(2 * np.pi * out["sched_min"] / 1440)
    out["hour_cos"] = np.cos(2 * np.pi * out["sched_min"] / 1440)
    for col in ["route", "direction_id", "stop_id", "standard_type", "point_type"]:
        out[col] = out[col].astype(str)
    return out[CATEGORICAL + NUMERIC]


# Describes one bus at one stop (route, direction, stop, scheduled time, stop details from stop_lookup.json).
# plan() makes two of these per trip (get on, get off); they become the rows features() turns into model inputs.
def stop_event(route: str, direction: str, stop: str, scheduled: pd.Timestamp, lookup: dict) -> dict:
    """One bus at one timepoint stop, with the stop details the model needs."""
    info = lookup[f"{route}|{direction}|{stop}"]
    return {
        "route": route,
        "direction_id": direction,
        "stop_id": stop,
        "scheduled": scheduled,
        "time_point_order": info["time_point_order"],
        "point_type": info["point_type"],
        "standard_type": info["standard_type_by_hour"].get(str(scheduled.hour), info["standard_type"]),
    }


# Works out the direction and the scheduled time at the destination (usual ride time from ride_times.json).
# First step of every prediction; a stop the route doesn't reach raises ValueError, which serve.py returns as HTTP 400.
def plan(trip: dict, lookup: dict, rides: dict) -> tuple[dict, dict]:
    """Pick the direction in which the route passes start_id before stop_id; schedule both stops."""
    route, start, stop = str(trip["route"]), str(trip["start_id"]), str(trip["stop_id"])
    scheduled = pd.Timestamp(trip["scheduled"])
    scheduled = (scheduled.tz_localize(TZ) if scheduled.tzinfo is None else scheduled).tz_convert(TZ)
    for direction in ("Inbound", "Outbound"):
        ride = rides.get(f"{route}|{direction}|{start}|{stop}")
        if ride:
            minutes = ride["by_hour"].get(str(scheduled.hour), ride["all"])
            arrive = scheduled + pd.Timedelta(minutes=minutes)
            return (
                stop_event(route, direction, start, scheduled, lookup),
                stop_event(route, direction, stop, arrive, lookup),
            )
    reachable = sorted({k.split("|")[3] for k in rides if k.split("|")[0] == route and k.split("|")[2] == start})
    raise ValueError(
        f"route {route} does not go from stop {start} to stop {stop}; "
        f"timepoint stops reachable from {start} on route {route}: {reachable or 'none (unknown start stop)'}"
    )


# For both stops: minutes until the bus is due, its live reading (via live.py) and a status: reading / not started / unknown.
# Connects predict.py to live.py; only calls MBTA for a bus due within 30 min, and an MBTA failure just means "unknown".
def live_inputs(trip: dict, legs: tuple[dict, dict], lookup: dict, now: pd.Timestamp, max_ahead: float) -> list[dict]:
    """For both stops of a trip: minutes until the bus is due, and this bus's live position if it is out today."""
    out = []
    ahead = [(e["scheduled"] - now).total_seconds() / 60 for e in legs]
    trip_live, trip_id = None, None
    if 0 < ahead[0] <= max_ahead or 0 < ahead[1] <= max_ahead:
        try:
            trip_id = live.find_trip(str(trip["route"]), legs[0]["stop_id"], legs[0]["scheduled"])
            if trip_id:
                trip_live = live.trip_state(str(trip["route"]), trip_id)
        except Exception as e:  # noqa: BLE001 - MBTA down or slow: predict without live data
            log.warning("MBTA live data unavailable: %s", e)
    order = {k.split("|")[2]: v["time_point_order"] for k, v in lookup.items()
             if k.startswith(f"{legs[0]['route']}|{legs[0]['direction_id']}|")}
    for event, mins in zip(legs, ahead):
        feats, status = None, "unknown"
        if trip_live and 0 < mins <= max_ahead:
            feats = live.trip_features(*trip_live, event["stop_id"], order, now)
            if feats:
                status = "reading"
            elif live.not_started(*trip_live, now):
                status = "not started"
        out.append({"minutes_ahead": max(mins, 0.0), "live": feats, "status": status, "trip_id": trip_id})
    return out


# Runs the chosen forest for each stop: 10th / 50th / 90th percentile delay, widened or narrowed by its calibrated shift.
# The core of the live model: the median becomes "predicted" and the shifted percentiles the 80% "range".
def live_forest_predict(events: list[dict], inputs: list[dict]) -> np.ndarray:
    """Median and calibrated 80% range from the forest picked for each stop: columns low, median, high (minutes late)."""
    meta, forests = load_live()
    base = features(pd.DataFrame(events))
    out = np.empty((len(events), 3))
    for i, (row, inp) in enumerate(zip(base.to_dict("records"), inputs)):
        # a live forest only with a reading, or when MBTA confirms the trip has not started: a failed or missing reading
        # mid-route would otherwise look like "not started" to the forest. Everything else: the forest without live data.
        name = pick_forest(inp["minutes_ahead"], meta) if inp["status"] in ("reading", "not started") else "none"
        inp["forest"] = name
        f = forests[name]
        one = pd.DataFrame([row])
        parts = [f["encoder"].transform(one[meta["categorical"]]), one[meta["numeric"]].to_numpy(float)]
        if name != "none":
            parts.append(np.array([[(inp["live"] or {}).get(c, np.nan) for c in meta["live"]]], dtype=float))
        X = np.nan_to_num(np.column_stack(parts), nan=meta["missing"])
        q = f["model"].predict(X, quantiles=meta["quantiles"])[0]
        out[i] = q[0] - meta["shift"][name], q[1], q[2] + meta["shift"][name]
    return out


# Main entry point: checks the request, plans each trip, runs the live forests (or a Milestone 2 model), builds the answer.
# Called by serve.py's POST /predict; the api reads "predicted" and "range" from what this returns.
def predict(trips: list[dict], model_name: str = "live_forest", now: pd.Timestamp | None = None) -> list[dict]:
    missing = sorted({col for t in trips for col in REQUIRED if col not in t})
    if missing:
        raise ValueError(f"every trip needs {REQUIRED}; missing {missing}")
    lookup, rides = load("stop_lookup.json"), load("ride_times.json")
    now = pd.Timestamp.now(tz=TZ) if now is None else now
    legs = [plan(trip, lookup, rides) for trip in trips]
    events = [event for pair in legs for event in pair]  # start, stop, start, stop, ...

    if model_name == "live_forest":
        max_ahead = load_live()[0]["no_live_after_min"]
        inputs = [i for trip, pair in zip(trips, legs) for i in live_inputs(trip, pair, lookup, now, max_ahead)]
        low_mid_high = live_forest_predict(events, inputs)
    else:
        offsets = load("ranges.json")[model_name]
        mid = load_model(model_name).predict(features(pd.DataFrame(events)))
        low_mid_high = np.column_stack([mid + offsets["low_offset"], mid, mid + offsets["high_offset"]])
        inputs = [{} for _ in events]

    # Turns one stop's result into the JSON answer: clock times for predicted and range, plus live details if any.
    # Builds the "departure" and "arrival" parts of each trip in the /predict response.
    def at(event: dict, lmh: np.ndarray, extra: dict) -> dict:
        t = event["scheduled"]

        # Converts "minutes late" into a clock time, e.g. 3.3 min after 17:59 -> "18:02".
        # Riders see times, not delays; used for "predicted" and both ends of "range".
        def fmt(minutes: float) -> str:
            return (t + pd.Timedelta(minutes=float(minutes))).isoformat(timespec="minutes")

        leg = {
            "stop_id": event["stop_id"],
            "scheduled": t.isoformat(timespec="minutes"),
            "predicted": fmt(lmh[1]),
            "range": [fmt(lmh[0]), fmt(lmh[2])],
            "delay_min": round(float(lmh[1]), 1),
        }
        if extra:
            live_now = extra["live"]
            leg["minutes_ahead"] = round(extra["minutes_ahead"])
            leg["forest"] = "no live data" if extra["forest"] == "none" else f"{extra['forest']} min ahead"
            leg["live_status"] = extra["status"]
            leg["live"] = None if live_now is None else {
                "bus_delay_min": round(live_now["live_trip_delay"], 1),
                "reading_age_min": round(live_now["live_trip_age_min"], 1),
                "timepoints_away": int(live_now["live_trip_stops_ago"])}
        return leg

    results = []
    for i, trip in enumerate(trips):
        out = {
            **trip,
            "direction_id": events[2 * i]["direction_id"],
            "model": model_name,
            "departure": at(events[2 * i], low_mid_high[2 * i], inputs[2 * i]),
            "arrival": at(events[2 * i + 1], low_mid_high[2 * i + 1], inputs[2 * i + 1]),
        }
        if model_name == "live_forest":
            out["model_version"] = model_version()
            out["weather"] = live.weather_at(events[2 * i]["scheduled"])
        results.append(out)
    # every stop predicted, saved so the pipeline can grade it once MBTA publishes the actual arrivals
    version = model_version() if model_name == "live_forest" else model_name
    predlog.write(predlog.records(trips, events, low_mid_high, inputs, model_name, version, now))
    return results
