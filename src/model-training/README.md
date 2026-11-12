# Model Training

Trains and evaluates the bus-delay baselines on the latest data snapshot, and saves the models and metrics.
The trained models are served by [`../model-deploy`](../model-deploy/README.md).

## Where everything is
| File | What it is |
|---|---|
| `baseline.ipynb` | Training and validation: data split, baselines, MLP and random forest, point and range results, saving the models |
| `improvements.ipynb` | Next iteration: checks the random-by-day split for leakage, then adds hourly weather (Open-Meteo) and live features (this bus's progress, the previous bus, the route's last hour). Writes `logs/improvements_log.txt` and `data/models/<snapshot>/improvements/metrics.json`; the served model is unchanged |
| `intervals.ipynb` | Adaptive 80% range: quantile regression forest with conformal calibration, compared with the MLP and other ways of making a range, plus the checks behind each design choice. Writes `logs/intervals_log.txt` and `data/models/<snapshot>/intervals/metrics.json`; nothing is served |
| `features.py` | Weather and live features shared by `improvements.ipynb` and `intervals.ipynb` |
| `logs/improvements_log.txt` | Results of `improvements.ipynb` |
| `logs/intervals_log.txt` | Results of `intervals.ipynb` |
| `logs/training_log.txt` | Log of the run behind the served models: settings, MLP loss and validation R² per epoch, test results |
| `Dockerfile` | Container that runs the notebook top to bottom |

## Inputs / outputs
- **In:** `data/processed/<LATEST>/stop_events.parquet` from the data container
- **Out:** `data/models/<snapshot>/`: `metrics.json`, `random_forest.joblib`, `mlp.joblib` (and, in the container,
  the executed notebook with its outputs)

Train on Jan–Sep 2025, test on Oct–Dec 2025. Details and results: [root README](../../README.md#model-methodology-and-experiments).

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
To serve new models, copy them from `data/models/<snapshot>/` into `../model-deploy/weights/`.
