"""Unit tests for ingest.py. The two network functions are replaced by fakes, so no internet."""
import json
import zipfile

import pytest

from beyond_eta_data import ingest

ITEM_INFO = {"name": "MBTA_Bus_Arrival_Departure_Times_2025.zip",
             "title": "MBTA Bus Arrival Departure Times 2025",
             "licenseInfo": "CC0", "modified": 1792095178000}


def fake_download(url, dest):
    """Write a tiny zip laid out like the real one: a folder with monthly CSVs."""
    with zipfile.ZipFile(dest, "w") as z:
        z.writestr("MBTA_Bus_Arrival_Departure_Times_2025/2025-01.csv", "service_date\n2025-01-01\n")


def must_not_download(url, dest):
    raise AssertionError("should not download")


@pytest.fixture
def fake_portal(monkeypatch):
    monkeypatch.setattr(ingest, "_fetch_json", lambda url: ITEM_INFO)
    monkeypatch.setattr(ingest, "_download", fake_download)


def test_skips_download_when_csvs_exist(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw" / "2025"
    raw_dir.mkdir(parents=True)
    (raw_dir / "2025-01.csv").write_text("service_date\n")
    monkeypatch.setattr(ingest, "_download", must_not_download)
    ingest.ensure_raw(raw_dir, "2025")


def test_downloads_and_unzips_when_empty(tmp_path, fake_portal):
    raw_dir = tmp_path / "raw" / "2025"
    ingest.ensure_raw(raw_dir, "2025")

    assert (raw_dir / "MBTA_Bus_Arrival_Departure_Times_2025" / "2025-01.csv").exists()
    assert not list(tmp_path.rglob("download.zip"))  # zip removed after unzipping
    assert not (tmp_path / "raw" / "2025.partial").exists()
    source = json.loads((raw_dir / "SOURCE.json").read_text())
    assert source["item_id"] == ingest.ITEM_IDS["2025"]
    assert source["portal_modified"] == "2026-10-15T20:12:58+00:00"
    assert source["license"] == "CC0"


def test_failed_download_leaves_no_csvs(tmp_path, monkeypatch):
    def broken_download(url, dest):
        dest.write_bytes(b"half a zip")
        raise OSError("connection reset")

    monkeypatch.setattr(ingest, "_fetch_json", lambda url: ITEM_INFO)
    monkeypatch.setattr(ingest, "_download", broken_download)
    raw_dir = tmp_path / "raw" / "2025"
    with pytest.raises(OSError):
        ingest.ensure_raw(raw_dir, "2025")
    assert not raw_dir.exists()  # nothing moved in, so the next run tries the download again


def test_unknown_year_raises(tmp_path):
    with pytest.raises(ValueError, match="1999"):
        ingest.ensure_raw(tmp_path / "raw" / "1999", "1999")


def test_read_source_for_hand_added_csvs(tmp_path):
    assert "by hand" in ingest.read_source(tmp_path)["note"]
