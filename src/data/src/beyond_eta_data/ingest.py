"""Download a year of MBTA bus arrival/departure CSVs if they aren't on disk yet.

Each year is a public, CC0 zip on the MBTA open data portal (an ArcGIS item). We record the
portal's "modified" time in SOURCE.json because the MBTA re-publishes past years: the 2025 zip
was replaced on 2026-10-15 with slightly larger monthly files. Each run compares it with the
portal and downloads again if the year was re-published.
"""
import json
import logging
import shutil
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from time import sleep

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
SEARCH_URL = "https://www.arcgis.com/sharing/rest/search"
OWNER = "MBTAHUB_ADMIN"


class NotPublished(ValueError):
    """The MBTA hasn't published this year's file (yet): different from a download that failed."""


def item_id(year: str) -> str | None:
    """The portal item for a year: the known ID, or for a newer year, found by its title (None if the
    MBTA hasn't published that year yet). This is how the monthly pipeline picks up 2027 on its own."""
    if year in ITEM_IDS:
        return ITEM_IDS[year]
    title = f"MBTA Bus Arrival Departure Times {year}"
    query = urllib.parse.urlencode({"q": f'title:"{title}" AND owner:{OWNER}', "f": "json"})
    results = _fetch_json(f"{SEARCH_URL}?{query}").get("results", [])
    found = [r["id"] for r in results if r.get("title") == title and r.get("owner") == OWNER]
    return found[0] if found else None


# Waits before trying the MBTA portal again after a failed request: 1, 2 and 4 minutes, so a short outage or network
# blip doesn't cost the month's run. After the last try the error goes up to main(), which uses the year's files
# already on disk if there are any, and otherwise fails the data step (the live model stays, the failed run is emailed).
RETRY_WAITS_S = (60, 120, 240)


def retrying(what: str, call):
    """Run call(), trying again after each wait in RETRY_WAITS_S if the network or the portal fails."""
    for wait in (*RETRY_WAITS_S, None):
        try:
            return call()
        except (OSError, ValueError, zipfile.BadZipFile) as e:  # no connection, timeout, HTTP error, bad answer
            permanent = isinstance(e, urllib.error.HTTPError) and 400 <= e.code < 500 and e.code != 429
            if wait is None or permanent:  # e.g. 404: the item is gone, waiting won't help
                raise
            log.warning("%s failed (%s); trying again in %d s", what, e, wait)
            sleep(wait)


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


def _portal_modified(info: dict) -> str:
    return datetime.fromtimestamp(info["modified"] / 1000, timezone.utc).isoformat(timespec="seconds")


def _redownload_reason(raw_dir: Path, year: str, csvs: list[Path]) -> str | None:
    """Why the CSVs already on disk can't be used as they are, or None if they can.

    Only checked for files we downloaded (they have a SOURCE.json); CSVs added by hand, like
    the committed sample, are used as they are.
    """
    source_path = raw_dir / "SOURCE.json"
    if not source_path.exists():
        return None
    # a finished year has 12 monthly files; fewer means some were deleted
    if int(year) < datetime.now(timezone.utc).year and len(csvs) < 12:
        return f"only {len(csvs)} of 12 monthly CSVs on disk"
    try:
        info = _fetch_json(ITEM_URL.format(item_id=item_id(year)) + "?f=json")
    except (OSError, ValueError, KeyError) as e:  # offline, or the portal changed its format
        log.warning("could not check the portal for a newer %s copy (%s); using the files on disk",
                    year, e)
        return None
    recorded = json.loads(source_path.read_text()).get("portal_modified")
    if _portal_modified(info) != recorded:
        return f"the MBTA re-published {year} on {_portal_modified(info)} (ours is from {recorded})"
    return None


def ensure_raw(raw_dir: Path, year: str) -> None:
    """Make sure raw_dir has the year's CSVs, downloading and unzipping them if needed.

    Downloads when there are none, and replaces the files on disk when some monthly files are
    missing or the MBTA has re-published the year since we downloaded it.
    """
    csvs = sorted(raw_dir.rglob("*.csv"))
    if csvs:
        reason = _redownload_reason(raw_dir, year, csvs)
        if reason is None:
            log.info("raw CSVs already in %s, skipping download", raw_dir)
            return
        log.warning("downloading %s again: %s", year, reason)
    found = item_id(year)
    if found is None:
        raise NotPublished(f"no download source known for year {year}")

    item_url = ITEM_URL.format(item_id=found)
    info = retrying("reading the portal item", lambda: _fetch_json(item_url + "?f=json"))

    # Work in a side folder and move the files in only at the end, so a crash halfway
    # never leaves a partial set of CSVs that a later run would mistake for a full year.
    partial = raw_dir.with_name(raw_dir.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    zip_path = partial / "download.zip"
    log.info("downloading %s from %s", info.get("name"), item_url + "/data")

    def download_and_unzip():  # tried again as a whole: a cut-off download gives a broken zip
        _download(item_url + "/data", zip_path)  # starts the file over each time
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(partial)  # extractall drops ".." and absolute paths in member names
    retrying("downloading the year's zip", download_and_unzip)
    zip_path.unlink()

    source = {
        "url": item_url + "/data",
        "item_id": found,
        "title": info.get("title"),
        "license": info.get("licenseInfo"),
        # when the MBTA last published this item, so a re-publish can be told apart
        "portal_modified": _portal_modified(info),
        "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (partial / "SOURCE.json").write_text(json.dumps(source, indent=2) + "\n")

    # swap the new copy in only now; an older copy is moved aside first and removed after
    old = raw_dir.with_name(raw_dir.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if raw_dir.exists():
        raw_dir.rename(old)
    partial.rename(raw_dir)
    shutil.rmtree(old, ignore_errors=True)
    log.info("unzipped %d CSVs into %s", len(list(raw_dir.rglob("*.csv"))), raw_dir)


def read_source(raw_dir: Path) -> dict:
    """Where the raw CSVs came from, if they were downloaded by ensure_raw."""
    path = raw_dir / "SOURCE.json"
    if path.exists():
        return json.loads(path.read_text())
    return {"note": "no SOURCE.json: CSVs were added by hand"}
