"""Cleaning steps for the MBTA "Bus Arrival Departure Times" monthly CSVs.

One raw row is one bus at one timepoint stop on one trip.
"""
import pandas as pd

# Bump this whenever a cleaning rule changes, so the snapshot ID changes too.
# v2: raw times are a fixed UTC-5 clock (see RAW_CLOCK_TO_UTC), not UTC; the 60-minute gap
#     rule applies only to headway trips, since the new files also fill in headway on schedule trips.
# v3: raw times are Boston wall-clock time, with daylight saving (v2 put every bus from March to
#     early November an hour late); a few months are in true UTC (RAW_CLOCK_UTC_MONTHS); every month
#     is checked against the known first bus (check_clock).
CLEANING_VERSION = 3

COLUMNS = ["service_date", "route_id", "direction_id", "half_trip_id", "stop_id",
           "time_point_id", "time_point_order", "point_type", "standard_type",
           "scheduled", "actual", "scheduled_headway", "headway"]
TEXT_COLUMNS = ["route_id", "direction_id", "half_trip_id", "stop_id", "time_point_id",
                "point_type", "standard_type"]

LOCAL_TZ = "America/New_York"
DAY0 = pd.Timestamp("1900-01-01", tz="UTC")
# The raw times end in "Z" but are Boston wall-clock time, daylight saving included. Evidence: route 1's
# first weekday bus is 04:37 on the raw clock every day of 2025, straight through both daylight-saving
# switches (Mar 9, Nov 2), and MBTA's own timetables say 04:37 local in winter and in summer (archived
# GTFS feed for 2025-07-15; the V3 API for 2026-11-30). A fixed UTC-5 clock would have moved it to 03:37
# in summer.
# Some months are published in true UTC instead (2026-01: first bus 09:37 on the raw clock). They are
# listed here, and check_clock() stops any month whose first buses don't land near 04:30-05:30 local.
RAW_CLOCK_UTC_MONTHS = {"2026-01"}
FIRST_BUS_LOCAL_MIN = (3 * 60 + 30, 6 * 60 + 30)  # median first weekday bus must fall in 03:30-06:30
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


def add_times(df: pd.DataFrame, clock: str = "local") -> pd.DataFrame:
    """Turn the raw time columns into real timestamps and derived features.

    scheduled/actual are clock times stored on a dummy date: 1900-01-01, or 1900-01-02 once past
    midnight. clock="local" (the usual case): Boston wall-clock time, so the real moment is
    service_date + (time - 1900-01-01), read as Boston time. clock="utc": the same, read as UTC
    (months in RAW_CLOCK_UTC_MONTHS). The one hour that happens twice when daylight saving ends,
    and the hour skipped when it starts, become NaT; apply_rules drops those rows.
    """
    if clock not in ("local", "utc"):
        raise ValueError(f"clock must be 'local' or 'utc', not {clock!r}")
    df["service_date"] = pd.to_datetime(df["service_date"])
    for col in ["scheduled", "actual"]:
        raw = pd.to_datetime(df[col], utc=True, format="ISO8601")
        wall = df["service_date"] + (raw - DAY0)  # naive: the date and clock time as written
        if clock == "utc":
            df[col] = wall.dt.tz_localize("UTC")
        else:
            df[col] = wall.dt.tz_localize(LOCAL_TZ, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")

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


def raw_clock(month: str) -> str:
    """Which clock a month's raw times are on ("2026-01" -> "utc"); see RAW_CLOCK_UTC_MONTHS."""
    return "utc" if month in RAW_CLOCK_UTC_MONTHS else "local"


def check_clock(df: pd.DataFrame, label: str) -> None:
    """Stop a month whose times came out on the wrong clock, before it reaches a snapshot.

    Uses each route's median first scheduled departure on weekdays, in Boston time, and then the
    median across routes: our routes typically start around 04:30-05:30, so a month read on the
    wrong clock (every route shifted by hours) lands far outside the window, while one route that
    starts unusually early can't trip it. Skipped for samples with fewer than 5 weekdays.
    """
    # minutes since midnight of the service day (late-night buses count towards the day they started)
    rows = df[df["scheduled"].notna()]
    day_start = rows["service_date"].dt.tz_localize(LOCAL_TZ)
    minutes = (rows["scheduled"].dt.tz_convert(LOCAL_TZ) - day_start).dt.total_seconds() / 60
    route = rows["route"] if "route" in rows else pd.Series("all", index=rows.index)
    first = minutes.groupby([route, rows["service_date"]]).min()
    first = first[first.index.get_level_values(1).dayofweek < 5]
    if first.index.get_level_values(1).nunique() < 5:
        return
    median = int(first.groupby(level=0).median().median())
    lo, hi = FIRST_BUS_LOCAL_MIN
    if not lo <= median <= hi:
        raise ValueError(
            f"{label}: the first weekday bus comes out at {median // 60:02d}:{median % 60:02d} Boston time, "
            f"outside {lo // 60:02d}:{lo % 60:02d}-{hi // 60:02d}:{hi % 60:02d}; its raw clock is probably not "
            f"{'UTC' if label in RAW_CLOCK_UTC_MONTHS else 'Boston time'} (see RAW_CLOCK_UTC_MONTHS in clean.py)")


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

    # A scheduled time in the hour that happens twice (or never) at a daylight-saving switch
    # can't be placed (add_times leaves it NaT); there are only a few late-night buses then.
    before = len(df)
    df = df[df["scheduled"].notna()]
    counts["dropped_unclear_dst_time"] = before - len(df)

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
