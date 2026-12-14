# Model Deploy

Serves the bus-delay models: when a bus will reach a stop, with an 80% range, for 30 MBTA bus routes (1, 8, 15, 19, 38, 39, 43, 44, 47, 57, 60, 64, 65, 66, 68, 69, 70, 71, 73, 74, 75, 77, 78, 83, 85, 86, 87, 91, 96 and 109). By default
it uses **live data**: how late the bus is right now (MBTA V3 API), with one quantile forest per horizon. It also returns the
weather forecast for that hour (Open-Meteo). The models are trained in [`../model-training`](../model-training/README.md)
(`live_model.ipynb`, then monthly by the [pipeline](../pipeline/README.md) with `train_live.py`). The live model is **not
in the image**: the service loads it from a folder (`LIVE_MODEL_DIR`, the bucket on Cloud Run), and it logs every
prediction so the pipeline can grade it on real buses.

## Where everything is
| File | What it is |
|---|---|
| `src/beyond_eta_model/serve.py` | The API (FastAPI): `POST /predict`, `GET /health`, `GET /health/dependencies` |
| `src/beyond_eta_model/predict.py` | Turns a trip into model inputs, picks the forest, returns times and ranges |
| `src/beyond_eta_model/live.py` | Live inputs: finds today's MBTA trip and where its bus is now; weather forecast |
| `src/beyond_eta_model/predlog.py` | The prediction log: one record per predicted stop (see [Prediction log](#prediction-log)) |
| a live model folder: `live_forest_{5,15,30,none}.joblib` + `live_forest.json` | The four served forests (~90 MB each) and their settings (feature order, conformal shift per forest, horizon rule, version). **Not in git or the image** (see [The live model](#the-live-model)) |
| in the model folder: `stop_lookup.json`, `ride_times.json` | Stop details (timepoint order, stop type) and usual scheduled ride times between timepoints, built by `train_live.py` (`../model-training/lookups.py`) from the same snapshot as the forests, so they switch together |
| `weights/` | Not in git or the image: a model folder you download to run locally (`LIVE_MODEL_DIR` defaults to it) |
| `tests/` | Prediction, API, health and live-data tests, offline (MBTA and weather are faked). `tests/fixtures/model/` holds the first model's settings and lookup tables; `conftest.py` adds small stand-in forests when no real model folder is in `weights/` |
| `.gcloudignore`, `.dockerignore` | Keep a downloaded live model out of the image |
| `Dockerfile` | Container that runs the API on port 8001 |

## How a prediction is made
For each stop of a trip (where you get on, where you get off):

1. **Minutes ahead** = the bus's scheduled time at that stop minus now.
2. **Live reading** (only up to 30 min ahead, and only today): the service finds the MBTA trip scheduled at your stop at that
   time, finds its bus, and works out three inputs, as in training:
   - `live_trip_delay`: how late the bus is now (its last update minus the scheduled time where it is);
   - `live_trip_age_min`: how old that reading is;
   - `live_trip_stops_ago`: how many timepoints the bus still has to pass before your stop.
3. **Which forest:** the next horizon up: ≤ 5 min → 5-min forest, ≤ 15 → 15, ≤ 30 → 30. Beyond 30 min, or when no reading
   could be made, the forest without live data. A live forest is also used when MBTA confirms the trip has not started yet
   (no bus on it and its first stop still ahead); a failed reading is never treated as "not started".
4. **Prediction and range:** the forest's 100 trees each give one real past delay of a similar bus; the median is the
   prediction and the 10th to 90th percentile, shifted by the calibrated amount in `live_forest.json`, the 80% range.

Why these choices (test-day scores, the 60-min forest that is trained but not served, why the next horizon up):
`../../research/model/live_model.ipynb` and `../../research/model/logs/live_model_log.txt`.

The live model (30 routes, since Dec 2; pipeline run `1039674624444465152`), on its random held-out test days:

| Forest | Served for | MAE (min) | Inside 80% range | Width (min) |
| --- | --- | --- | --- | --- |
| 5 min ahead | ≤ 5 min | 2.25 | 79.7% | 7.0 |
| 15 min ahead | 6–15 min | 2.92 | 79.6% | 9.1 |
| 30 min ahead | 16–30 min | 3.50 | 79.4% | 10.8 |
| No live data | > 30 min, another day, no reading | 3.71 | 79.2% | 11.4 |

The first live model (4 routes, Nov 12 to Dec 2) scored 2.07 / 2.72 / 3.46 / 3.88 on its 91 test days, where the
Milestone 2 random forest scores 4.06. If MBTA or the weather service is slow or down, the
prediction still comes back (without live data, or with `"weather": null`) and the problem is logged.

## Health checks and failure cases
The service depends on two outside APIs it doesn't control, MBTA V3 (live bus positions) and Open-Meteo (forecast). Neither
is needed to answer, so neither can take the service down:

- **`GET /health`** answers from memory, with no outside calls, so it is fast enough for Docker Compose and the pipeline's
  promote step. Besides `model_version` it reports, per outside API, what the last real call did: `ok`, `last_ok`,
  `last_error`, `failures_in_a_row`, `latency_ms`, `paused`. `status` is `"degraded"` (still HTTP 200) when the last call
  to either failed. Each Cloud Run copy keeps its own record.
- **`GET /health/dependencies`** calls both once, now (`/routes/1` and the forecast), and reports whether each answered
  and how fast. For checking by hand or from an uptime check.
- **Pause after repeated failures:** after 3 failed calls in a row to one API, the service stops calling it for 60 s
  (`SourceDown`), so a down MBTA costs one 4 s timeout a minute, not 4 s on every request. The first call after the
  pause tries again; a success resets the count.

| What fails | What the rider gets | Where it shows |
|---|---|---|
| MBTA down, slow (> 4 s) or rate-limited | Prediction from the forest without live data (`live_status: "unknown"`); never treated as "trip not started" | `/health` mbta `ok: false`; warning in the log |
| Open-Meteo down | Same prediction, `"weather": null` | `/health` weather `ok: false` |
| Prediction log can't be written | Same answer | error in the log |
| Unknown stop, or a route that doesn't connect the stops | HTTP 400 with the reachable stops | - |
| Request missing a field | HTTP 422 | - |
| Live model folder missing or unreadable | The service doesn't start, so Cloud Run keeps the previous revision (the pipeline's promote step then puts the old folder back) | revision fails to start |

## The live model
A live model is a **folder**: `live_forest.json`, the four forests, `stop_lookup.json` and `ride_times.json`, always
from the same training run (the shift in the JSON is calibrated for those exact forests, and the lookups come from the
same data). Nothing model-related is in the image. The service loads the folder named by `LIVE_MODEL_DIR` at startup.

- **On Cloud Run** the bucket's `models/` folder is mounted read-only at `/models`, and `LIVE_MODEL_DIR` is e.g.
  `/models/ff5237b7d195/live_model` (trained in `live_model.ipynb`) or `/models/<snapshot>/live_model/<pipeline run>/`
  (trained by the pipeline). The monthly pipeline switches models by changing this one setting: Cloud Run makes a new
  revision, no rebuild. Deploy commands: [`../pipeline/README.md`](../pipeline/README.md#the-model-service-reads-the-model-from-the-bucket).
- **Locally** Docker Compose mounts the small sample model in `sample_model/` (in git, a few MB; built by
  `../model-training/src/sample_model.py`), so it runs with no download. For the real model, download a folder into
  `weights/` (all of it, JSON included) and run with `MODEL_DIR=./src/model-deploy/weights docker compose up --build`:
  ```bash
  mkdir -p src/model-deploy/weights
  gcloud storage cp "gs://beyond-the-eta-ml/models/42bf66d69fab/live_model/1039674624444465152/*" src/model-deploy/weights/
  ```
  or train one with `../model-training/src/train_live.py` (writes a complete folder) and copy it. A folder from
  `live_model.ipynb` has no lookups; add them with `uv run python src/lookups.py <snapshot folder> <model folder>` there. Docker Compose mounts `weights/` into the container the same way Cloud Run mounts the bucket.

`/health` and every `/predict` answer give `model_version`: the pipeline run that trained the live model, or its data
snapshot for the first one. The saved models need the same scikit-learn version as training (pinned to 1.9.1 in both
services) and `quantile-forest` 1.5.

## Prediction log
Every `/predict` writes one record per stop: the request, the scheduled time, the predicted time and 80% range, which
forest answered, the live reading and status, the model version and the MBTA trip ID. It goes to stdout as one JSON
line (Cloud Logging), and, if `PREDICTION_LOG_DIR` is set, to `PREDICTION_LOG_DIR/date=YYYY-MM-DD/<time>-<request>.jsonl`.
On Cloud Run that folder is the bucket's `prediction-logs/`; once MBTA publishes the actual arrivals, the pipeline's
`evaluate_live.py` grades them (MAE and coverage on real buses, per forest). A failed write is logged and never
affects the answer.

## Settings
| Variable | Default | What it does |
|---|---|---|
| `MBTA_API_KEY` | none | MBTA V3 key. Without one MBTA allows 20 requests a minute, which a few riders use up; with one, 1,000. Free at https://api-v3.mbta.com |
| `LIVE_MODEL_DIR` | `weights/` | The model folder: forests, `live_forest.json`, `stop_lookup.json`, `ride_times.json` (on Cloud Run: `/models/...` in the bucket) |
| `PREDICTION_LOG_DIR` | none (stdout only) | Where to write the prediction log (on Cloud Run: `/prediction-logs`, the bucket) |

## Run locally / tests
From this folder:
```bash
uv sync
uv run beyond-eta-model   # API on localhost:8001
uv run pytest             # 37 tests, offline: MBTA and weather are faked, and without a model folder in weights/ they
                          # use tests/fixtures/model/ plus small stand-in forests (tests/conftest.py), as in CI
```

## Start the container
From the repo root:
```bash
docker build -t beyond-eta-model src/model-deploy
docker run -d --name beyond-eta-model -p 8001:8001 -v "$PWD/src/model-deploy/weights:/live-model:ro" \
  -e LIVE_MODEL_DIR=/live-model -e MBTA_API_KEY=<key> beyond-eta-model   # stop: docker rm -f beyond-eta-model
```
Or with the whole pipeline: `docker compose up --build model` (it mounts `weights/` and logs to `data/prediction-logs/`).
The service uses about 1.5 GB of memory once the forests are loaded (it loads them at startup).

## Send a request
```bash
curl -X POST localhost:8001/predict -H "Content-Type: application/json" \
  -d '{"route": "1", "start_id": "110", "stop_id": "187", "scheduled": "2026-10-20T08:15"}'
```
- `route`: "1", "66", "70" or "86"
- `start_id`: MBTA stop where you get on; `stop_id`: where you get off (timepoint stops only; each direction has its own stop IDs)
- `scheduled`: the bus's timetable time at `start_id` (Boston time if no offset). Live data is used only when this is today
  and within 30 minutes.
- Several trips at once: send a list `[{...}, {...}]`.
- Interactive docs: http://localhost:8001/docs

Response (one entry per trip). This is a real answer from today, for a route 1 bus that MBTA showed 3.9 min late, 9 min
before it was due at stop 102:
```json
[{"route": "1", "start_id": "102", "stop_id": "108", "scheduled": "2026-11-12T17:59",
  "direction_id": "Outbound", "model": "live_forest",
  "departure": {"stop_id": "102", "scheduled": "2026-11-12T17:59-05:00", "predicted": "2026-11-12T18:02-05:00",
                "range": ["2026-11-12T17:57-05:00", "2026-11-12T18:05-05:00"], "delay_min": 3.3,
                "minutes_ahead": 9, "forest": "15 min ahead", "live_status": "reading",
                "live": {"bus_delay_min": 3.9, "reading_age_min": 0.1, "timepoints_away": 2}},
  "arrival":   {"stop_id": "108", "scheduled": "2026-11-12T18:05-05:00", "predicted": "2026-11-12T18:07-05:00",
                "range": ["2026-11-12T18:00-05:00", "2026-11-12T18:15-05:00"], "delay_min": 2.1,
                "minutes_ahead": 15, "forest": "30 min ahead", "live_status": "reading",
                "live": {"bus_delay_min": 3.9, "reading_age_min": 0.1, "timepoints_away": 3}},
  "weather": {"hour": "2026-11-12T17:00", "temperature_c": 9.2, "precipitation_mm": 0.0, "snowfall_cm": 0.0,
              "heavy_snow": false}}]
```
`departure` is when the bus reaches your stop, `arrival` when it reaches your destination; `range` covers 80% of buses.
`minutes_ahead` is rounded for display; the forest is picked from the exact value (the arrival above was just over 15 min
ahead, so the 30-min forest answered).
`live_status` is `reading` (live data used), `not started` (MBTA confirms the trip has not begun) or `unknown` (no reading:
too far ahead, another day, or MBTA unavailable; the forest without live data answers). `heavy_snow` is true above 0.5 cm/h,
when buses ran about twice as late in 2025; the model does not use weather. A bad stop or a route that does not go between
the two stops returns HTTP 400 with the valid stops. The fields the api reads (`predicted`, `range`) are unchanged from
Milestone 2.
