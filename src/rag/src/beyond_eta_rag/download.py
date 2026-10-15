"""Download linked Cambridge construction PDFs from 2022 onward (stdlib only)."""

import argparse
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

SOURCE = "https://www.cambridgema.gov/departments/publicworks/cityprojects/weeklyconstructionhighlights"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "data" / "raw"


class ReportLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.year = None
        self.link = None
        self.label = []
        self.reports = {}

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.link = dict(attrs).get("href")
            self.label = []

    def handle_data(self, text):
        if self.link is not None:
            self.label.append(text)
        elif re.fullmatch(r"20\d{2}", text.strip()):
            self.year = int(text.strip())

    def handle_endtag(self, tag):
        if tag != "a" or self.link is None:
            return
        url = urljoin(SOURCE, self.link)
        label = " ".join("".join(self.label).split())
        if (self.year and label.lower().startswith("week of")
                and urlsplit(url).path.lower().endswith(".pdf")
                and urlsplit(url).hostname == "www.cambridgema.gov"):
            self.reports[url] = {"year": self.year, "label": label, "url": url}
        self.link = None


def fetch(url):
    request = Request(url, headers={"User-Agent": "BeyondTheETA-AC215/0.1"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-year", type=int, default=2022)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--limit", type=int, help="Download only the first N links (smoke test).")
    parser.add_argument("--refresh", action="store_true", help="Re-download existing PDFs.")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    links = ReportLinks()
    links.feed(fetch(SOURCE).decode("utf-8-sig"))
    reports = [r for r in links.reports.values() if r["year"] >= args.start_year]
    if not reports:
        raise SystemExit("No matching PDF links found; check the source page structure.")
    if args.limit:
        reports = reports[:args.limit]
    args.output.mkdir(parents=True, exist_ok=True)
    manifest_path = args.output / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"source": SOURCE, "reports": {}}
    failures = []
    for report in reports:
        url = report["url"]
        # URL hash avoids collisions; the year comes from the page, not filenames.
        filename = f"{report['year']}-{hashlib.sha256(url.encode()).hexdigest()[:16]}.pdf"
        target = args.output / filename
        try:
            existing = target.read_bytes() if target.exists() else b""
            downloaded = args.refresh or not existing.startswith(b"%PDF-")
            content = fetch(url) if downloaded else existing
            if not content.startswith(b"%PDF-"):
                raise ValueError("Response is not a PDF")
            if downloaded:
                temporary = target.with_suffix(".pdf.part")
                temporary.write_bytes(content)
                temporary.replace(target)
            previous = manifest["reports"].get(url, {})
            manifest["reports"][url] = {
                **report, "filename": filename,
                "sha256": hashlib.sha256(content).hexdigest(),
                "downloaded_at": datetime.now(timezone.utc).isoformat() if downloaded else previous.get("downloaded_at"),
            }
            temporary = manifest_path.with_suffix(".json.part")
            temporary.write_text(json.dumps(manifest, indent=2) + "\n")
            temporary.replace(manifest_path)
            print(f"{'Downloaded' if downloaded else 'Skipped'} {report['year']} {report['label']}: {filename}", flush=True)
            if downloaded:
                time.sleep(0.5)
        except (OSError, ValueError) as error:
            failures.append(url)
            print(f"FAILED {url}: {error}", flush=True)
    print(f"Finished: {len(reports) - len(failures)}/{len(reports)} PDFs available in {args.output}")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
