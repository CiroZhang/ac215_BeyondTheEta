"""Prediction log: every stop the service predicts, so its error and coverage can be measured on real buses.

One record per stop (where you get on, where you get off) with what the model said: predicted time, 80% range,
which forest answered, the live reading. Records go to stdout as one JSON line per request (Cloud Logging shows them),
and, when PREDICTION_LOG_DIR is set, to a file there: on Cloud Run that folder is the bucket's prediction-logs/,
mounted into the service. The monthly pipeline (model-training/evaluate_live.py) matches them with the actual
arrivals MBTA publishes. Writing never fails a prediction: a problem is logged and the answer still goes out.
"""
import json
import logging
import os
import uuid
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)


# Builds one record per predicted stop: the request, the bus, what the model said and why (forest, live reading).
# Called by predict.predict() with the same lists it used to build the answer (start, stop, start, stop, ...).
def records(trips: list[dict], events: list[dict], low_mid_high: np.ndarray, inputs: list[dict], model: str,
            version: str, now: pd.Timestamp) -> list[dict]:
    request_id = uuid.uuid4().hex[:12]
    out = []
    for i, (event, (low, mid, high), extra) in enumerate(zip(events, low_mid_high, inputs)):
        t = event["scheduled"]
        out.append({
            "request_id": request_id, "asked_at": now.isoformat(timespec="seconds"),
            "trip_index": i // 2, "leg": "departure" if i % 2 == 0 else "arrival",
            "route": event["route"], "direction_id": event["direction_id"], "stop_id": event["stop_id"],
            # departure: the timetable time the rider sent; arrival: estimated from usual ride times
            "scheduled": t.isoformat(timespec="seconds"),
            "predicted": (t + pd.Timedelta(minutes=float(mid))).isoformat(timespec="seconds"),
            "range": [(t + pd.Timedelta(minutes=float(v))).isoformat(timespec="seconds") for v in (low, high)],
            "delay_min": round(float(mid), 3), "low_min": round(float(low), 3), "high_min": round(float(high), 3),
            "model": model, "model_version": version, "forest": extra.get("forest"),
            "minutes_ahead": round(extra["minutes_ahead"], 2) if "minutes_ahead" in extra else None,
            "live_status": extra.get("status"), "live": extra.get("live"), "mbta_trip_id": extra.get("trip_id"),
            "start_id": str(trips[i // 2]["start_id"]), "end_id": str(trips[i // 2]["stop_id"]),
        })
    return out


# Writes the records: one JSON line to stdout, and a .jsonl file under PREDICTION_LOG_DIR/date=YYYY-MM-DD/ if set.
# A new file per request, so copies of the service running at the same time never write to the same file.
def write(recs: list[dict]) -> None:
    if not recs:
        return
    try:
        print(json.dumps({"event": "predictions", "records": recs}), flush=True)
        log_dir = os.environ.get("PREDICTION_LOG_DIR", "")
        if log_dir:
            asked = pd.Timestamp(recs[0]["asked_at"])
            folder = Path(log_dir) / f"date={asked:%Y-%m-%d}"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{asked:%H%M%S}-{recs[0]['request_id']}.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in recs))
    except Exception as e:  # noqa: BLE001 - logging must never fail a prediction
        log.warning("could not write the prediction log: %s", e)
