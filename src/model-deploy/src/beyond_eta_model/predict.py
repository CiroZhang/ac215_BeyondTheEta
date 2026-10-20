import json
import os
from functools import cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

# weights/ sits at the service root (src/model-deploy/weights, /app/weights in the container)
WEIGHTS = Path(os.environ.get("WEIGHTS_DIR", Path(__file__).resolve().parents[2] / "weights"))
CATEGORICAL = ["route", "direction_id", "stop_id", "standard_type", "point_type", "day_of_week"]
NUMERIC = ["time_point_order", "hour_sin", "hour_cos", "sched_min"]
REQUIRED = ["route", "start_id", "stop_id", "scheduled"]
TZ = "America/New_York"


@cache
def load(name: str) -> dict:
    return json.loads((WEIGHTS / name).read_text())


@cache
def load_model(name: str):
    return joblib.load(WEIGHTS / f"{name}.joblib")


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


def predict(trips: list[dict], model_name: str = "random_forest") -> list[dict]:
    missing = sorted({col for t in trips for col in REQUIRED if col not in t})
    if missing:
        raise ValueError(f"every trip needs {REQUIRED}; missing {missing}")
    lookup, rides = load("stop_lookup.json"), load("ride_times.json")
    offsets = load("ranges.json")[model_name]
    low, high = offsets["low_offset"], offsets["high_offset"]
    model = load_model(model_name)

    events = [event for trip in trips for event in plan(trip, lookup, rides)]  # start, stop, start, stop, ...
    delays = model.predict(features(pd.DataFrame(events)))

    def at(event: dict, delay: float) -> dict:
        t = event["scheduled"]

        def fmt(minutes: float) -> str:
            return (t + pd.Timedelta(minutes=float(minutes))).isoformat(timespec="minutes")

        return {
            "stop_id": event["stop_id"],
            "scheduled": t.isoformat(timespec="minutes"),
            "predicted": fmt(delay),
            "range": [fmt(delay + low), fmt(delay + high)],
            "delay_min": round(float(delay), 1),
        }

    return [
        {
            **trip,
            "direction_id": events[2 * i]["direction_id"],
            "model": model_name,
            "departure": at(events[2 * i], delays[2 * i]),
            "arrival": at(events[2 * i + 1], delays[2 * i + 1]),
        }
        for i, trip in enumerate(trips)
    ]
