# Model Training

Trains and evaluates the bus-delay baselines on the latest data snapshot, and saves the models and metrics.
The trained models are served by [`../model-deploy`](../model-deploy/README.md).

## Where everything is
| File | What it is |
|---|---|
| `baseline.ipynb` | Training and validation: data split, baselines, MLP and random forest, point and range results, saving the models |
| `improvements.ipynb` | Next iteration: checks the random-by-day split for leakage, then adds hourly weather (Open-Meteo) and live features (this bus's progress, the previous bus, the route's last hour). Writes `logs/improvements_log.txt` and `data/models/<snapshot>/improvements/metrics.json`; the served model is unchanged |
| `intervals.ipynb` | Adaptive 80% range: quantile regression forest with conformal calibration, compared with the MLP and other ways of making a range, plus the checks behind each design choice. Writes `logs/intervals_log.txt` and `data/models/<snapshot>/intervals/metrics.json`; nothing is served |
| `live_model.ipynb` | The served model: one quantile forest per horizon (5, 15, 30, 60 min ahead, and one without live data) with this trip's live data, checked against one forest with "minutes ahead" as an input and against the rule for times in between. Writes `logs/live_model_log.txt` and `data/models/<snapshot>/live_model/` (`live_forest_{5,15,30,none}.joblib`, about 90 MB each, and `live_forest.json`); copy those into `../model-deploy/weights/` to serve them |
| `train_live.py` | The pipeline's training step: trains the four served forests on the latest snapshot (same settings and split as `live_model.ipynb`), scores them and the live model on the same test days, and decides whether the new model may go live (`decision.json`). See [`../pipeline`](../pipeline/README.md) |
| `evaluate_live.py` | The pipeline's grading step: matches the model service's logged predictions with the actual arrivals in the snapshot and reports MAE and coverage on real buses, per forest |
| `experiments_live.py` | Design checks for the served forests on the pipeline's 12-month window: weather, more trees, and calibration (results below, in `output/experiments_live.json`) |
| `tests/` | Unit tests for the two scripts (`uv run pytest`) |
| `features.py` | Weather and live features shared by `improvements.ipynb`, `intervals.ipynb` and `live_model.ipynb` (the horizon can be one number or one per bus) |
| `logs/improvements_log.txt` | Results of `improvements.ipynb` |
| `logs/intervals_log.txt` | Results of `intervals.ipynb` |
| `logs/live_model_log.txt` | Results of `live_model.ipynb` |
| `logs/training_log.txt` | Log of the run behind the served models: settings, MLP loss and validation R² per epoch, test results |
| `Dockerfile` | Container that runs `baseline.ipynb` top to bottom by default; the pipeline runs `train_live.py` / `evaluate_live.py` in it |

## Inputs / outputs
- **In:** `data/processed/<LATEST>/stop_events.parquet` from the data container
- **Out:** `data/models/<snapshot>/`: `metrics.json`, `random_forest.joblib`, `mlp.joblib` (and, in the container,
  the executed notebook with its outputs)

Train on Jan–Sep 2025, test on Oct–Dec 2025. Details and results: [root README](../../README.md#model-methodology-and-experiments).

## The pipeline's scripts, locally
From this folder, on the local `data/` (the newest snapshot in `data/processed/LATEST`):
```bash
uv run python train_live.py --models-root ../../data/models --run-dir ../../data/pipeline-runs/local \
    --current-dir ../model-deploy/weights            # ~3 min on a laptop; prints PROMOTE or KEEP and why
uv run python evaluate_live.py --log-dir ../../data/prediction-logs --out ../../data/pipeline-runs/local/live_eval.json \
    --current-dir ../model-deploy/weights
uv run pytest
```
First run on the 12 months Nov 2025 - Oct 2026 (snapshot `a0064dacec00`), against the model live since Nov 12, on 2026
test days it never trained on:

| Forest | Live model (2025 data) | New model (Nov 2025 - Oct 2026) |
|---|---|---|
| 5 min | MAE 2.36, 77.7% inside the 80% range | MAE 2.16, 79.6% |
| 15 min | 3.09, 76.5% | 2.82, 79.6% |
| 30 min | 3.99, 75.2% | 3.56, 79.4% |
| No live data | 4.59, 74.2% | 3.98, 79.2% |

The live model has drifted on 2026 buses (its ranges hold 74-78% instead of 80%); part of that is the clock fix in
the data step (its hour inputs were an hour off for summer buses). Grading 200 of its predictions on real October 2026
buses with `evaluate_live.py` agrees: MAE 4.82, 74.4% inside the range.

## Design checks on the 12-month window (`experiments_live.py`)
Rerun on the snapshot the pipeline now trains on (`a0064dacec00`, Nov 2025 - Oct 2026, 483k test buses), with the
served settings and split, for the 15-min forest and the one without live data (5 and 30 behave like 15):

| | 15 min: MAE | 80% range covers | width | No live data: MAE | covers | width |
|---|---|---|---|---|---|---|
| **Served:** 100 trees, 10th-90th + conformal shift | **2.816** | 79.6% | 8.74 | **3.981** | 79.2% | 12.22 |
| + weather (7 hourly columns) | 2.840 | 79.4% | 8.84 | 4.116 | 79.1% | 12.78 |
| 300 trees | 2.802 | 79.6% | 8.66 | 3.962 | 79.2% | 12.14 |
| 10th-90th, no shift | 2.816 | 80.4% | 8.84 | 3.981 | 79.4% | 12.25 |
| 7.5th-92.5th, no shift | 2.816 | 85.2% | 10.17 | 3.981 | 84.3% | 14.09 |

- **Weather makes it worse**, even while it snows (15 min: 4.41 -> 4.59; no live data: 6.04 -> 6.47) and on rainy hours.
  With whole days held out, weather mostly tells the forest which day a bus is on, and those days are not in the test
  set; how late this bus is right now already carries the weather's effect. So the model leaves it out, and the
  forecast is only shown to the rider.
- **More trees** gain 0.01-0.02 min for 3x the training time and 3x the model size (~270 MB per forest; four of them
  would not fit the service's 2 GiB). Not worth it.
- **The forest's own 10th-90th range is already honest** (79-80% without any shift); a wider percentile range
  overshoots to 85%. The conformal shift is tiny (-0.02 to -0.08 min here) and stays as a guarantee: it is recomputed
  each month on that month's calibration days, so if the data drifts the range is corrected before the gate checks it.

## Bus ID: available, not used yet
The MBTA arrival CSVs we train on have no bus number, only `half_trip_id`. MBTA's LAMP project does publish one:
`https://performancedata.mbta.com/lamp/tableau/bus/LAMP_ALL_Bus_Events.parquet` (public, 9.2 GB, 118M rows, every bus
stop event from 2025-12-19 to today; `LAMP_RECENT_Bus_Events.parquet` is the last 7 days, 178 MB). Each row has
`vehicle_label` (the bus number, e.g. 1725), `block_id` (the bus's day of work, e.g. `C01-8`), the GTFS `trip_id`, stop,
and scheduled and actual times. Live, the MBTA V3 `vehicles` API gives the same `label` for the bus on a trip.

In the last week (Nov 22-28) on our four routes, 373 different buses ran, a bus covered a median of 5 trips a day, and 93% of blocks were run by
one bus all day. So the useful input is probably not the bus number itself (any bus can run any route), but **how late the
same bus finished its previous trip** (same `block_id`): a bus that ends one trip 10 min late usually starts the next one
late, which our live inputs can't see before the trip starts. Using it needs the LAMP file as a second data source
(joined on `trip_id`, which our CSVs don't have, so on route, stop and scheduled time) and only covers Dec 2025 onward;
left for later.

## Run
As a container, from the repo root (not part of `docker compose up`, since training takes a while):
```bash
docker compose run --build --rm --no-deps model-training
```
**W&B tracking (MS3):** the last cell logs the run (settings, MLP loss and validation R² per epoch, results, saved
models) to the W&B project `beyond-the-eta`. Set your key first (https://wandb.ai/authorize):
`export WANDB_API_KEY=<key>`. Without it, tracking is off and the notebook runs as before.

Locally, from this folder:
```bash
uv sync
uv run jupyter lab        # open baseline.ipynb
uv run jupyter nbconvert --to notebook --execute --inplace baseline.ipynb   # or run it top to bottom
```
To serve new models, copy them from `data/models/<snapshot>/` into `../model-deploy/weights/`. For the live forests:
```bash
uv run jupyter nbconvert --to notebook --execute --inplace live_model.ipynb   # about 15 min
cp ../../data/models/ff5237b7d195/live_model/live_forest_{5,15,30,none}.joblib ../../data/models/ff5237b7d195/live_model/live_forest.json ../model-deploy/weights/
```
