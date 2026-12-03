"""Unit tests for the pipeline's training and grading scripts, on small hand-made data."""
import json

import numpy as np
import pandas as pd

from evaluate_live import alerts, match, read_logs, summarize
from train_live import conformal_shift, gate, log_to_wandb


def scores(mae, cover):
    return {"mae_min": mae, "cover_%": cover, "width_min": 8.0, "rows": 1000}


def test_gate_promotes_a_model_that_is_as_good_and_well_calibrated():
    d = gate({"5": scores(2.10, 79.5), "none": scores(3.95, 79.0)}, {"5": scores(2.08, 77.0), "none": scores(4.5, 74.0)})
    assert d["promote"] and all(c["ok"] for c in d["checks"])  # 0.02 worse at 5 min is within the tolerance


def test_gate_keeps_the_live_model_when_a_forest_is_worse_or_off_80():
    worse = gate({"5": scores(2.20, 79.5)}, {"5": scores(2.10, 79.0)})
    assert not worse["promote"] and "MAE" in worse["checks"][0]["reasons"][0]
    off = gate({"5": scores(2.00, 74.0)}, None)
    assert not off["promote"] and "covers 74.0%" in off["checks"][0]["reasons"][0]


def test_conformal_shift_makes_the_range_hold_80_percent():
    rng = np.random.default_rng(0)
    y = rng.normal(0, 1, 5000)
    lo, hi = np.full_like(y, -0.5), np.full_like(y, 0.5)  # far too narrow: the shift must widen it
    shift = conformal_shift(lo, hi, y)
    assert 0.75 < shift < 0.85  # +-1.28 holds 80% of a standard normal
    assert abs(((y >= lo - shift) & (y <= hi + shift)).mean() - 0.8) < 0.01


def test_grading_matches_departures_by_time_and_arrivals_by_trip(tmp_path):
    t = pd.Timestamp("2026-10-20 12:15", tz="UTC")
    actual = pd.DataFrame({
        "route": ["1", "1", "1"], "direction_id": ["Inbound"] * 3, "stop_id": ["110", "187", "110"],
        "service_date": pd.Timestamp("2026-10-20"), "half_trip_id": ["A", "A", "B"],
        "scheduled": [t, t + pd.Timedelta(minutes=9), t + pd.Timedelta(minutes=12)],
        "actual": [t + pd.Timedelta(minutes=3), t + pd.Timedelta(minutes=14), t + pd.Timedelta(minutes=12)],
    })
    def rec(leg, stop, sched, pred, lo, hi):
        def iso(m):
            return (t + pd.Timedelta(minutes=m)).isoformat()
        return {"request_id": "r1", "trip_index": 0, "leg": leg, "route": "1", "direction_id": "Inbound",
                "stop_id": stop, "scheduled": iso(sched), "predicted": iso(pred), "range": [iso(lo), iso(hi)],
                "asked_at": iso(-60), "model": "live_forest", "forest": "none", "live_status": "unknown",
                "model_version": "v"}
    # departure at trip A's timetable time; the arrival's scheduled time is only an estimate (8 instead of 9)
    (tmp_path / "date=2026-10-20").mkdir()
    (tmp_path / "date=2026-10-20" / "r1.jsonl").write_text(
        json.dumps(rec("departure", "110", 0, 2, -1, 5)) + "\n" + json.dumps(rec("arrival", "187", 8, 11, 6, 13)) + "\n")
    graded = match(read_logs(tmp_path), actual)
    assert sorted(graded["half_trip_id"]) == ["A", "A"]  # both legs on trip A, not trip B
    s = summarize(graded)
    assert s["predictions"] == 2 and s["mae_min"] == 2.0  # |2-3| and |11-14| -> mean 2
    assert s["cover_%"] == 50.0  # 3 is inside [-1, 5]; 14 is outside [6, 13]


def fake_snapshot(root, snapshot_id="snap1", days=40):
    """A small snapshot shaped like the data step's output: 2 routes x 6 trips a day x 4 timepoints."""
    rng = np.random.default_rng(0)
    rows = []
    for day in pd.date_range("2026-03-02", periods=days):
        for route in ("1", "66"):
            for trip in range(6):
                late = rng.normal(2, 2)
                for order in range(1, 5):
                    sched = (day + pd.Timedelta(hours=7 + 2 * trip, minutes=10 * order)).tz_localize("America/New_York")
                    delay = late + order * 0.5 + rng.normal(0, 1)
                    rows.append({"service_date": day, "route": route, "direction_id": "Inbound",
                                 "half_trip_id": f"{route}-{day:%m%d}-{trip}", "stop_id": f"{route}-{order}",
                                 "time_point_order": order, "standard_type": "Schedule",
                                 "point_type": "Midpoint", "day_of_week": day.dayofweek,
                                 "scheduled": sched.tz_convert("UTC"),
                                 "actual": (sched + pd.Timedelta(minutes=delay)).tz_convert("UTC"), "delay_min": delay})
    out = root / "processed" / snapshot_id
    out.mkdir(parents=True)
    df = pd.DataFrame(rows)
    for col in ("scheduled", "actual"):
        df[col] = df[col].astype("datetime64[ns, UTC]")
    df.to_parquet(out / "stop_events.parquet")
    (root / "processed" / "LATEST").write_text(snapshot_id)


def run_train(monkeypatch, data, models, run_dir, current=""):
    import train_live
    monkeypatch.setattr("sys.argv", ["train_live.py", "--data-dir", str(data), "--models-root", str(models),
                                     "--run-dir", str(run_dir), "--current-dir", current, "--run-id", run_dir.name])
    monkeypatch.setattr(train_live, "PARAMS", {"n_estimators": 10, "min_samples_leaf": 5, "max_samples": 0.5})
    monkeypatch.delenv("WANDB_API_KEY", raising=False)
    monkeypatch.delenv("WANDB_SECRET", raising=False)
    train_live.main()
    return json.loads((run_dir / "decision.json").read_text())


def test_train_live_end_to_end_and_same_data_is_never_switched(tmp_path, monkeypatch):
    fake_snapshot(tmp_path / "data")
    first = run_train(monkeypatch, tmp_path / "data", tmp_path / "models", tmp_path / "run1")
    folder = tmp_path / "models" / "snap1" / "live_model" / "run1"
    meta = json.loads((folder / "live_forest.json").read_text())
    assert {f.name for f in folder.iterdir()} == {"live_forest.json", "metrics.json", "stop_lookup.json",
                                                   "ride_times.json"} | {
        f"live_forest_{n}.joblib" for n in ("5", "15", "30", "none")}
    assert meta["run_id"] == "run1" and meta["trained_through"] == "2026-04-10"
    assert first["live_model_dir"] is None and {c["forest"] for c in first["checks"]} == {"5", "15", "30", "none"}

    # the same snapshot again, with run1 live: whatever the scores, nothing new to switch to
    second = run_train(monkeypatch, tmp_path / "data", tmp_path / "models", tmp_path / "run2", current=str(folder))
    assert not second["promote"]
    assert any("same data snapshot" in r for c in second["checks"] for r in c["reasons"])
    assert json.loads((folder / "live_forest.json").read_text())["features_version"] == 2


# Same data but fixed training code (the live model has an older features_version): the guard lets it through.
def test_same_data_with_fixed_training_code_may_replace_the_live_model(tmp_path, monkeypatch):
    fake_snapshot(tmp_path / "data")
    run_train(monkeypatch, tmp_path / "data", tmp_path / "models", tmp_path / "run1")
    folder = tmp_path / "models" / "snap1" / "live_model" / "run1"
    meta = json.loads((folder / "live_forest.json").read_text())
    del meta["features_version"]  # like the model trained before the weekday fix
    (folder / "live_forest.json").write_text(json.dumps(meta))
    second = run_train(monkeypatch, tmp_path / "data", tmp_path / "models", tmp_path / "run2", current=str(folder))
    assert not any("same data snapshot" in r for c in second["checks"] for r in c.get("reasons", []))


def test_lookups_from_the_snapshot(tmp_path):
    from lookups import ride_times, stop_lookup
    fake_snapshot(tmp_path)
    df = pd.read_parquet(tmp_path / "processed" / "snap1" / "stop_events.parquet")
    stops, rides = stop_lookup(df), ride_times(df)
    assert stops["1|Inbound|1-2"]["time_point_order"] == 2 and stops["1|Inbound|1-2"]["point_type"] == "Midpoint"
    # timepoints are 10 min apart in the timetable; the first trip leaves timepoint 1 at 7:10 Boston time
    assert rides["1|Inbound|1-1|1-4"]["all"] == 30.0 and rides["1|Inbound|1-1|1-4"]["by_hour"]["7"] == 30.0
    assert "1|Inbound|1-4|1-1" not in rides  # only forward along the trip


# The weekday must reach the model as the same text the model service sends ("0" to "6"). The Nov 2025 - Oct 2026
# snapshot stores it as a float (2.0); as text that was "2.0", so the model served from Nov 28 saw every weekday as
# unknown. load_snapshot() now gives "0" to "6" whatever the snapshot's type.
def test_weekday_is_the_text_the_service_sends(tmp_path):
    from features import load_snapshot
    fake_snapshot(tmp_path)
    path = tmp_path / "processed" / "snap1" / "stop_events.parquet"
    df = pd.read_parquet(path)
    df["day_of_week"] = df["day_of_week"].astype("float64")  # like the real snapshot
    df.to_parquet(path)
    _, loaded = load_snapshot(tmp_path)
    assert set(loaded["day_of_week"]) <= {"0", "1", "2", "3", "4", "5", "6"}
    serving = pd.Series(pd.to_datetime(["2026-03-02 08:00"])).dt.dayofweek.astype(str)  # as predict.features() does
    assert serving[0] in set(loaded["day_of_week"])


def graded(predictions, cover, mae, mean_error=0.0):
    return {"predictions": predictions, "buses": predictions, "mae_min": mae, "cover_%": cover, "width_min": 8.0,
            "mean_error_min": mean_error}


# The live model behaves as it promised on its test days: no alert.
def test_no_alert_when_the_live_model_keeps_its_promise():
    report = {"promised_on_test_days": {"15": {"mae_min": 2.8}, "none": {"mae_min": 4.0}},
              "by_forest": {"15": graded(500, 78.0, 3.1), "none": graded(900, 79.5, 4.2)}, "overall": graded(1400, 79, 3.8, -0.4)}
    assert alerts(report) == []


# Coverage far under 80%, MAE well above what was promised, and predictions leaning early: each raises its alert.
# (The weekday bug of Nov 28 would have shown as all three.) Too few graded stops are not judged.
def test_alerts_when_predictions_get_worse():
    report = {"promised_on_test_days": {"15": {"mae_min": 2.8}, "none": {"mae_min": 4.0}},
              "by_forest": {"15": graded(500, 61.0, 4.6), "none": graded(900, 79.0, 4.1), "5": graded(20, 10.0, 9.0)},
              "overall": graded(1420, 70.0, 4.3, -3.4)}
    found = {(a["forest"], a["rule"]) for a in alerts(report)}
    assert found == {("15", "coverage"), ("15", "mae"), ("all", "bias")}


# W&B is optional: a key with a trailing newline (as `echo` saves it) is cleaned before W&B sees it, and W&B failing
# (a bad key, W&B down) only prints a note, never stops training.
def test_wandb_problems_never_stop_training(monkeypatch, capsys):
    import sys
    import types
    seen = {}

    def init(**kwargs):
        seen["key"] = __import__("os").environ["WANDB_API_KEY"]
        raise RuntimeError("W&B is down")

    monkeypatch.setitem(sys.modules, "wandb", types.SimpleNamespace(init=init))
    monkeypatch.setenv("WANDB_API_KEY", "abc123\n")
    log_to_wandb({}, {"decision": {"checks": []}})  # no exception
    assert seen["key"] == "abc123"
    assert "W&B logging failed" in capsys.readouterr().out


# A run on the same data as the live model has a "same data" check without scores: W&B still gets every forest's
# scores and the summary (it once stopped at that check).
def test_wandb_logs_a_same_data_run(monkeypatch):
    import sys
    import types
    logged = []
    run = types.SimpleNamespace(log=logged.append, summary={}, finish=lambda: None)
    monkeypatch.setitem(sys.modules, "wandb", types.SimpleNamespace(init=lambda **kwargs: run))
    monkeypatch.setenv("WANDB_API_KEY", "abc123")
    checks = [{"forest": "5", "ok": True, "new": {"mae_min": 2.2}, "live": {"mae_min": 2.3}},
              {"forest": "all", "ok": False, "reasons": ["same data snapshot and training code as the live model"]}]
    log_to_wandb({}, {"decision": {"checks": checks}})
    assert logged == [{"5/mae_min": 2.2, "5/live_mae_min": 2.3}, {}]
    assert run.summary["decision"]["checks"] == checks
