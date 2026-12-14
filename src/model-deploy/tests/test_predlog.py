"""The prediction log: one record per predicted stop, written where PREDICTION_LOG_DIR points (the bucket on Cloud Run)."""
import json

import pandas as pd

from beyond_eta_model import predict as predict_module
from beyond_eta_model.predict import predict

TRIP = {"route": "1", "start_id": "110", "stop_id": "187", "scheduled": "2026-10-20T08:15"}
NOW = pd.Timestamp("2026-10-19T12:00", tz="America/New_York")  # a day ahead: no MBTA call, no-live forest


# What it checks: A prediction writes one .jsonl file with departure and arrival records matching the rider's answer.
# Why it matters: The monthly pipeline grades the model from these records; without them we can't measure it.
def test_each_prediction_is_logged_to_the_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("PREDICTION_LOG_DIR", str(tmp_path))
    monkeypatch.setattr(predict_module.live, "weather_at", lambda when: None)
    out = predict([TRIP], now=NOW)[0]
    files = list((tmp_path / "date=2026-10-19").glob("*.jsonl"))
    assert len(files) == 1
    recs = [json.loads(line) for line in files[0].read_text().splitlines()]
    assert [r["leg"] for r in recs] == ["departure", "arrival"]
    dep = recs[0]
    # the same answer the rider got (the answer shows whole minutes, the log keeps the seconds)
    assert pd.Timestamp(dep["predicted"]).floor("min") == pd.Timestamp(out["departure"]["predicted"])
    assert pd.Timestamp(dep["range"][0]).floor("min") == pd.Timestamp(out["departure"]["range"][0])
    assert dep["forest"] == "none" and dep["live_status"] == "unknown"
    assert dep["model_version"] == out["model_version"] and dep["stop_id"] == "110"


# What it checks: If the log folder can't be written (a file is in the way), predict() still returns a prediction.
# Why it matters: A full or broken log bucket must never stop riders from getting their bus times.
def test_logging_problems_never_fail_a_prediction(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the log folder should be")
    monkeypatch.setenv("PREDICTION_LOG_DIR", str(blocker))
    monkeypatch.setattr(predict_module.live, "weather_at", lambda when: None)
    assert predict([TRIP], now=NOW)[0]["departure"]["predicted"]


# What it checks: Without PREDICTION_LOG_DIR, the records still go to stdout as one "predictions" JSON line.
# Why it matters: Cloud Logging reads stdout, so predictions stay on record even when no log folder is set.
def test_no_folder_means_stdout_only(monkeypatch, capsys):
    monkeypatch.delenv("PREDICTION_LOG_DIR", raising=False)
    monkeypatch.setattr(predict_module.live, "weather_at", lambda when: None)
    predict([TRIP], now=NOW)
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert json.loads(line)["event"] == "predictions"
