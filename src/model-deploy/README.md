# Model Deploy

Serves the trained models: how late a bus will be, with an 80% range, for MBTA routes 1, 66, 70 and 86. The models
are trained in [`../model-training`](../model-training/README.md).

## Where everything is
| File | What it is |
|---|---|
| `src/beyond_eta_model/predict.py` | Prediction logic: turns a trip into model inputs and returns times and ranges |
| `src/beyond_eta_model/serve.py` | The API (FastAPI): `POST /predict`, `GET /health` |
| `weights/` | Saved models (`random_forest.joblib`, `mlp.joblib`), range offsets (`ranges.json`) and lookup tables built from the 2025 data (`stop_lookup.json`, `ride_times.json`) |
| `tests/` | Prediction and API tests |
| `Dockerfile` | Container that runs the API on port 8001 |

## Update the weights
Run [`../model-training/baseline.ipynb`](../model-training/README.md); it writes the models to `data/models/<snapshot>/`.
Copy them into `weights/` to serve them. The saved models need the same scikit-learn version as training (pinned
to 1.9.1 in both services).

## Run locally / tests
From this folder:
```bash
uv sync
uv run beyond-eta-model   # API on localhost:8001
uv run pytest
```

## Start the container
From the repo root:
```bash
docker build -t beyond-eta-model src/model-deploy
docker run -d --name beyond-eta-model -p 8001:8001 beyond-eta-model   # stop: docker rm -f beyond-eta-model
```
Or with the whole pipeline: `docker compose up --build model`.

## Send a request
```bash
curl -X POST localhost:8001/predict -H "Content-Type: application/json" \
  -d '{"route": "1", "start_id": "110", "stop_id": "187", "scheduled": "2026-10-20T08:15"}'
```
- `route`: "1", "66", "70" or "86"
- `start_id`: MBTA stop where you get on; `stop_id`: where you get off (timepoint stops only; each direction has its own stop IDs)
- `scheduled`: the bus's timetable time at `start_id` (Boston time if no offset)
- Several trips at once: send a list `[{...}, {...}]`. MLP instead of random forest: `/predict?model=mlp`.
- Interactive docs: http://localhost:8001/docs

Response (one entry per trip):
```json
[{"route": "1", "start_id": "110", "stop_id": "187", "scheduled": "2026-10-20T08:15",
  "direction_id": "Inbound", "model": "random_forest",
  "departure": {"stop_id": "110", "scheduled": "2026-10-20T08:15-04:00", "predicted": "2026-10-20T08:16-04:00",
                "range": ["2026-10-20T08:10-04:00", "2026-10-20T08:23-04:00"], "delay_min": 1.2},
  "arrival":   {"stop_id": "187", "scheduled": "2026-10-20T08:37-04:00", "predicted": "2026-10-20T08:41-04:00",
                "range": ["2026-10-20T08:35-04:00", "2026-10-20T08:48-04:00"], "delay_min": 4.1}}]
```
`departure` is when the bus reaches your stop, `arrival` when it reaches your destination; `range` covers 80% of buses.
A bad stop or a route that does not go between the two stops returns HTTP 400 with the valid stops.
