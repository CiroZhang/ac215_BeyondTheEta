"""Unit tests for clean.py, each on a few hand-made rows where the right answer is known."""
import math

import pandas as pd

from beyond_eta_data.clean import add_times, apply_rules, normalize_route, read_month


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


def test_normalize_route_strips_padding():
    assert normalize_route("01") == "1"
    assert normalize_route(" 66 ") == "66"
    assert normalize_route("1") == "1"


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


def test_add_times_rolls_past_midnight_to_next_day():
    # a late bus on the Oct 1 service date: 00:30 on the raw clock is stored on 1900-01-02
    df = add_times(raw_rows("2025-10-01", ["1900-01-02T00:30:00Z"], ["1900-01-02T00:35:00Z"]))
    assert df["actual"][0] == pd.Timestamp("2025-10-02 05:35", tz="UTC")  # raw clock + 5 h
    assert df["delay_min"][0] == 5
    assert df["hour"][0] == 1  # 05:30 UTC on Oct 2 = 1:30 AM Boston time (EDT)
    assert df["day_of_week"][0] == 3  # Thursday, though its service_date is Wednesday


def test_add_times_raw_clock_ignores_daylight_saving():
    # The raw clock is UTC-5 all year: it equals Boston time in winter (EST) and is one hour
    # behind it in summer (EDT). 12:00 raw = 17:00 UTC = 12 PM in January, 1 PM in October.
    october = add_times(raw_rows("2025-10-15", ["1900-01-01T12:00:00Z"], ["1900-01-01T12:00:00Z"]))
    january = add_times(raw_rows("2025-01-15", ["1900-01-01T12:00:00Z"], ["1900-01-01T12:00:00Z"]))
    assert october["hour"][0] == 13
    assert january["hour"][0] == 12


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
    # trip A's first row repeated exactly
    return pd.concat([df, df.iloc[[0]]], ignore_index=True)


def test_apply_rules_counts_every_rule():
    df, counts, trips_by_route = apply_rules(cleaned_rows())
    assert counts == {
        "rows_in": 9,
        "dropped_duplicates": 1,
        "dropped_missing_trip_id": 1,
        "dropped_trips_with_no_actual": 2,
        "dropped_missing_actual": 1,
        "headway_over_60_min_blanked": 1,  # trip C only; trip D's gap is real
        "rows_out": 4,
    }
    assert trips_by_route == {"1": {"trips": 1, "trips_with_no_actual": 0},
                              "66": {"trips": 2, "trips_with_no_actual": 1},
                              "70": {"trips": 1, "trips_with_no_actual": 0}}


def test_apply_rules_keeps_early_buses_and_rows_with_blanked_gaps():
    df, _, _ = apply_rules(cleaned_rows())
    assert df["actual"].notna().all()
    assert set(df["half_trip_id"]) == {"A", "C", "D"}
    trip_c = df[df["half_trip_id"] == "C"]
    assert len(trip_c) == 1 and math.isnan(trip_c["headway_min"].iloc[0])  # row kept, gap blanked
    assert df.loc[df["half_trip_id"] == "D", "headway_min"].iloc[0] == 75  # schedule gap kept
    assert len(df[df["half_trip_id"] == "A"]) == 2  # early stop kept
