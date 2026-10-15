"""Cleaning steps for the MBTA "Bus Arrival Departure Times" monthly CSVs.

One raw row is one bus at one timepoint stop on one trip.
"""
import pandas as pd

# Bump this whenever a cleaning rule changes, so the snapshot ID changes too.
# v2: raw times are a fixed UTC-5 clock (see RAW_CLOCK_TO_UTC), not UTC; the 60-minute gap
#     rule applies only to headway trips, since the new files also fill in headway on schedule trips.
CLEANING_VERSION = 2

COLUMNS = ["service_date", "route_id", "direction_id", "half_trip_id", "stop_id",
           "time_point_id", "time_point_order", "point_type", "standard_type",
           "scheduled", "actual", "scheduled_headway", "headway"]
TEXT_COLUMNS = ["route_id", "direction_id", "half_trip_id", "stop_id", "time_point_id",
                "point_type", "standard_type"]

LOCAL_TZ = "America/New_York"
DAY0 = pd.Timestamp("1900-01-01", tz="UTC")
# The 2025 files re-published on 2026-10-15 write times on a fixed UTC-5 clock (Eastern
# Standard Time all year, no daylight saving), even though the values end in "Z". We checked
# against the earlier, true-UTC copy: every month is exactly 5 hours behind it, summer or winter.
RAW_CLOCK_TO_UTC = pd.Timedelta(hours=5)
MAX_HEADWAY_MIN = 60  # longer gaps are time since a stop's last service period, not a wait


def normalize_route(route: str) -> str:
    """Route ids are zero-padded in the data ("01"), so strip leading zeros."""
    return route.strip().lstrip("0")


def read_month(path, routes: list[str], chunksize: int = 500_000) -> pd.DataFrame:
    """Read one monthly CSV, keeping only the given routes.

    Reads in chunks so a whole month of every route is never in memory at once.
    """
    kept = []
    for chunk in pd.read_csv(path, usecols=COLUMNS, dtype={c: str for c in TEXT_COLUMNS},
                             chunksize=chunksize):
        chunk["route"] = chunk["route_id"].str.strip().str.lstrip("0")
        kept.append(chunk[chunk["route"].isin(routes)])
    return pd.concat(kept, ignore_index=True)


def add_times(df: pd.DataFrame) -> pd.DataFrame:
    """Turn the raw time columns into real timestamps and derived features.

    scheduled/actual are times on a fixed UTC-5 clock, stored on a dummy date: 1900-01-01,
    or 1900-01-02 once past midnight on that clock. The real instant (in UTC) is
    service_date + (time - 1900-01-01) + 5 hours.
    """
    df["service_date"] = pd.to_datetime(df["service_date"])
    service_day = df["service_date"].dt.tz_localize("UTC")
    for col in ["scheduled", "actual"]:
        raw = pd.to_datetime(df[col], utc=True, format="ISO8601")
        df[col] = service_day + (raw - DAY0) + RAW_CLOCK_TO_UTC

    df["delay_min"] = (df["actual"] - df["scheduled"]).dt.total_seconds() / 60
    # hour and day as a rider sees them in Boston (handles EDT/EST);
    # a 12:30 AM bus counts as the next calendar day even though its service_date is the day before
    local = df["scheduled"].dt.tz_convert(LOCAL_TZ)
    df["hour"] = local.dt.hour
    df["day_of_week"] = local.dt.dayofweek  # 0 = Monday
    # headway columns are seconds since the previous bus at this stop
    df["headway_min"] = df["headway"] / 60
    df["scheduled_headway_min"] = df["scheduled_headway"] / 60
    return df.drop(columns=["route_id", "headway", "scheduled_headway"])


def apply_rules(df: pd.DataFrame) -> tuple[pd.DataFrame, dict, dict]:
    """Apply the cleaning rules in order.

    Returns the cleaned rows, how many rows each rule touched, and per-route trip
    counts (including trips with no recorded arrivals, which may be cancellations).
    Early buses are kept on purpose: for a rider, an early bus is a missed bus.
    """
    counts = {"rows_in": len(df)}

    before = len(df)
    df = df.drop_duplicates()
    counts["dropped_duplicates"] = before - len(df)

    # A handful of rows have no trip id, so they can't be linked to a trip.
    before = len(df)
    df = df[df["half_trip_id"].notna()]
    counts["dropped_missing_trip_id"] = before - len(df)

    # A trip with no actual time at any stop may be a cancelled bus or a tracking
    # failure; we can't tell which, so count these trips per route instead of hiding them.
    trip = ["service_date", "route", "half_trip_id"]
    trip_has_no_actual = df["actual"].isna().groupby([df[c] for c in trip]).transform("all")
    trips = df.drop_duplicates(trip)
    no_actual_trips = df[trip_has_no_actual].drop_duplicates(trip)
    trips_by_route = {
        route: {"trips": int(n),
                "trips_with_no_actual": int((no_actual_trips["route"] == route).sum())}
        for route, n in trips["route"].value_counts().sort_index().items()
    }
    counts["dropped_trips_with_no_actual"] = int(trip_has_no_actual.sum())
    df = df[~trip_has_no_actual]

    # Remaining missing actual times are single stops that failed to register.
    # Drop them rather than fill them in: the arrival time is what we're measuring.
    before = len(df)
    df = df[df["actual"].notna()]
    counts["dropped_missing_actual"] = before - len(df)

    # On headway trips, blank out impossible gaps but keep the row, since its arrival time is
    # still valid. Schedule trips (e.g. the 70) can really run more than an hour apart.
    too_long = (df["headway_min"] > MAX_HEADWAY_MIN) & (df["standard_type"] == "Headway")
    counts["headway_over_60_min_blanked"] = int(too_long.sum())
    df.loc[too_long, "headway_min"] = float("nan")

    counts["rows_out"] = len(df)
    df = df.sort_values(["service_date", "route", "half_trip_id", "time_point_order"])
    return df.reset_index(drop=True), counts, trips_by_route
