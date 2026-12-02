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


# What it does: Returns the most common value in a column (the first one if there is a tie).
# In the project: Helper for stop_lookup(): a stop's order and type are taken as what they usually are across the
#   whole snapshot, so a few odd rows don't change them.
def _mode(s: pd.Series):
    return s.mode().iloc[0]


# What it does: For every route + direction + stop in the snapshot, records its timepoint order, its point type
#   (start, middle or end) and its stop type (schedule or headway), the stop type both overall and for each Boston
#   hour.
# In the project: Saved as stop_lookup.json in the model folder. The model service reads it to fill in a stop's model
#   inputs, so it has to come from the same data the forests were trained on.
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


# What it does: Pairs every two timepoints on the same trip (earlier to later), takes the scheduled minutes between
#   them, and stores the median, overall and for each Boston hour of departure.
# In the project: Saved as ride_times.json. The model service uses it to work out when the bus is due at the rider's
#   stop, which is the scheduled time of the arrival prediction.
def ride_times(df: pd.DataFrame) -> dict:
    trip = ["service_date", "route", "direction_id", "half_trip_id"]
    out = {}
    # One route at a time: pairing every two stops of every trip grows fast, so all routes at once wouldn't fit.
    for _, t in df[trip + ["stop_id", "time_point_order", "scheduled"]].groupby("route", sort=False):
        pairs = t.merge(t, on=trip, suffixes=("_a", "_b"))
        pairs = pairs[pairs["time_point_order_a"] < pairs["time_point_order_b"]]
        pairs = pairs.assign(minutes=(pairs["scheduled_b"] - pairs["scheduled_a"]).dt.total_seconds() / 60,
                             hour=pairs["scheduled_a"].dt.tz_convert(TZ).dt.hour)
        for (route, direction, a, b), x in pairs.groupby(["route", "direction_id", "stop_id_a", "stop_id_b"]):
            out[f"{route}|{direction}|{a}|{b}"] = {
                "all": float(x["minutes"].median()),
                "by_hour": {str(h): float(y["minutes"].median()) for h, y in x.groupby("hour")},
            }
    return out


# What it does: Builds both tables from a snapshot and writes stop_lookup.json and ride_times.json into a model
#   folder; it can also be run by hand on a snapshot folder.
# In the project: train_live.py calls it right after saving the forests, so a model and its lookup tables always come
#   from the same data and switch together.
def write(df: pd.DataFrame, folder: Path) -> None:
    (folder / "stop_lookup.json").write_text(json.dumps(stop_lookup(df)))
    (folder / "ride_times.json").write_text(json.dumps(ride_times(df)))


if __name__ == "__main__":  # add lookups to a model folder by hand: python src/lookups.py <snapshot folder> <model folder>
    import sys
    write(pd.read_parquet(Path(sys.argv[1]) / "stop_events.parquet"), Path(sys.argv[2]))
