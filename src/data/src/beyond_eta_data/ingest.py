"""Download a year of MBTA bus arrival/departure CSVs if they aren't on disk yet.

Each year is a public, CC0 zip on the MBTA open data portal (an ArcGIS item). We record the
portal's "modified" time in SOURCE.json because the MBTA re-publishes past years: the 2025 zip
was replaced on 2026-10-15 with slightly larger monthly files.
"""
import json
import logging
import shutil
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("beyond_eta_data")

# "MBTA Bus Arrival Departure Times <year>" items, owned by the portal's MBTAHUB_ADMIN account
ITEM_IDS = {
    "2020": "4c1293151c6c4a069d49e6b85ee68ea4",
    "2021": "2d415555f63b431597721151a7e07a3e",
    "2022": "ef464a75666349f481353f16514c06d0",
    "2023": "b7b36fdb7b3a4728af2fccc78c2ca5b7",
    "2024": "96c77138c3144906bce93d0257531b6a",
    "2025": "924df13d845f4907bb6a6c3ed380d57a",
    "2026": "9d8a8cad277545c984c1b25ed10b7d3c",
}
ITEM_URL = "https://www.arcgis.com/sharing/rest/content/items/{item_id}"


def _fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as resp:
        return json.load(resp)


def _download(url: str, dest: Path) -> None:
    """Stream a URL to a file in 1 MB blocks, logging progress every 50 MB."""
    with urllib.request.urlopen(url, timeout=60) as resp, open(dest, "wb") as out:
        total = int(resp.headers.get("Content-Length", 0))
        done = 0
        for block in iter(lambda: resp.read(1 << 20), b""):
            out.write(block)
            done += len(block)
            if done % (50 << 20) < len(block):
                log.info("downloaded %d of %d MB", done >> 20, total >> 20)


def ensure_raw(raw_dir: Path, year: str) -> None:
    """Make sure raw_dir has the year's CSVs, downloading and unzipping them if it has none."""
    if any(raw_dir.rglob("*.csv")):
        log.info("raw CSVs already in %s, skipping download", raw_dir)
        return
    if year not in ITEM_IDS:
        raise ValueError(f"no download source known for year {year}")

    item_url = ITEM_URL.format(item_id=ITEM_IDS[year])
    info = _fetch_json(item_url + "?f=json")

    # Work in a side folder and move the files in only at the end, so a crash halfway
    # never leaves a partial set of CSVs that a later run would mistake for a full year.
    partial = raw_dir.with_name(raw_dir.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    zip_path = partial / "download.zip"
    log.info("downloading %s from %s", info.get("name"), item_url + "/data")
    _download(item_url + "/data", zip_path)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(partial)  # extractall drops ".." and absolute paths in member names
    zip_path.unlink()

    source = {
        "url": item_url + "/data",
        "item_id": ITEM_IDS[year],
        "title": info.get("title"),
        "license": info.get("licenseInfo"),
        # when the MBTA last published this item, so a re-publish can be told apart
        "portal_modified": datetime.fromtimestamp(info["modified"] / 1000, timezone.utc)
                                   .isoformat(timespec="seconds"),
        "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (partial / "SOURCE.json").write_text(json.dumps(source, indent=2) + "\n")

    raw_dir.mkdir(parents=True, exist_ok=True)
    for item in partial.iterdir():
        item.rename(raw_dir / item.name)
    partial.rmdir()
    log.info("unzipped %d CSVs into %s", len(list(raw_dir.rglob("*.csv"))), raw_dir)


def read_source(raw_dir: Path) -> dict:
    """Where the raw CSVs came from, if they were downloaded by ensure_raw."""
    path = raw_dir / "SOURCE.json"
    if path.exists():
        return json.loads(path.read_text())
    return {"note": "no SOURCE.json: CSVs were added by hand"}
