"""Unit tests for clean.py, each on a few hand-made rows where the right answer is known."""
import math

import pandas as pd
import pytest

from beyond_eta_data.clean import add_times, apply_rules, check_clock, normalize_route, raw_clock, read_month


def raw_rows(service_date, scheduled, actual, headway=None):
    """Raw-format rows, as read_month returns them (times still on the 1900 dummy date)."""
    n = len(scheduled)
    return pd.DataFrame({
        "service_date": [service_date] * n,
        "route_id": ["66"] * n,
        "scheduled": scheduled,
        "actual": actual,
        "headway": headway if headway is not None else [None] * n,
        "scheduled_headway": [None] * n,
    })


# What it checks: route ids like "01" and " 66 " become "1" and "66".
# Why it matters: otherwise padded ids wouldn't match our route list and those buses would vanish from training data.
def test_normalize_route_strips_padding():
    assert normalize_route("01") == "1"
    assert normalize_route(" 66 ") == "66"
    assert normalize_route("1") == "1"


# What it checks: read_month keeps only our routes ("01" counts as route 1) and keeps stop ids as text.
# Why it matters: other routes would bloat the data, and numeric stop ids would lose leading zeros and break joins.
def test_read_month_keeps_only_our_routes(tmp_path):
    csv = tmp_path / "month.csv"
    csv.write_text(
        "service_date,route_id,direction_id,half_trip_id,stop_id,time_point_id,time_point_order,"
        "point_type,standard_type,scheduled,actual,scheduled_headway,headway\n"
        "2025-10-15,01,Inbound,1,64,nubn,1,Startpoint,Headway,1900-01-01T12:00:00Z,1900-01-01T12:01:00Z,,\n"
        "2025-10-15,23,Inbound,2,64,abc,1,Startpoint,Schedule,1900-01-01T12:00:00Z,1900-01-01T12:01:00Z,,\n"
    )
    df = read_month(csv, ["1", "66"])
    assert df["route"].tolist() == ["1"]  # "01" matched route 1; route 23 dropped
    assert df["stop_id"].tolist() == ["64"]  # ids stay text


# What it checks: a bus at 00:30 on the raw clock lands on the next day, with the right delay, hour and weekday.
# Why it matters: late-night buses would be a day off, giving the model wrong hour and weekday features.
def test_add_times_rolls_past_midnight_to_next_day():
    # a late bus on the Oct 1 service date: 00:30 on the raw clock is stored on 1900-01-02
    df = add_times(raw_rows("2025-10-01", ["1900-01-02T00:30:00Z"], ["1900-01-02T00:35:00Z"]))
    assert df["actual"][0] == pd.Timestamp("2025-10-02 04:35", tz="UTC")  # 00:35 EDT = 04:35 UTC
    assert df["delay_min"][0] == 5
    assert df["hour"][0] == 0  # 12:30 AM Boston time
    assert df["day_of_week"][0] == 3  # Thursday, though its service_date is Wednesday


# What it checks: raw times are Boston wall-clock time: noon raw is noon in both January (EST) and October (EDT).
# Why it matters: a fixed UTC-5 clock would put every summer bus an hour late, and the model would learn wrong times.
def test_add_times_raw_clock_is_boston_time_with_daylight_saving():
    # The raw clock is Boston wall-clock time: 12:00 raw is noon in January (EST) and in October (EDT).
    # Route 1's first bus is 04:37 on the raw clock all year, and MBTA's timetables say 04:37 local in
    # both seasons; a fixed UTC-5 clock would make it 05:37 in summer.
    october = add_times(raw_rows("2025-10-15", ["1900-01-01T12:00:00Z"], ["1900-01-01T12:00:00Z"]))
    january = add_times(raw_rows("2025-01-15", ["1900-01-01T12:00:00Z"], ["1900-01-01T12:00:00Z"]))
    assert october["hour"][0] == 12 and october["scheduled"][0] == pd.Timestamp("2025-10-15 16:00", tz="UTC")
    assert january["hour"][0] == 12 and january["scheduled"][0] == pd.Timestamp("2025-01-15 17:00", tz="UTC")


# What it checks: months published in true UTC (2026-01) are read as UTC, so 09:37 raw becomes the 04:37 AM bus.
# Why it matters: reading a UTC month as Boston time would shift a whole month of buses by five hours.
def test_add_times_utc_months():
    # January 2026 is published in true UTC: 09:37 raw is the 04:37 AM bus
    df = add_times(raw_rows("2026-01-15", ["1900-01-01T09:37:00Z"], ["1900-01-01T09:40:00Z"]), clock="utc")
    assert df["hour"][0] == 4 and df["delay_min"][0] == 3
    assert raw_clock("2026-01") == "utc" and raw_clock("2025-07") == "local"


# What it checks: a bus at 01:30 on Nov 2, 2025 (an hour that happens twice) gets no scheduled time.
# Why it matters: guessing the wrong 01:30 would give that bus a delay an hour off.
def test_add_times_daylight_saving_hour_that_happens_twice_is_dropped():
    # Nov 2, 2025: 01:30 happens twice in Boston, so that bus can't be placed; apply_rules drops it
    df = add_times(raw_rows("2025-11-02", ["1900-01-01T01:30:00Z", "1900-01-01T05:00:00Z"],
                            ["1900-01-01T01:31:00Z", "1900-01-01T05:01:00Z"]))
    assert df["scheduled"].isna().tolist() == [True, False]


def weekday_firsts(first_clock: str, clock: str = "local") -> pd.DataFrame:
    """Two buses on each of 6 weekdays in Oct 2025, the first at first_clock (raw clock)."""
    days = ["2025-10-13", "2025-10-14", "2025-10-15", "2025-10-16", "2025-10-17", "2025-10-20"]
    frames = [add_times(raw_rows(d, [f"1900-01-01T{first_clock}:00Z", "1900-01-01T12:00:00Z"],
                                 [f"1900-01-01T{first_clock}:00Z", "1900-01-01T12:00:00Z"]), clock) for d in days]
    return pd.concat(frames, ignore_index=True)


# What it checks: a month whose first weekday bus is 04:37 Boston time passes check_clock.
# Why it matters: a false alarm would stop the monthly pipeline on good data.
def test_check_clock_passes_a_month_on_the_right_clock():
    check_clock(weekday_firsts("04:37"), "2025-10")


# What it checks: a UTC month read as Boston time (first bus at 09:37) raises an error; read as UTC it passes.
# Why it matters: a month on the wrong clock would put every bus hours off and train the model on bad times.
def test_check_clock_stops_a_month_on_the_wrong_clock():
    # a UTC month read as Boston time: the 04:37 bus comes out at 09:37
    with pytest.raises(ValueError, match="09:37"):
        check_clock(weekday_firsts("09:37"), "2026-01")
    check_clock(weekday_firsts("09:37", clock="utc"), "2026-01")  # read on the right clock: fine


# What it checks: headway goes from seconds to minutes, and an early bus keeps a negative delay (-3), not clipped to 0.
# Why it matters: clipping early buses to zero would hide early departures and bias the model's delay predictions.
def test_add_times_converts_headway_to_minutes_and_keeps_early_buses_negative():
    df = add_times(raw_rows("2025-10-15", ["1900-01-01T12:10:00Z"], ["1900-01-01T12:07:00Z"],
                            headway=[600.0]))
    assert df["delay_min"][0] == -3  # early, not clipped to zero
    assert df["headway_min"][0] == 10


def cleaned_rows():
    """Rows as add_times returns them, covering every cleaning rule."""
    t = pd.Timestamp("2025-10-15 12:00", tz="UTC")
    rows = [
        # trip A: complete, second stop 3 minutes early
        ("66", "A", 1, t, 5.0, "Headway"),
        ("66", "A", 2, t - pd.Timedelta(minutes=3), 8.0, "Headway"),
        # trip B: no actual time at any stop (possibly cancelled)
        ("66", "B", 1, pd.NaT, None, "Headway"),
        ("66", "B", 2, pd.NaT, None, "Headway"),
        # trip C: one stop failed to register, plus an impossible 7-hour gap
        ("1", "C", 1, t, 420.0, "Headway"),
        ("1", "C", 2, pd.NaT, None, "Headway"),
        # trip D: a schedule route really running 75 minutes after the previous bus
        ("70", "D", 1, t, 75.0, "Schedule"),
        # no trip id
        ("1", None, 1, t, None, "Headway"),
    ]
    df = pd.DataFrame(rows, columns=["route", "half_trip_id", "time_point_order", "actual",
                                     "headway_min", "standard_type"])
    df["service_date"] = pd.Timestamp("2025-10-15")
    df["scheduled"] = t
    # trip E: scheduled in the hour that happens twice when daylight saving ends (add_times gives NaT)
    unclear = df.iloc[[0]].assign(route="86", half_trip_id="E", scheduled=pd.NaT)
    # trip A's first row repeated exactly
    return pd.concat([df, df.iloc[[0]], unclear], ignore_index=True)


# What it checks: apply_rules drops duplicates, unclear DST times, missing trip ids and actuals, and counts each.
# Why it matters: the manifest counts are how we spot bad data; wrong counts would hide a broken month.
def test_apply_rules_counts_every_rule():
    df, counts, trips_by_route = apply_rules(cleaned_rows())
    assert counts == {
        "rows_in": 10,
        "dropped_duplicates": 1,
        "dropped_unclear_dst_time": 1,  # trip E
        "dropped_missing_trip_id": 1,
        "dropped_trips_with_no_actual": 2,
        "dropped_missing_actual": 1,
        "headway_over_60_min_blanked": 1,  # trip C only; trip D's gap is real
        "rows_out": 4,
    }
    assert trips_by_route == {"1": {"trips": 1, "trips_with_no_actual": 0},
                              "66": {"trips": 2, "trips_with_no_actual": 1},
                              "70": {"trips": 1, "trips_with_no_actual": 0}}


# What it checks: early buses and real 75-min schedule gaps are kept; a 7-hour headway is blanked but its row is kept.
# Why it matters: dropping good rows would shrink training data, and fake 7-hour waits would skew headway features.
def test_apply_rules_keeps_early_buses_and_rows_with_blanked_gaps():
    df, _, _ = apply_rules(cleaned_rows())
    assert df["actual"].notna().all()
    assert set(df["half_trip_id"]) == {"A", "C", "D"}
    trip_c = df[df["half_trip_id"] == "C"]
    assert len(trip_c) == 1 and math.isnan(trip_c["headway_min"].iloc[0])  # row kept, gap blanked
    assert df.loc[df["half_trip_id"] == "D", "headway_min"].iloc[0] == 75  # schedule gap kept
    assert len(df[df["half_trip_id"] == "A"]) == 2  # early stop kept


# What it checks: one route starting early (03:00) doesn't stop a right-clock month: it uses the median route.
# Why it matters: one odd early route would otherwise block a good month, while a wrong-clock month is still caught.
def test_check_clock_uses_the_typical_route_not_the_earliest():
    early = weekday_firsts("03:00").assign(route="109")
    usual = [weekday_firsts("04:37").assign(route=r) for r in ("1", "66", "70")]
    check_clock(pd.concat([early, *usual], ignore_index=True), "2025-10")
    wrong = pd.concat([weekday_firsts("09:37").assign(route=r) for r in ("1", "66", "70")], ignore_index=True)
    with pytest.raises(ValueError, match="09:37"):
        check_clock(wrong, "2026-01")
