"""End-to-end test: run main() on the committed sample of real October 2025 rows.

The sample (samples/data/raw/2025/) has one trip or row for each cleaning case: a schedule
trip with an early bus, a complete headway trip, a trip with no actual times, a trip missing one
stop, a 66 trip with a 7-hour gap, a trip past midnight on the raw clock, a row with no trip id,
and a trip on route 23, which we don't track. It was cut from the 2025 files published on
2026-10-15.
"""
import json
import shutil
from pathlib import Path

import pytest

from beyond_eta_data import main

SAMPLE_RAW = Path(__file__).resolve().parents[3] / "samples" / "data" / "raw"  # repo root


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    shutil.copytree(SAMPLE_RAW, tmp_path / "raw")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ROUTES", "1,66,70,86")
    monkeypatch.setenv("YEAR", "2025")
    return tmp_path


def read_manifest(data_dir: Path) -> dict:
    snapshot_id = (data_dir / "processed" / "LATEST").read_text().strip()
    return json.loads((data_dir / "processed" / snapshot_id / "manifest.json").read_text())


def test_pipeline_on_sample(data_dir):
    main()
    manifest = read_manifest(data_dir)
    assert manifest["row_counts"] == {
        "rows_in": 57,  # 67 sample rows minus the 10 on route 23
        "dropped_duplicates": 0,
        "dropped_unclear_dst_time": 0,
        "dropped_missing_trip_id": 1,
        "dropped_trips_with_no_actual": 9,
        "dropped_missing_actual": 1,
        "headway_over_60_min_blanked": 1,
        "rows_out": 46,
    }
    assert manifest["trips_by_route"]["1"] == {"trips": 2, "trips_with_no_actual": 1}
    assert "by hand" in manifest["source"]["note"]  # the sample has no SOURCE.json
    assert manifest["date_range"] == {"first_service_date": "2025-10-15",
                                      "last_service_date": "2025-10-15"}


def test_rerun_with_same_data_skips(data_dir):
    main()
    first = read_manifest(data_dir)
    main()
    assert read_manifest(data_dir)["created_at"] == first["created_at"]  # not rewritten


def test_no_data_and_no_download_source_exits_with_error(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("YEAR", "1999")  # no CSVs and no known download, so nothing to clean
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 1  # non-zero, so docker compose stops before the model


def test_window_years_cover_the_latest_complete_months():
    from datetime import date

    from beyond_eta_data import window_years
    assert window_years(date(2026, 12, 8), 12) == ["2025", "2026"]  # Dec 2025 - Nov 2026
    assert window_years(date(2027, 1, 8), 12) == ["2026"]  # Jan - Dec 2026
    assert window_years(date(2027, 2, 8), 12) == ["2026", "2027"]  # Feb 2026 - Jan 2027


def test_window_keeps_the_latest_months_across_years(tmp_path):
    from beyond_eta_data import pick_window
    files = [tmp_path / "2025" / f"MBTA-Bus-Arrival-Departure-Times_2025-{m:02d}.csv" for m in range(1, 13)]
    files += [tmp_path / "2026" / f"MBTA-Bus-Arrival-Departure-Times_2026-{m:02d}.csv" for m in range(1, 11)]
    picked = pick_window(files, 12)
    assert [p.name[-11:-4] for p in picked] == ["2025-11", "2025-12"] + [f"2026-{m:02d}" for m in range(1, 11)]


def test_window_mode_on_sample(data_dir, monkeypatch):
    # the sample is one month (2025-10); in window mode it is picked up from raw/2025 by its name
    monkeypatch.delenv("YEAR")
    monkeypatch.setenv("WINDOW_MONTHS", "12")
    monkeypatch.setattr("beyond_eta_data.window_years", lambda today, months: ["2025"])
    main()
    manifest = read_manifest(data_dir)
    assert manifest["settings"]["months"] == ["2025-10", "2025-10"]
    assert manifest["row_counts"]["rows_out"] == 46


# The newest year of the window, three ways (Dec 2026: the window is 2025 and 2026). Not published yet: skipped, the
# window ends in 2025. Its download fails but last month's files are on disk: those are used (dropping 2026 would train
# on older data than the live model). It fails and nothing is on disk: the step fails.
@pytest.mark.parametrize("problem, on_disk, expected", [
    ("not published", False, "2025 only"),
    ("download failed", True, "2026 from disk"),
    ("download failed", False, "exit 1"),
])
def test_newest_year_problems(data_dir, monkeypatch, problem, on_disk, expected):
    from beyond_eta_data import ingest
    monkeypatch.delenv("YEAR")
    monkeypatch.setenv("WINDOW_MONTHS", "12")
    monkeypatch.setattr("beyond_eta_data.window_years", lambda today, months: ["2025", "2026"])
    if on_disk:  # last month's copy of 2026 (the sample month, named as a 2026 month)
        (data_dir / "raw" / "2026").mkdir()
        shutil.copy(next((data_dir / "raw" / "2025").rglob("*.csv")), data_dir / "raw" / "2026" / "2026-01.csv")
    real = ingest.ensure_raw

    def ensure_raw(raw_dir, year):
        if year == "2026":
            raise ingest.NotPublished("not yet") if problem == "not published" else OSError("portal down")
        return real(raw_dir, year)

    monkeypatch.setattr("beyond_eta_data.ensure_raw", ensure_raw)
    if expected == "exit 1":
        with pytest.raises(SystemExit) as exit_info:
            main()
        assert exit_info.value.code == 1
        return
    main()
    months = read_manifest(data_dir)["settings"]["months"]
    assert ("2026-01" in months) == (expected == "2026 from disk")
