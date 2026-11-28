"""Explore one month of MBTA bus arrival/departure data for our candidate routes.

Keeps routes 1, 66, 70 and 86, converts the UTC timestamps to Boston time, and
prints row counts, the headway vs. schedule mix, and delay/gap percentiles per
route. Saves data/delay_by_hour.png: median and 90th-percentile lateness for
schedule trips, and gap between buses for headway trips, by hour of day.

Run from the repo root:
    uv run --with pandas --with matplotlib python scripts/explore_month.py <month.csv>
"""
import sys

import matplotlib.pyplot as plt
import pandas as pd

path = sys.argv[1]  # one monthly CSV
cols = ["service_date", "route_id", "direction_id", "stop_id", "point_type",
        "standard_type", "scheduled", "actual", "headway"]
df = pd.read_csv(path, usecols=cols, dtype={"route_id": str, "stop_id": str})
print(df.shape)
print(df.head(3).T)

# route ids may be padded like "01", so normalize them
df["route"] = df["route_id"].str.strip().str.lstrip("0")
# keep only 1, 66, 70, and 86 routes
sub = df[df["route"].isin(["1", "66", "70", "86"])].copy()
print(sub["route"].value_counts())
print(pd.crosstab(sub["route"], sub["standard_type"]))  # headway vs schedule trips

# scheduled/actual are UTC times stored on a dummy date: 1900-01-01, or 1900-01-02
# once past midnight UTC. The real instant is service_date + (time - 1900-01-01).
day0 = pd.Timestamp("1900-01-01", tz="UTC")
service_day = pd.to_datetime(sub["service_date"]).dt.tz_localize("UTC")
for col in ["scheduled", "actual"]:
    sub[col] = service_day + (pd.to_datetime(sub[col], utc=True) - day0)
print("share of rows missing actual:", round(sub["actual"].isna().mean(), 3))

sub["delay_min"] = (sub["actual"] - sub["scheduled"]).dt.total_seconds() / 60
# local Boston hour (handles EDT/EST); hour from the raw UTC column would be 4-5 h off
sub["hour"] = sub["scheduled"].dt.tz_convert("America/New_York").dt.hour
sub["headway_min"] = sub["headway"] / 60  # seconds since the previous bus at this stop

sched = sub[sub["standard_type"].str.lower() == "schedule"]
hw = sub[sub["standard_type"].str.lower() == "headway"]
print(sched.groupby("route")["delay_min"].describe(percentiles=[0.1, 0.5, 0.9]))
print(hw.groupby("route")["headway_min"].describe(percentiles=[0.1, 0.5, 0.9]))

# schedule trips are judged by lateness, headway trips by the gap between buses
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4))
sched.groupby("hour")["delay_min"].quantile([0.5, 0.9]).unstack().plot(ax=ax1, marker="o")
ax1.set_xlabel("Scheduled hour (Boston time)")
ax1.set_ylabel("Minutes late")
ax1.set_title("Schedule trips: typical (p50) vs bad (p90) delay")
hw.groupby("hour")["headway_min"].quantile([0.5, 0.9]).unstack().plot(ax=ax2, marker="o")
ax2.set_xlabel("Scheduled hour (Boston time)")
ax2.set_ylabel("Minutes since previous bus")
ax2.set_title("Headway trips: typical (p50) vs bad (p90) gap")
plt.savefig("data/delay_by_hour.png", dpi=150, bbox_inches="tight")
print("saved data/delay_by_hour.png")
