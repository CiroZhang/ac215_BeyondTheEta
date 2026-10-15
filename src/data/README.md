# Data pipeline

Ingests, cleans, and versions MBTA bus data for the reliability model.

## Sources
- **Historical:** MBTA Open Data Portal, "MBTA Bus Arrival Departure Times", 2021–2025, monthly CSVs
  (https://mbta-massdot.opendata.arcgis.com/)
- **Live:** MBTA V3 API (https://www.mbta.com/developers/v3-api), needs `MBTA_API_KEY`
- **Planned:** weather, Harvard Map API (https://cs50.readthedocs.io/api/map/)

## Planned steps
1. Download raw CSVs to the data bucket
2. Clean: parse `scheduled`/`actual`, drop bad rows, filter to Harvard-area routes
3. Compute delay = `actual - scheduled` and per-route/stop/time features
4. Write versioned Parquet snapshots for `src/model`

## Data versioning
TODO: snapshot IDs / DVC. Record which data version each downstream container uses.

## Build & run
From the repo root, build and run this service on its own:
```bash
docker compose run --build --rm --no-deps data
```
Locally (from this folder): `uv run beyond-eta-data`
