"""Data container: raw MBTA CSVs in /data/raw/<year>/ -> cleaned snapshot in /data/processed/<id>/."""
import logging
import os
import sys
from pathlib import Path

import pandas as pd

from . import clean
from .clean import CLEANING_VERSION, add_times, apply_rules, normalize_route, read_month
from .ingest import ensure_raw, read_source
from .snapshot import (file_sha256, make_snapshot_id, mark_latest, snapshot_exists,
                       write_snapshot)

log = logging.getLogger("beyond_eta_data")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # settings come from environment variables (set in docker-compose.yml / .env)
    data_dir = Path(os.environ.get("DATA_DIR", "/data"))
    routes = sorted({normalize_route(r) for r in os.environ.get("ROUTES", "1,66,70,86").split(",")
                     if r.strip()})
    year = os.environ.get("YEAR", "2025")
    raw_dir = data_dir / "raw" / year
    processed_dir = data_dir / "processed"
    log.info("routes=%s year=%s raw_dir=%s", routes, year, raw_dir)

    try:
        ensure_raw(raw_dir, year)
    except Exception as e:  # no internet, unknown year, broken zip, ...
        log.error("could not get raw data: %s", e)
        sys.exit(1)
    csvs = sorted(raw_dir.rglob("*.csv"))
    if not csvs:
        log.error("no CSVs found under %s", raw_dir)
        sys.exit(1)  # non-zero exit stops docker compose before the model runs

    log.info("fingerprinting %d raw files", len(csvs))
    sources = [{"file": str(p.relative_to(raw_dir)), "bytes": p.stat().st_size,
                "sha256": file_sha256(p)} for p in csvs]
    settings = {"routes": routes, "year": year}
    code_sha256 = file_sha256(Path(clean.__file__))  # the cleaning rules as they are in the code
    snapshot_id = make_snapshot_id(sources, settings, CLEANING_VERSION, code_sha256)

    if snapshot_exists(processed_dir, snapshot_id):
        log.info("snapshot %s already exists, nothing to do", snapshot_id)
        mark_latest(processed_dir, snapshot_id)
        return

    months = []
    for p in csvs:
        month = add_times(read_month(p, routes))
        log.info("read %s: %d rows on our routes", p.name, len(month))
        months.append(month)
    df, counts, trips_by_route = apply_rules(pd.concat(months, ignore_index=True))
    log.info("cleaning: %s", counts)

    manifest = {
        "snapshot_id": snapshot_id,
        "cleaning_version": CLEANING_VERSION,
        "cleaning_code_sha256": code_sha256,
        "settings": settings,
        "source": read_source(raw_dir),
        "sources": sources,
        "date_range": {"first_service_date": df["service_date"].min().date().isoformat(),
                       "last_service_date": df["service_date"].max().date().isoformat()},
        "row_counts": counts,
        "rows_by_route": {r: int(n) for r, n in df["route"].value_counts().sort_index().items()},
        "trips_by_route": trips_by_route,
    }
    out = write_snapshot(df, processed_dir, manifest)
    mark_latest(processed_dir, snapshot_id)
    log.info("wrote snapshot %s (%d rows) to %s", snapshot_id, len(df), out)
