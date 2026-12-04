"""Data container: raw MBTA CSVs in /data/raw/<year>/ -> cleaned snapshot in /data/processed/<id>/.

Two modes, set by environment variables:
- YEAR=2025 (default): every monthly CSV of one year.
- WINDOW_MONTHS=12 (the monthly Vertex AI pipeline): the latest 12 months the MBTA has published,
  across years (e.g. Nov 2025 - Oct 2026). Each run downloads the years it needs, so a newly
  published month moves the window and gives a new snapshot ID.
"""
import logging
import os
import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from . import clean
from .clean import CLEANING_VERSION, add_times, apply_rules, check_clock, normalize_route, raw_clock, read_month
from .ingest import NotPublished, ensure_raw, read_source
from .snapshot import file_sha256, make_snapshot_id, mark_latest, snapshot_exists, write_snapshot

log = logging.getLogger("beyond_eta_data")
MONTH_IN_NAME = re.compile(r"(\d{4})-(\d{2})\.csv$")  # MBTA-Bus-Arrival-Departure-Times_2026-03.csv


def month_of(path: Path) -> str | None:
    """'2026-03' from a monthly CSV's name, or None for a file without one."""
    m = MONTH_IN_NAME.search(path.name)
    return f"{m.group(1)}-{m.group(2)}" if m else None


def window_years(today: date, months: int) -> list[str]:
    """The years that the latest `months` complete months before `today` fall in, oldest first."""
    last_year, last_month = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    first_index = last_year * 12 + (last_month - 1) - (months - 1)
    return [str(y) for y in range(first_index // 12, last_year + 1)]


def pick_window(csvs: list[Path], months: int) -> list[Path]:
    """The CSVs of the latest `months` months on disk (one file per month)."""
    by_month = {month_of(p): p for p in csvs if month_of(p)}
    return [by_month[m] for m in sorted(by_month)[-months:]]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # settings come from environment variables (set in docker-compose.yml / .env / the pipeline)
    data_dir = Path(os.environ.get("DATA_DIR", "/data"))
    routes = sorted({normalize_route(r) for r in os.environ.get("ROUTES", "1,66,70,86").split(",")
                     if r.strip()})
    window = int(os.environ["WINDOW_MONTHS"]) if os.environ.get("WINDOW_MONTHS") else None
    years = window_years(date.today(), window) if window else [os.environ.get("YEAR", "2025")]
    raw_root = data_dir / "raw"
    processed_dir = data_dir / "processed"
    log.info("routes=%s years=%s window_months=%s", routes, years, window)

    csvs = []
    for year in years:
        try:
            ensure_raw(raw_root / year, year)
        except NotPublished as e:
            if window and year == years[-1] and len(years) > 1:
                # early in a year the MBTA may not have published it yet; the window then ends in December
                log.warning("no data for %s yet (%s); using the earlier year only", year, e)
                continue
            log.error("could not get raw data for %s: %s", year, e)
            sys.exit(1)
        except Exception as e:  # no internet, portal down, broken zip, ... after ensure_raw's retries
            # A failed (re-)download never touches the files already on disk, so use those: the snapshot is then the
            # same as last time and training keeps the live model. Dropping the year instead would train on older data.
            if not any((raw_root / year).rglob("*.csv")):
                log.error("could not get raw data for %s: %s", year, e)
                sys.exit(1)
            log.warning("could not refresh %s (%s); using the CSVs already on disk", year, e)
        csvs += sorted((raw_root / year).rglob("*.csv"))
    if window:
        csvs = pick_window(csvs, window)
    if not csvs:
        log.error("no CSVs found under %s for %s", raw_root, years)
        sys.exit(1)  # non-zero exit stops docker compose before the model runs
    months_used = [m for m in (month_of(p) for p in csvs) if m]

    log.info("fingerprinting %d raw files", len(csvs))
    sources = [{"file": str(p.relative_to(raw_root)), "bytes": p.stat().st_size,
                "sha256": file_sha256(p)} for p in csvs]
    settings = ({"routes": routes, "window_months": window, "months": [months_used[0], months_used[-1]]}
                if window else {"routes": routes, "year": years[0]})
    code_sha256 = file_sha256(Path(clean.__file__))  # the cleaning rules as they are in the code
    snapshot_id = make_snapshot_id(sources, settings, CLEANING_VERSION, code_sha256)

    if snapshot_exists(processed_dir, snapshot_id):
        log.info("snapshot %s already exists, nothing to do", snapshot_id)
        mark_latest(processed_dir, snapshot_id)
        return

    months = []
    for p in csvs:
        label = month_of(p) or p.name
        month = add_times(read_month(p, routes), raw_clock(label))
        try:
            check_clock(month, label)
        except ValueError as e:
            log.error("%s", e)
            sys.exit(1)  # better no new snapshot than one with every bus hours off
        log.info("read %s (%s clock): %d rows on our routes", p.name, raw_clock(label), len(month))
        months.append(month)
    df, counts, trips_by_route = apply_rules(pd.concat(months, ignore_index=True))
    log.info("cleaning: %s", counts)

    used_years = sorted({p.relative_to(raw_root).parts[0] for p in csvs})
    manifest = {
        "snapshot_id": snapshot_id,
        "cleaning_version": CLEANING_VERSION,
        "cleaning_code_sha256": code_sha256,
        "settings": settings,
        "source": (read_source(raw_root / used_years[0]) if len(used_years) == 1
                   else {y: read_source(raw_root / y) for y in used_years}),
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
