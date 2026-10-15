# Data pipeline

Ingests, cleans, and versions MBTA bus data for the reliability model.

## Sources
- **Historical:** MBTA Open Data Portal, "MBTA Bus Arrival Departure Times", 2021–2025, monthly CSVs
  (https://mbta-massdot.opendata.arcgis.com/)
- **Live:** MBTA V3 API (https://www.mbta.com/developers/v3-api), needs `MBTA_API_KEY`
- **Planned:** weather, Harvard Map API (https://cs50.readthedocs.io/api/map/)

## What it does
Reads the monthly CSVs in `$DATA_DIR/raw/<YEAR>/`, keeps the routes in `ROUTES`, cleans them,
and writes a versioned snapshot to `$DATA_DIR/processed/<snapshot-id>/`:
- `stop_events.parquet`: one row per bus per timepoint stop, with `delay_min`, Boston-time
  `hour` and `day_of_week`, and `headway_min` (gap since the previous bus at that stop)
- `manifest.json`: source files with SHA-256 hashes, settings, date range, and how many rows
  each cleaning rule removed

Downloading the raw CSVs inside the container is not done yet; for now they are downloaded by
hand from the portal into `data/raw/2025/`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATA_DIR` | `/data` | root of the shared data folder |
| `ROUTES` | `1,66,70,86` | comma-separated routes to keep |
| `YEAR` | `2025` | which `raw/<year>/` folder to read |

## Cleaning rules
- `scheduled`/`actual` are UTC times on a dummy 1900 date; real times are rebuilt from
  `service_date` and converted to Boston time.
- Route ids are zero-padded in the data (`"01"`), so leading zeros are stripped.
- Duplicate rows and rows with no trip id are dropped.
- Trips with no actual time at any stop are dropped but counted per route in the manifest
  (`trips_with_no_actual`), since they may be cancelled buses.
- Other rows with no actual time are dropped, not filled in.
- Gaps over 60 minutes are blanked: they are time since a stop's last service period, not a wait.
- Early buses are kept, since an early bus is a missed bus for a rider.

## Data versioning
The snapshot ID is a hash of the raw files' SHA-256s, the settings and `CLEANING_VERSION`
(in `clean.py`, bumped whenever a rule changes). The same inputs give the same ID, and a rerun
with an existing ID does nothing. `$DATA_DIR/processed/LATEST` holds the newest ID for the
model container to read and record.

## Build & run
From the repo root, build and run this service on its own:
```bash
docker compose run --build --rm --no-deps data
```
Locally (from this folder), using the repo's `data/` folder:
```bash
DATA_DIR=../../data uv run beyond-eta-data
```

## Sample and tests
`samples/data/raw/2025/sample_2025-10.csv` (repo root) is 67 real rows from October 2025, picked
so that every cleaning rule fires once. Its output is in `samples/data/processed/`. To regenerate
it (from this folder):
```bash
DATA_DIR=../../samples/data uv run beyond-eta-data
```

Run the tests (from this folder):
```bash
uv run pytest
```
`tests/test_clean.py` and `tests/test_snapshot.py` check each function on a few hand-made rows;
`tests/test_pipeline.py` runs the whole container logic on the sample and checks the manifest.
pytest is a dev dependency, so it is not installed in the Docker image (`--no-dev`).
