# Data pipeline

Ingests, cleans, and versions MBTA bus data for the reliability model.

## Sources
- **Historical:** MBTA Open Data Portal, "MBTA Bus Arrival Departure Times", 2020–2026, monthly CSVs
  (https://mbta-massdot.opendata.arcgis.com/); 2025 is
  https://www.arcgis.com/sharing/rest/content/items/924df13d845f4907bb6a6c3ed380d57a/data
- **Live:** MBTA V3 API (https://www.mbta.com/developers/v3-api), needs `MBTA_API_KEY`
- **Planned:** weather, Harvard Map API (https://cs50.readthedocs.io/api/map/)

## What it does
Reads the monthly CSVs in `$DATA_DIR/raw/<YEAR>/`, keeps the routes in `ROUTES`, cleans them,
and writes a versioned snapshot to `$DATA_DIR/processed/<snapshot-id>/`:
- `stop_events.parquet`: one row per bus per timepoint stop, with `delay_min`, Boston-time
  `hour` and `day_of_week`, and `headway_min` (gap since the previous bus at that stop)
- `manifest.json`: source files with SHA-256 hashes, settings, date range, and how many rows
  each cleaning rule removed

If `$DATA_DIR/raw/<YEAR>/` has no CSVs, the container first downloads that year's zip
(public, CC0, ~400 MB for 2025) from the MBTA open data portal and unzips it there, writing a
`SOURCE.json` with the URL and the portal's last-modified time; the manifest copies it. The
item IDs per year (2020–2026) are in `ingest.py`. On later runs it downloads the year again if
the MBTA has re-published it (the portal's time no longer matches `SOURCE.json`) or if a
finished year has fewer than 12 monthly CSVs. If the portal can't be reached, it uses the files
on disk and logs a warning. CSVs added by hand (no `SOURCE.json`, like the sample) are used as
they are.

The MBTA re-publishes past years: the 2025 zip was replaced on 2026-10-15 with ~1% larger
monthly files, renumbered trip ids, and a different time encoding (next section). Snapshots
made from the earlier copy can't be reproduced, because that copy is no longer online.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATA_DIR` | `/data` | root of the shared data folder |
| `ROUTES` | `1,66,70,86` | comma-separated routes to keep |
| `YEAR` | `2025` | which `raw/<year>/` folder to read (when `WINDOW_MONTHS` is not set) |
| `WINDOW_MONTHS` | not set | read the latest N published months across years instead (the monthly pipeline uses 12: e.g. Nov 2025 - Oct 2026). Downloads each year it needs; a year the MBTA hasn't published yet (January) is skipped, and new years are found on the portal by title |

## Cleaning rules
- `scheduled`/`actual` are clock times on a dummy 1900 date that end in "Z" but are **Boston wall-clock time, daylight
  saving included**: real times are `service_date` + the time, read as Boston time (cleaning version 3). Evidence: route
  1's first weekday bus is 04:37 on the raw clock every day of 2025, straight through both daylight-saving switches, and
  MBTA's own timetables say 04:37 local in winter and in summer (archived GTFS feed for 2025-07-15, and the V3 API).
  Version 2 read them as a fixed UTC−5 clock, which put every bus from March to early November an hour late (delays
  were unaffected, since both times moved together). Some months are published in **true UTC** instead (2026-01: first
  bus at 09:37 on the raw clock); they are listed in `RAW_CLOCK_UTC_MONTHS` in `clean.py`.
- **Clock check:** every month's median first weekday bus must land at 03:30-06:30 Boston time, or the run stops
  without a snapshot, so a month published on yet another clock can't slip into training.
- Rows scheduled in the hour that happens twice (or never) at a daylight-saving switch are dropped (a few late-night
  buses a year; counted as `dropped_unclear_dst_time`).
- Route ids are zero-padded in the data (`"01"`), so leading zeros are stripped.
- Duplicate rows and rows with no trip id are dropped.
- Trips with no actual time at any stop are dropped but counted per route in the manifest
  (`trips_with_no_actual`), since they may be cancelled buses.
- Other rows with no actual time are dropped, not filled in.
- On headway trips, gaps over 60 minutes are blanked: they are time since a stop's last service
  period, not a wait. Schedule trips keep long gaps, since routes like the 70 can really run
  more than an hour apart.
- Early buses are kept, since an early bus is a missed bus for a rider.

## Data versioning
The snapshot ID is a hash of the raw files' SHA-256s, the settings, `CLEANING_VERSION` (in
`clean.py`, bumped whenever a rule changes) and the SHA-256 of `clean.py` itself, so a rule
edited without a version bump still gives a new ID. The same inputs give the same ID, and a
rerun with an existing ID does nothing; a snapshot counts as existing only when both
`manifest.json` and `stop_events.parquet` are there. `$DATA_DIR/processed/LATEST` holds the
newest ID for the model container to read and record.

The raw files and the snapshots are also stored with DVC in `gs://beyond-the-eta-ml/dvc`, so
any version can be restored with `dvc pull`. See "Stored versions (DVC)" in the root README.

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
`samples/data/raw/2025/sample_2025-10.csv` (repo root) is 67 real rows from October 2025 (the
files published 2026-10-15), picked so that every cleaning rule fires once. Its output is in `samples/data/processed/`. To regenerate
it (from this folder):
```bash
DATA_DIR=../../samples/data uv run beyond-eta-data
```

Run the tests (from this folder):
```bash
uv run pytest
```
`tests/test_clean.py`, `tests/test_snapshot.py` and `tests/test_ingest.py` check each function on
a few hand-made rows (the download is faked, so tests need no internet);
`tests/test_pipeline.py` runs the whole container logic on the sample and checks the manifest.
pytest is a dev dependency, so it is not installed in the Docker image (`--no-dev`).
