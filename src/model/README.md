# Model

Predicts bus delay distributions and turns them into per-route reliability scores.

## Planned approach
- **Baseline:** historical on-time rate per route / stop / hour
- **Main model:** TODO
- **Cancellations:** classifier for cancelled trips
- **Calibration:** trips scored at X% should arrive on time ~X% of the time

## Inputs / outputs
- **In:** cleaned data from data-pipeline container
- **Out:** trained model artifact + metrics

## Build & run
From the repo root, build and run this service on its own:
```bash
docker compose run --build --rm --no-deps model
```
Locally (from this folder): `uv run beyond-eta-model`
