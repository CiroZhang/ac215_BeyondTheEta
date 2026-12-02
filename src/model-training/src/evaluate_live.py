"""Grades the live model on real buses: logged predictions vs the arrivals MBTA later published.

The model service logs every stop it predicts (model-deploy, predlog.py) to the bucket's prediction-logs/. Once a month
the pipeline's new snapshot contains the actual arrivals for the month before, so each logged prediction can be graded:
- departure stops: matched to the bus with the same route, direction, stop and timetable time (within a minute);
- arrival stops: the same bus (trip) at the destination stop, since their scheduled time was only an estimate.
Reports MAE (predicted vs actual time) and how often the actual time fell inside the 80% range, overall and per forest,
next to what the test days promised (the model's metrics.json), so drift shows up.

Run (from src/model-training):
  uv run python src/evaluate_live.py --log-dir ../../data/prediction-logs --out ../../data/pipeline-runs/local/live_eval.json
"""
import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from features import load_snapshot
from train_live import log_to_wandb

KEYS = ["route", "direction_id", "stop_id"]


# What it does: Walks the log folder, reads every JSON line (one per predicted stop) into one table, and turns the
#   times and the two ends of the range into timestamps. Returns an empty table if nothing has been logged yet.
# In the project: Step 1 of main(). The records were written by model-deploy's predlog.py for every /predict call,
#   into the bucket's prediction-logs/ folder.
def read_logs(log_dir: Path) -> pd.DataFrame:
    rows = [json.loads(line) for f in sorted(log_dir.rglob("*.jsonl")) for line in f.read_text().splitlines() if line]
    if not rows:
        return pd.DataFrame()
    logs = pd.DataFrame(rows)
    for col in ["scheduled", "predicted", "asked_at"]:
        logs[col] = pd.to_datetime(logs[col], utc=True, format="ISO8601")
    logs["low"] = pd.to_datetime(logs["range"].str[0], utc=True, format="ISO8601")
    logs["high"] = pd.to_datetime(logs["range"].str[1], utc=True, format="ISO8601")
    return logs


# What it does: Finds the real time for each logged stop: a departure is matched to the bus on the same route,
#   direction and stop scheduled within a minute of it; an arrival is matched through the same trip as its departure.
#   Returns the logged rows with the actual time added.
# In the project: Step 2 of main(). This is how the served model is graded on real riders' buses, not only on held-out
#   test days.
def match(logs: pd.DataFrame, actual: pd.DataFrame) -> pd.DataFrame:
    actual = actual[KEYS + ["service_date", "half_trip_id", "scheduled", "actual"]].rename(
        columns={"scheduled": "scheduled_actual_table"})
    dep = logs[logs["leg"] == "departure"].sort_values("scheduled")
    dep = pd.merge_asof(dep, actual.sort_values("scheduled_actual_table"), left_on="scheduled",
                        right_on="scheduled_actual_table", by=KEYS, direction="nearest",
                        tolerance=pd.Timedelta(minutes=1)).dropna(subset=["actual"])
    trips = dep[["request_id", "trip_index", "service_date", "half_trip_id"]]
    arr = logs[logs["leg"] == "arrival"].merge(trips, on=["request_id", "trip_index"])
    arr = arr.merge(actual.drop(columns="scheduled_actual_table"), on=KEYS + ["service_date", "half_trip_id"])
    return pd.concat([dep.drop(columns="scheduled_actual_table"), arr], ignore_index=True)


# What it does: For a group of graded predictions: how many predictions and buses, the MAE, the % of buses inside the
#   80% range, the average range width, and the mean error (positive means we predicted later than the bus came).
# In the project: main() calls it overall and split by forest, live status, departure/arrival and model version; those
#   tables make up live_eval.json.
def summarize(g: pd.DataFrame) -> dict:
    error = (g["predicted"] - g["actual"]).dt.total_seconds() / 60
    inside = (g["actual"] >= g["low"]) & (g["actual"] <= g["high"])
    return {"predictions": int(len(g)), "buses": int(g.drop_duplicates(KEYS + ["scheduled"]).shape[0]),
            "mae_min": round(float(error.abs().mean()), 3), "cover_%": round(float(100 * inside.mean()), 1),
            "width_min": round(float(((g["high"] - g["low"]).dt.total_seconds() / 60).mean()), 2),
            "mean_error_min": round(float(error.mean()), 3)}  # > 0: we predicted later than the bus came


# What it does: Runs the grading step: loads the newest snapshot (what the buses really did) and the prediction logs,
#   grades every prediction on a day MBTA has published, counts the ones it can't grade yet, adds the test-day numbers
#   the live model promised, and writes the report.
# In the project: What the pipeline's evaluate_live step runs each month, alongside training. live_eval.json shows
#   whether the served model does as well on real buses as it did on its test days.
# When the live model is getting worse on real buses: the rules alerts() checks, on forests with enough graded stops.
MIN_GRADED = 200       # fewer graded stops than this: too few to judge
MIN_COVER = 70.0       # % of real buses inside the 80% range (it promised about 80)
MAE_SLACK_MIN = 1.0    # minutes the MAE may exceed what the model scored on its test days
MAX_BIAS_MIN = 2.0     # minutes the mean error may lean early or late


# What it does: Compares the graded predictions with the alert rules above: per forest, coverage under 70% or MAE more
#   than 1 min worse than promised on its test days; overall, predictions leaning more than 2 min early or late.
# In the project: main() adds the result to live_eval.json and logs each alert as an ERROR line ("live_model_alert"),
#   which a Cloud Monitoring log-based alert emails on; an empty list means the live model behaves as promised.
def alerts(report: dict) -> list[dict]:
    found = []
    promised = report.get("promised_on_test_days", {})
    for forest, s in report.get("by_forest", {}).items():
        if s["predictions"] < MIN_GRADED:
            continue
        if s["cover_%"] < MIN_COVER:
            found.append({"forest": forest, "rule": "coverage", "value": s["cover_%"], "limit": MIN_COVER})
        mae_limit = (promised.get(forest) or {}).get("mae_min")
        if mae_limit is not None and s["mae_min"] > mae_limit + MAE_SLACK_MIN:
            found.append({"forest": forest, "rule": "mae", "value": s["mae_min"], "limit": round(mae_limit + MAE_SLACK_MIN, 3)})
    overall = report.get("overall")
    if overall and overall["predictions"] >= MIN_GRADED and abs(overall["mean_error_min"]) > MAX_BIAS_MIN:
        found.append({"forest": "all", "rule": "bias", "value": overall["mean_error_min"], "limit": MAX_BIAS_MIN})
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "../../data"))
    parser.add_argument("--log-dir", required=True)
    parser.add_argument("--out", required=True, help="the report (JSON)")
    parser.add_argument("--current-dir", default="", help="live model folder, for the test-day numbers it promised")
    args = parser.parse_args()

    snapshot_id, df = load_snapshot(Path(args.data_dir))
    last_day = df["service_date"].max()
    logs = read_logs(Path(args.log_dir))
    report = {"snapshot_id": snapshot_id, "actuals_through": f"{last_day:%Y-%m-%d}", "logged_stops": int(len(logs))}
    if len(logs):
        logs = logs[logs["model"] == "live_forest"]
        in_range = logs["scheduled"] < (last_day + pd.Timedelta(days=1, hours=8)).tz_localize("America/New_York")
        report["not_gradable_yet"] = int((~in_range).sum())  # buses after the published data ends
        graded = match(logs[in_range], df)
        report["graded_stops"] = int(len(graded))
        report["unmatched"] = int(in_range.sum() - len(graded))  # cancelled buses, stops MBTA didn't record, ...
        if len(graded):
            report["overall"] = summarize(graded)
            for col in ["forest", "live_status", "leg", "model_version"]:
                report[f"by_{col}"] = {str(k): summarize(g) for k, g in graded.groupby(graded[col].fillna("none"))}
    metrics_path = Path(args.current_dir) / "metrics.json" if args.current_dir else None
    if metrics_path and metrics_path.exists():
        test = json.loads(metrics_path.read_text()).get("test", {})
        report["promised_on_test_days"] = {k: {m: v.get(m) for m in ("mae_min", "cover_%", "width_min")}
                                           for k, v in test.items()}

    report["alerts"] = alerts(report)
    for a in report["alerts"]:  # one line per alert, for the Cloud Logging alert policy
        print(json.dumps({"severity": "ERROR", "event": "live_model_alert", **a}, default=float))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, default=float))
    print(json.dumps(report, indent=2, default=float))
    if report.get("graded_stops"):
        log_to_wandb({"snapshot_id": snapshot_id, "job": "live-evaluation"},
                     {"decision": {"checks": []}, "live_evaluation": report})


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
