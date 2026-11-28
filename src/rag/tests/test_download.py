# Checks finding the weekly report links on the city's page and downloading them, with the website replaced by a fake,
# so nothing reaches cambridgema.gov.
import json

import pytest

from beyond_eta_rag import download

PAGE = b"""
<h2>2026</h2>
<a href="/-/media/Files/2026/minutes01052026.pdf">Week of January 5</a>
<a href="https://example.org/minutes01122026.pdf">Week of January 12</a>
<a href="/news/roadwork">Week of January 19</a>
<a href="/-/media/Files/2026/agenda.pdf">Meeting agenda</a>
<h2>2025</h2>
<a href="/-/media/Files/2025/minutes12292025.pdf">Week of  December 29</a>
<h2>2021</h2>
<a href="/-/media/Files/2021/minutes03012021.pdf">Week of March 1</a>
"""
BASE = "https://www.cambridgema.gov/-/media/Files"


@pytest.fixture
def site(monkeypatch):
    """A fake website: the source page, and a PDF at every other address. Records what was fetched."""
    fetched = []

    def fetch(url):
        fetched.append(url)
        return PAGE if url == download.SOURCE else b"%PDF-1.4 " + url.encode()

    monkeypatch.setattr(download, "fetch", fetch)
    monkeypatch.setattr(download.time, "sleep", lambda seconds: None)
    return fetched


def run(monkeypatch, *args):
    monkeypatch.setattr("sys.argv", ["download", *args])
    download.main()


def test_keeps_only_weekly_pdfs_on_the_city_site_with_their_year():
    links = download.ReportLinks()
    links.feed(PAGE.decode())
    assert {r["url"]: (r["year"], r["label"]) for r in links.reports.values()} == {
        f"{BASE}/2026/minutes01052026.pdf": (2026, "Week of January 5"),
        f"{BASE}/2025/minutes12292025.pdf": (2025, "Week of December 29"),
        f"{BASE}/2021/minutes03012021.pdf": (2021, "Week of March 1"),
    }


def test_downloads_reports_from_2022_and_records_them(data_dir, site, monkeypatch):
    run(monkeypatch)
    manifest = json.loads((data_dir / "raw" / "manifest.json").read_text())
    assert sorted(manifest["reports"]) == [f"{BASE}/2025/minutes12292025.pdf", f"{BASE}/2026/minutes01052026.pdf"]
    for report in manifest["reports"].values():
        assert (data_dir / "raw" / report["filename"]).read_bytes().startswith(b"%PDF-")
        assert report["filename"].startswith(str(report["year"])) and len(report["sha256"]) == 64


def test_existing_pdfs_are_not_downloaded_again(data_dir, site, monkeypatch):
    run(monkeypatch)
    site.clear()
    run(monkeypatch)
    assert site == [download.SOURCE]


def test_start_year_and_limit(data_dir, site, monkeypatch):
    run(monkeypatch, "--start-year", "2026", "--limit", "1")
    manifest = json.loads((data_dir / "raw" / "manifest.json").read_text())
    assert list(manifest["reports"]) == [f"{BASE}/2026/minutes01052026.pdf"]


def test_non_pdf_answer_fails_and_leaves_no_file(data_dir, site, monkeypatch):
    monkeypatch.setattr(download, "fetch", lambda url: PAGE if url == download.SOURCE else b"<html>Not found</html>")
    with pytest.raises(SystemExit) as exit_:
        run(monkeypatch)
    assert exit_.value.code == 1
    assert not list((data_dir / "raw").glob("*.pdf*"))


def test_page_without_report_links_exits(data_dir, monkeypatch):
    monkeypatch.setattr(download, "fetch", lambda url: b"<p>Page moved</p>")
    with pytest.raises(SystemExit, match="No matching PDF links"):
        run(monkeypatch)


def test_fetch_retries_before_giving_up(monkeypatch):
    calls = []

    def urlopen(request, timeout):
        calls.append(request.full_url)
        raise OSError("connection reset")

    monkeypatch.setattr(download, "urlopen", urlopen)
    monkeypatch.setattr(download.time, "sleep", lambda seconds: None)
    with pytest.raises(OSError):
        download.fetch("https://www.cambridgema.gov/x.pdf")
    assert len(calls) == 3
