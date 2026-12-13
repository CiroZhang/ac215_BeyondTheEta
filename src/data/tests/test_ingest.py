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


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """No real waiting between tries; the waits asked for are kept so tests can check them."""
    asked = []
    monkeypatch.setattr(ingest, "sleep", asked.append)
    return asked


@pytest.fixture
def fake_portal(monkeypatch):
    monkeypatch.setattr(ingest, "_fetch_json", lambda url: ITEM_INFO)
    monkeypatch.setattr(ingest, "_download", fake_download)


# What it checks: when CSVs are already on disk without a SOURCE.json (added by hand), nothing is downloaded.
# Why it matters: otherwise every run would re-download a large zip, and hand-added samples would be overwritten.
def test_skips_download_when_csvs_exist(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw" / "2025"
    raw_dir.mkdir(parents=True)
    (raw_dir / "2025-01.csv").write_text("service_date\n")
    monkeypatch.setattr(ingest, "_download", must_not_download)
    ingest.ensure_raw(raw_dir, "2025")


# What it checks: with no CSVs, the year is downloaded, unzipped, the zip removed, and SOURCE.json written.
# Why it matters: without this the pipeline has no raw data, and no record of which portal copy it came from.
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


# What it checks: a download that keeps failing is tried 4 times (waits 1, 2, 4 min) and leaves no partial CSVs.
# Why it matters: a half-downloaded year would look complete and the model would train on missing months.
def test_failed_download_leaves_no_csvs(tmp_path, monkeypatch, waits):
    def broken_download(url, dest):
        dest.write_bytes(b"half a zip")
        raise OSError("connection reset")

    monkeypatch.setattr(ingest, "_fetch_json", lambda url: ITEM_INFO)
    monkeypatch.setattr(ingest, "_download", broken_download)
    raw_dir = tmp_path / "raw" / "2025"
    with pytest.raises(OSError):
        ingest.ensure_raw(raw_dir, "2025")
    assert not raw_dir.exists()  # nothing moved in, so the next run tries the download again
    assert waits == [60, 120, 240]  # tried 4 times, waiting 1, 2 and 4 minutes, before giving up


# What it checks: a download that fails twice (once cut off as a broken zip) is retried and works after 1 and 2 min.
# Why it matters: a short network blip would otherwise cost the whole monthly run.
def test_download_is_tried_again_after_a_failure(tmp_path, monkeypatch, waits):
    tries = []

    def flaky_download(url, dest):
        tries.append(url)
        if len(tries) == 1:
            raise OSError("connection reset")
        if len(tries) == 2:
            dest.write_bytes(b"half a zip")  # cut off: not a zip
            return
        fake_download(url, dest)

    monkeypatch.setattr(ingest, "_fetch_json", lambda url: ITEM_INFO)
    monkeypatch.setattr(ingest, "_download", flaky_download)
    raw_dir = tmp_path / "raw" / "2025"
    ingest.ensure_raw(raw_dir, "2025")
    assert (raw_dir / "MBTA_Bus_Arrival_Departure_Times_2025" / "2025-01.csv").exists()
    assert len(tries) == 3 and waits == [60, 120]


def downloaded_year(raw_dir, months=12, portal_modified="2026-10-15T20:12:58+00:00"):
    """A raw folder as ensure_raw leaves it: monthly CSVs plus SOURCE.json."""
    folder = raw_dir / "MBTA_Bus_Arrival_Departure_Times_2025"
    folder.mkdir(parents=True)
    for m in range(1, months + 1):
        (folder / f"2025-{m:02d}.csv").write_text("service_date\nold copy\n")
    (raw_dir / "SOURCE.json").write_text(json.dumps({"portal_modified": portal_modified}))


# What it checks: a downloaded year is not downloaded again when the portal's modified time matches SOURCE.json.
# Why it matters: re-downloading the same year every month would waste time and bandwidth.
def test_skips_download_when_portal_unchanged(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw" / "2025"
    downloaded_year(raw_dir)
    monkeypatch.setattr(ingest, "_fetch_json", lambda url: ITEM_INFO)
    monkeypatch.setattr(ingest, "_download", must_not_download)
    ingest.ensure_raw(raw_dir, "2025")


# What it checks: when the MBTA re-publishes a year, the new copy replaces the old files and SOURCE.json.
# Why it matters: the model would keep training on an outdated copy of the data.
def test_republished_year_is_downloaded_again(tmp_path, fake_portal):
    raw_dir = tmp_path / "raw" / "2025"
    downloaded_year(raw_dir, portal_modified="2025-06-01T00:00:00+00:00")  # an older copy
    ingest.ensure_raw(raw_dir, "2025")

    csvs = list(raw_dir.rglob("*.csv"))
    assert [p.name for p in csvs] == ["2025-01.csv"]  # the new copy replaced the old one
    assert "old copy" not in csvs[0].read_text()
    source = json.loads((raw_dir / "SOURCE.json").read_text())
    assert source["portal_modified"] == "2026-10-15T20:12:58+00:00"
    assert not (tmp_path / "raw" / "2025.old").exists()


# What it checks: a finished year with only 11 of 12 monthly CSVs is downloaded again.
# Why it matters: a deleted month would silently leave a gap in the training data.
def test_missing_months_are_downloaded_again(tmp_path, fake_portal):
    raw_dir = tmp_path / "raw" / "2025"
    downloaded_year(raw_dir, months=11)  # e.g. one monthly file was deleted
    ingest.ensure_raw(raw_dir, "2025")
    assert "old copy" not in (raw_dir / "MBTA_Bus_Arrival_Departure_Times_2025" /
                              "2025-01.csv").read_text()


# What it checks: when the portal can't be reached, the 12 CSVs already on disk are used and nothing is downloaded.
# Why it matters: being offline would otherwise fail the run even though the data is already there.
def test_offline_keeps_files_on_disk(tmp_path, monkeypatch):
    def offline(url):
        raise OSError("no internet")

    raw_dir = tmp_path / "raw" / "2025"
    downloaded_year(raw_dir)
    monkeypatch.setattr(ingest, "_fetch_json", offline)
    monkeypatch.setattr(ingest, "_download", must_not_download)
    ingest.ensure_raw(raw_dir, "2025")
    assert len(list(raw_dir.rglob("*.csv"))) == 12


# What it checks: asking for a year with no known download (1999) raises an error naming the year.
# Why it matters: the pipeline would otherwise carry on with no data instead of failing clearly.
def test_unknown_year_raises(tmp_path):
    with pytest.raises(ValueError, match="1999"):
        ingest.ensure_raw(tmp_path / "raw" / "1999", "1999")


# What it checks: with no SOURCE.json, read_source returns a note saying the CSVs were added by hand.
# Why it matters: the manifest would otherwise have no record of where the raw data came from.
def test_read_source_for_hand_added_csvs(tmp_path):
    assert "by hand" in ingest.read_source(tmp_path)["note"]


# What it checks: a permanent HTTP error (404: the item is gone) fails at once, with no retries or waits.
# Why it matters: waiting 7 minutes wouldn't help, it would only delay the failed run and its alert.
def test_permanent_http_error_is_not_retried(tmp_path, monkeypatch, waits):
    import urllib.error

    def gone(url, dest):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    monkeypatch.setattr(ingest, "_fetch_json", lambda url: ITEM_INFO)
    monkeypatch.setattr(ingest, "_download", gone)
    with pytest.raises(urllib.error.HTTPError):
        ingest.ensure_raw(tmp_path / "raw" / "2025", "2025")
    assert waits == []
