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
