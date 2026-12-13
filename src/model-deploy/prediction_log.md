# Prediction log

Every `POST /predict` on the model service writes a log of what it predicted, so `evaluate_live.py` can later grade
it against the arrivals the MBTA publishes. Code: [`src/beyond_eta_model/predlog.py`](src/beyond_eta_model/predlog.py).

## Where to find it

| Where | What |
| --- | --- |
| **Cloud Run → `model` → Observability → Logs** | One stdout line per request: `{"event": "predictions", "records": [...]}`. Type `predictions` in the search box; click **›** on a line, then open `jsonPayload → records`. |
| **Logs Explorer** | Filter: `resource.labels.service_name="model"` and `jsonPayload.event="predictions"` |
| **Cloud Storage → `beyond-the-eta-ml/prediction-logs/date=YYYY-MM-DD/`** | One `<HHMMSS>-<request_id>.jsonl` file per request, one record per line. This is what `evaluate_live.py` reads. |
| Locally (`docker compose up model`) | `data/prediction-logs/`, and the container's stdout |

The file is written only when `PREDICTION_LOG_DIR` is set; stdout always gets the line. A failed write is logged and
never affects the prediction.

## Records

One record per predicted stop, so **2 per bus**: `departure` (where the rider gets on) then `arrival` (where they get
off). A request for N buses gives 2N records, all with the same `request_id`.

| Field | Meaning |
| --- | --- |
| `request_id` | 12-character ID shared by every record of one request (also in the file name) |
| `asked_at` | When the prediction was made (Boston time, ISO 8601) |
| `trip_index` | Which bus of the request: 0, 1, ... |
| `leg` | `"departure"` or `"arrival"` |
| `route` | MBTA route, e.g. `"66"` |
| `direction_id` | `"Outbound"` or `"Inbound"` |
| `stop_id` | The stop this record is for (`start_id` for departure, `end_id` for arrival) |
| `start_id`, `end_id` | The bus's boarding and get-off stops from the request |
| `mbta_trip_id` | The MBTA trip, when the live data found it (`null` otherwise) |
| `scheduled` | Timetable time at this stop. For `arrival` it is estimated from usual ride times. |
| `predicted` | `scheduled` + `delay_min`: the predicted time (median) |
| `range` | `[low, high]`: the 80% range as times |
| `delay_min` | Predicted minutes late (median); negative means early |
| `low_min`, `high_min` | The 80% range as minutes late |
| `model` | Always `"live_forest"` |
| `model_version` | The model folder that answered (pipeline run ID or snapshot ID) |
| `forest` | Which forest answered: `"5"`, `"15"`, `"30"` (minutes ahead) or `"none"` (no live data) |
| `minutes_ahead` | Minutes from `asked_at` to `scheduled` (0 if already past) |
| `live_status` | `"reading"` (live data used), `"not started"` (bus hasn't left its first stop) or `"unknown"` |
| `live` | The live reading used, or `null`: `live_trip_delay` (minutes the bus is late now), `live_trip_age_min` (age of that reading), `live_trip_stops_ago` (timepoints between the bus and this stop) |

`forest` and `live` are the raw values. `/predict`'s answer shows the same things as `"15 min ahead"` and
`bus_delay_min` / `reading_age_min` / `timepoints_away`.

## How it is graded

Once a month the pipeline's `evaluate_live` step matches each `departure` record with the actual bus (same route,
direction and stop, scheduled within 1 minute), then the `arrival` record with that bus at its stop. It writes
`gs://beyond-the-eta-ml/pipeline-runs/<run>/live_eval.json`: MAE, coverage of the 80% range and bias, overall and per
forest. The rules that raise a `live_model_alert` are in [`../pipeline/README.md`](../pipeline/README.md).
