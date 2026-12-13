# Model Training

The training code the [pipeline](../pipeline/README.md) runs every month: it trains the live model on the newest data,
decides whether it may replace the one being served, and grades the served model's logged predictions on real buses.
The model it trains is served by [`../model-deploy`](../model-deploy/README.md). The notebooks and experiments behind its
design are in [`../../research`](../../research/README.md).
The model itself (features, forests, calibration, gate, scores) is summarized in [`MODEL.md`](MODEL.md).

## Where everything is
| File | What it is |
|---|---|
| `src/train_live.py` | Training step: trains the four quantile forests (5, 15, 30 min ahead, and one without live data) on the latest snapshot, calibrates their 80% ranges, scores them and the live model on the same test days, and decides whether the new model may go live (`decision.json`) |
| `src/evaluate_live.py` | Grading step: matches the model service's logged predictions with the actual arrivals in the snapshot and reports MAE and coverage on real buses, per forest |
| `src/lookups.py` | Builds the model folder's `stop_lookup.json` (stop details) and `ride_times.json` (median scheduled ride time between timepoints, overall and per Boston hour); `train_live.py` calls it, so a model and its lookups always come from the same data |
| `src/features.py` | Loads a snapshot with the base features, and builds the live features (how late this bus is, how old that reading is, how many timepoints away) as they would be known N minutes before the bus is due; also the weather and other live features the research notebooks tried |
| `tests/` | Gate rules, calibration, grading, lookups, and a full `train_live.py` run on a small made-up snapshot (`uv run pytest`) |
| `Dockerfile` | The `model-training` image: the pipeline runs `train_live.py` / `evaluate_live.py` in it; by default it trains on the local `data/` |

## Inputs / outputs
- **In:** `data/processed/<LATEST>/stop_events.parquet` (the data step's snapshot); the folder of the model being served
- **Out:** `models/<snapshot>/live_model/<run>/`: `live_forest_{5,15,30,none}.joblib` (~90 MB each), `live_forest.json`
  (settings, calibration shifts, version, `trained_through`), `stop_lookup.json`, `ride_times.json`, `metrics.json`;
  and `decision.json` in the run folder. On Vertex AI these are in the bucket.

## How the model is trained
- **Split:** whole days at random: a quarter of the days for testing, a fifth of the rest for calibration (fixed seeds).
  Days stay whole so buses of one day (same traffic, same weather) never sit on both sides.
- **Model:** one quantile regression forest per horizon (100 trees, at least 10 buses per leaf, 20% of rows per tree).
  The median is the prediction; the 10th-90th percentile, shifted so 80% of calibration buses land inside (split
  conformal), is the range.
- **Gate:** every forest must cover 77-83% of test buses and be at most 0.05 min worse (MAE) than the live model on
  the same test days, only days after the live model's `trained_through`; and the data must be newer than the live
  model's. Why these settings: [`research/README.md`](../../research/README.md).

## Run locally
From this folder, on the local `data/` (the newest snapshot in `data/processed/LATEST`):
```bash
uv sync
uv run python src/train_live.py --models-root ../../data/models --run-dir ../../data/pipeline-runs/local \
    --current-dir ../model-deploy/weights            # ~3 min on a laptop; prints PROMOTE or KEEP and why
uv run python src/evaluate_live.py --log-dir ../../data/prediction-logs --out ../../data/pipeline-runs/local/live_eval.json \
    --current-dir ../model-deploy/weights
uv run pytest
```
Or as a container, from the repo root: `docker compose run --build --rm --no-deps model-training`.
With `WANDB_API_KEY` set (or `WANDB_SECRET` on Vertex AI), each run is logged to the W&B project `beyond-the-eta`.

First run on the 12 months Nov 2025 - Oct 2026 (snapshot `a0064dacec00`), against the model live since Nov 12, on 2026
test days it never trained on (the pipeline then made it live on Nov 28):

| Forest | Live model (2025 data) | New model (Nov 2025 - Oct 2026) |
|---|---|---|
| 5 min | MAE 2.36, 77.7% inside the 80% range | MAE 2.16, 79.6% |
| 15 min | 3.09, 76.5% | 2.82, 79.6% |
| 30 min | 3.99, 75.2% | 3.56, 79.4% |
| No live data | 4.59, 74.2% | 3.98, 79.2% |

The old model had drifted on 2026 buses (its ranges held 74-78% instead of 80%); part of that is the clock fix in the
data step (its hour inputs were an hour off for summer buses). Grading 200 of its predictions on real October 2026
buses with `evaluate_live.py` agrees: MAE 4.82, 74.4% inside the range.
