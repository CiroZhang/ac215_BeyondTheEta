"""Features shared by improvements.ipynb and intervals.ipynb: the snapshot with base features, hourly weather, live features."""
import json
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

# Bumped whenever the way inputs are built changes, so a model trained on the same data with fixed code may replace
# the live one (train_live.py's same-data guard compares both). 2: weekday as "0"-"6", not "0.0"-"6.0".
FEATURES_VERSION = 2
CATEGORICAL = ["route", "direction_id", "stop_id", "standard_type", "point_type", "day_of_week"]
NUMERIC = ["time_point_order", "hour_sin", "hour_cos", "sched_min"]
BASE = CATEGORICAL + NUMERIC
WEATHER_COLS = ["temperature_2m", "precipitation", "snowfall", "snow_depth", "wind_speed_10m", "precip_3h", "snow_24h"]
WEATHER = ["w_" + c for c in WEATHER_COLS]
LIVE = ["live_trip_delay", "live_trip_age_min", "live_trip_stops_ago", "live_stop_prev_delay", "live_stop_prev_age_min",
        "live_route_delay_60", "live_route_n_60"]
WINDOW_MIN = 60   # "recent" = the last hour
STALE_MIN = 180   # a previous bus older than this is not live information
WEATHER_URL = ("https://archive-api.open-meteo.com/v1/archive?latitude=42.37&longitude=-71.12"
               "&start_date=2024-12-31&end_date=2026-01-01&timezone=GMT"
               "&hourly=temperature_2m,precipitation,rain,snowfall,snow_depth,wind_speed_10m")


# What it does: Reads data/processed/LATEST to find the newest snapshot, loads its stop_events.parquet, and adds time
#   features in Boston time: minutes since midnight, their sine and cosine (so 23:59 sits next to 00:00), hour and
#   month.
# In the project: The first step of train_live.py, evaluate_live.py and the research notebooks; every model input
#   starts from this table.
def load_snapshot(data_dir: Path) -> tuple[str, pd.DataFrame]:
    """Latest cleaned snapshot with the base features of baseline.ipynb, plus local hour."""
    processed = data_dir / "processed"
    snapshot_id = (processed / "LATEST").read_text().strip()
    df = pd.read_parquet(processed / snapshot_id / "stop_events.parquet").reset_index(drop=True)
    local = df["scheduled"].dt.tz_convert("America/New_York")
    df["sched_min"] = local.dt.hour * 60 + local.dt.minute
    df["hour_sin"] = np.sin(2 * np.pi * df["sched_min"] / 1440)
    df["hour_cos"] = np.cos(2 * np.pi * df["sched_min"] / 1440)
    df["local_hour"] = local.dt.hour
    df["month"] = local.dt.month
    # The model service sends the weekday as "0" to "6" (predict.features()). A snapshot may store it as a float
    # (2.0), which as text would be "2.0", a category the service never sends: the model would then treat every
    # weekday as unknown. So it is made a whole number first, and checked.
    df["day_of_week"] = df["day_of_week"].round().astype("int64").astype(str)
    unexpected = set(df["day_of_week"].unique()) - {str(d) for d in range(7)}
    if unexpected:
        raise ValueError(f"day_of_week must be 0-6, got {sorted(unexpected)}")
    return snapshot_id, df


# What it does: Downloads Cambridge's hourly weather from the Open-Meteo archive (once, then cached in data/external/)
#   and attaches the weather at each bus's scheduled hour, plus rain over the last 3 hours and snow over the last 24.
# In the project: Used only by the research notebooks. Weather made the model worse in testing, so train_live.py and
#   the served model never use it.
def add_weather(df: pd.DataFrame, data_dir: Path) -> pd.DataFrame:
    """Hourly Open-Meteo archive weather at each bus's scheduled hour (cached in data/external/), plus 3 h rain and 24 h snow."""
    cache = data_dir / "external" / "weather_cambridge_2025.json"
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(urllib.request.urlopen(WEATHER_URL, timeout=60).read())
    weather = pd.DataFrame(json.loads(cache.read_text())["hourly"])
    weather["time"] = pd.to_datetime(weather["time"], utc=True)
    weather = weather.set_index("time").sort_index()
    weather["precip_3h"] = weather["precipitation"].rolling(3, min_periods=1).sum()
    weather["snow_24h"] = weather["snowfall"].rolling(24, min_periods=1).sum()
    at_hour = weather.reindex(df["scheduled"].dt.floor("h").to_numpy())
    for col in WEATHER_COLS:
        df["w_" + col] = at_hour[col].to_numpy()
    return df


# What it does: For each bus, works out what the app could have known N minutes before it was due, from arrivals that
#   had already happened: how late this bus was at its last passed timepoint, how old that reading is and how many
#   timepoints away, plus the previous bus at the stop and the route's last hour.
# In the project: train_live.py uses the first three (the ones the MBTA live API can give) to train the 5/15/30-min
#   forests, and model-deploy's live.py builds the same three at prediction time. The asserts at the end guard against
#   using future data.
def live_features(df: pd.DataFrame, horizon_min) -> pd.DataFrame:
    """Live features known horizon_min minutes before each bus is due at its stop (t_pred = scheduled - horizon).
    horizon_min is one number for every bus, or one per row. Every value comes only from arrivals strictly before
    t_pred; the asserts at the end check it."""
    ahead = np.broadcast_to(np.asarray(horizon_min, dtype=float), len(df))
    t_pred = df["scheduled"] - pd.to_timedelta(ahead, unit="min")
    a_ns = df["actual"].dt.as_unit("ns").astype("int64").to_numpy()
    t_ns = t_pred.dt.as_unit("ns").astype("int64").to_numpy()
    d = df["delay_min"].to_numpy()
    window = pd.Timedelta(minutes=WINDOW_MIN).value
    out = pd.DataFrame(index=df.index)

    # this trip: latest earlier timepoint already passed before t_pred
    trip = ["service_date", "route", "half_trip_id"]
    left = df[trip + ["time_point_order"]].assign(t_pred=t_pred).reset_index().sort_values("t_pred")
    right = (df[trip + ["time_point_order", "actual", "delay_min"]]
             .rename(columns={"time_point_order": "seen_order", "delay_min": "seen_delay"}).sort_values("actual"))
    m = pd.merge_asof(left, right, left_on="t_pred", right_on="actual", by=trip,
                      direction="backward", allow_exact_matches=False).set_index("index").sort_index()
    earlier = m["seen_order"] < m["time_point_order"]
    out["live_trip_delay"] = m["seen_delay"].where(earlier)
    out["live_trip_age_min"] = ((m["t_pred"] - m["actual"]).dt.total_seconds() / 60).where(earlier)
    out["live_trip_stops_ago"] = (m["time_point_order"] - m["seen_order"]).where(earlier)

    # previous bus at this stop (same route and direction), skipping the bus itself
    prev_delay, prev_age = np.full(len(df), np.nan), np.full(len(df), np.nan)
    for idx in df.groupby(["route", "direction_id", "stop_id"]).indices.values():
        sort = np.argsort(a_ns[idx], kind="stable")
        order, a = idx[sort], a_ns[idx][sort]
        own_pos = np.empty(len(idx), dtype=np.int64)
        own_pos[sort] = np.arange(len(idx))
        j = np.searchsorted(a, t_ns[idx], "left") - 1
        j = np.where(j == own_pos, j - 1, j)
        ok = j >= 0
        jj = order[np.where(ok, j, 0)]
        prev_delay[idx] = np.where(ok, d[jj], np.nan)
        prev_age[idx] = np.where(ok, (t_ns[idx] - a_ns[jj]) / 6e10, np.nan)
    stale = prev_age > STALE_MIN
    out["live_stop_prev_delay"] = np.where(stale, np.nan, prev_delay)
    out["live_stop_prev_age_min"] = np.where(stale, np.nan, prev_age)

    # route and direction over the last hour, excluding the bus itself
    route_mean, route_n = np.full(len(df), np.nan), np.zeros(len(df))
    for idx in df.groupby(["route", "direction_id"]).indices.values():
        sort = np.argsort(a_ns[idx], kind="stable")
        a, csum = a_ns[idx][sort], np.concatenate([[0.0], np.cumsum(d[idx][sort])])
        q = t_ns[idx]
        lo, hi = np.searchsorted(a, q - window, "left"), np.searchsorted(a, q, "left")
        own = (a_ns[idx] >= q - window) & (a_ns[idx] < q)
        total, n = csum[hi] - csum[lo] - np.where(own, d[idx], 0), (hi - lo) - own
        route_n[idx] = n
        route_mean[idx] = np.where(n > 0, total / np.maximum(n, 1), np.nan)
    out["live_route_delay_60"], out["live_route_n_60"] = route_mean, route_n

    # leakage guard: every value must come from an arrival strictly before t_pred
    assert (out["live_trip_age_min"].dropna() > 0).all() and (out["live_stop_prev_age_min"].dropna() > 0).all()
    return out[LIVE]


# What it does: For each bus, how much later than usual its route and direction have run so far that day, from
#   arrivals before the prediction time, and how many arrivals that is based on.
# In the project: An idea tested in research/model/improvements.ipynb; the served model doesn't use it.
def today_so_far(df: pd.DataFrame, horizon_min: int, usual: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each bus: how much later than usual (delay - usual) the same route and direction has run so far today,
    over arrivals strictly before t_pred, and how many arrivals that is."""
    t_ns = (df["scheduled"] - pd.Timedelta(minutes=horizon_min)).dt.as_unit("ns").astype("int64").to_numpy()
    a_ns = df["actual"].dt.as_unit("ns").astype("int64").to_numpy()
    resid = df["delay_min"].to_numpy() - usual
    mean, n = np.full(len(df), np.nan), np.zeros(len(df))
    for idx in df.groupby(["service_date", "route", "direction_id"]).indices.values():
        sort = np.argsort(a_ns[idx], kind="stable")
        a, csum = a_ns[idx][sort], np.concatenate([[0.0], np.cumsum(resid[idx][sort])])
        hi = np.searchsorted(a, t_ns[idx], "left")   # the bus itself has actual > t_pred unless very early; then it is excluded below
        own = a_ns[idx] < t_ns[idx]
        total, k = csum[hi] - np.where(own, resid[idx], 0), hi - own
        n[idx] = k
        mean[idx] = np.where(k > 0, total / np.maximum(k, 1), np.nan)
    return mean, n
