"""The two lookup tables the model service needs besides the forests, built from the same snapshot as the model.

- stop_lookup.json: per route|direction|stop, the stop's timepoint order, point type and standard type (the most common
  one overall and per Boston hour). The model's inputs for a stop come from here.
- ride_times.json: per route|direction|from|to (two timepoints on the same trip), the median scheduled ride time in
  minutes, overall and per Boston hour of departure. The service uses it to find when the bus is due at your stop.

train_live.py saves both in the model folder, so a model and its lookups always come from the same data and are
switched together.
"""
import json
from pathlib import Path

import pandas as pd

TZ = "America/New_York"


# Returns the most common value in a column.
# Helper for stop_lookup(): a stop's type and order are taken as what they usually are across the snapshot.
def _mode(s: pd.Series):
    return s.mode().iloc[0]


# Builds stop_lookup.json: per route, direction and stop, its timepoint order, point type and stop type (overall and per Boston hour).
# The model service reads it to fill in a stop's model inputs; built from the same snapshot as the forests so they match.
def stop_lookup(df: pd.DataFrame) -> dict:
    hour = df["scheduled"].dt.tz_convert(TZ).dt.hour
    out = {}
    for (route, direction, stop), x in df.assign(_hour=hour).groupby(["route", "direction_id", "stop_id"]):
        out[f"{route}|{direction}|{stop}"] = {
            "time_point_order": int(_mode(x["time_point_order"])),
            "point_type": str(_mode(x["point_type"])),
            "standard_type": str(_mode(x["standard_type"])),
            "standard_type_by_hour": {str(h): str(_mode(y["standard_type"])) for h, y in x.groupby("_hour")},
        }
    return out


# Builds ride_times.json: per pair of timepoints on a trip, the median scheduled minutes between them, overall and per Boston hour.
# The model service uses it to work out when the bus is due at the rider's stop, the scheduled time of the arrival prediction.
def ride_times(df: pd.DataFrame) -> dict:
    trip = ["service_date", "route", "direction_id", "half_trip_id"]
    t = df[trip + ["stop_id", "time_point_order", "scheduled"]]
    pairs = t.merge(t, on=trip, suffixes=("_a", "_b"))
    pairs = pairs[pairs["time_point_order_a"] < pairs["time_point_order_b"]]
    pairs = pairs.assign(minutes=(pairs["scheduled_b"] - pairs["scheduled_a"]).dt.total_seconds() / 60,
                         hour=pairs["scheduled_a"].dt.tz_convert(TZ).dt.hour)
    out = {}
    for (route, direction, a, b), x in pairs.groupby(["route", "direction_id", "stop_id_a", "stop_id_b"]):
        out[f"{route}|{direction}|{a}|{b}"] = {
            "all": float(x["minutes"].median()),
            "by_hour": {str(h): float(y["minutes"].median()) for h, y in x.groupby("hour")},
        }
    return out


# Builds both lookup tables from a snapshot and saves them into a model folder.
# Called by train_live.py after the forests are saved, so a model and its lookups always switch together.
def write(df: pd.DataFrame, folder: Path) -> None:
    (folder / "stop_lookup.json").write_text(json.dumps(stop_lookup(df)))
    (folder / "ride_times.json").write_text(json.dumps(ride_times(df)))


if __name__ == "__main__":  # add lookups to a model folder by hand: python src/lookups.py <snapshot folder> <model folder>
    import sys
    write(pd.read_parquet(Path(sys.argv[1]) / "stop_events.parquet"), Path(sys.argv[2]))
