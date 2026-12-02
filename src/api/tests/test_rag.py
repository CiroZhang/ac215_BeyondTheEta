# Checks the construction search: which streets are searched (only Cambridge stops), and which reports are kept
# (recent ones that name one of those streets). Uses the fake rag and the fixed date (11/25/2026) from conftest.py.
import json
from datetime import date
from urllib.error import URLError
from urllib.parse import quote

import pytest

from beyond_eta_api import rag, reliability
from beyond_eta_api.rag import cambridge_streets, construction_notices, names_street, report_week, stop_streets
from beyond_eta_api.rag import today as real_today  # imported before conftest.py replaces rag.today for each test


@pytest.mark.parametrize("stop_name, streets", [
    ("Massachusetts Ave @ Prospect St", ["Massachusetts Ave", "Prospect St"]),
    ("Massachusetts Ave opp Holyoke St", ["Massachusetts Ave", "Holyoke St"]),
    ("77 Massachusetts Ave", ["Massachusetts Ave"]),
    ("Harvard Sq @ Garden St - Dawes Island", ["Harvard Sq", "Garden St"]),
    ("Harvard", ["Harvard Sq"]),  # the busway, under Harvard Square
    ("Nubian", []),
])
def test_streets_come_from_the_stop_names(stop_name, streets):
    assert stop_streets(stop_name) == streets


# Bus 1 from Nubian (Boston) through Mass Ave @ Prospect St and 84 Mass Ave (both Cambridge): only Cambridge streets,
# each once. Bus 66 from Nubian to Coolidge Corner never stops in Cambridge.
def test_only_cambridge_stops_are_searched():
    assert cambridge_streets(["64", "102", "75"]) == ["Massachusetts Ave", "Prospect St"]
    assert cambridge_streets(["64000", "1526"]) == []


@pytest.mark.parametrize("text, street, named", [
    ("Lane closure on Mass Ave near Central Square", "Massachusetts Ave", True),
    ("Work on Massachusetts Avenue all week", "Massachusetts Ave", True),
    ("Mass. Ave. closed at Prospect", "Massachusetts Ave", True),
    ("Lane closure on Mount Auburn Street", "Mt Auburn St", True),
    ("Paving the Massachusetts Hall walkway", "Massachusetts Ave", False),
    ("Prospect Street detour", "Prospect St", True),
    ("Prospect Hill", "Prospect St", False),
])
def test_a_street_is_found_in_any_usual_spelling(text, street, named):
    assert names_street(text, street) is named


def test_report_weeks_come_from_the_report_names():
    assert report_week("2026 Week of November 9") == date(2026, 11, 9)
    assert report_week("Special bulletin") is None
    assert report_week("2026 Week of February 30") is None  # not a real date


# 2 AM on 11/26 in UTC is still 11/25 in Boston, which decides which reports are recent.
def test_today_is_the_date_in_boston(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    utc_now = datetime(2026, 11, 26, 2, 0, tzinfo=UTC)
    monkeypatch.setattr(reliability, "datetime", SimpleNamespace(now=lambda tz: utc_now.astimezone(tz)))
    assert real_today() == date(2026, 11, 25)


# Bus 86 passes Mt Auburn St @ University Rd and stops at the Harvard busway: the recent reports naming Harvard Square
# and Mount Auburn Street are kept; the 2024 report and the one naming only Massachusetts Hall are not.
def test_keeps_recent_reports_that_name_a_street_on_the_route(services):
    notices = construction_notices(["2561", "2074", "76123"])
    assert services.urls() == [f"{rag.RAG_URL}/search?q={quote('Construction on Mt Auburn St, University Rd, Harvard Sq')}"]
    assert [(n.report, n.page) for n in notices] == [("2026 Week of November 9", 2), ("2026 Week of November 16", 1)]
    assert notices[0].text.endswith(" …") and len(notices[0].text.split()) == 31  # 30 words and the ellipsis


def test_a_trip_outside_cambridge_asks_nothing(services):
    assert construction_notices(["64000", "1526"]) == []
    assert services.urls() == []


# Reports from 11/9 and 11/16 are too old if today were 12/31/2026 (more than 28 days).
def test_old_reports_are_left_out(monkeypatch):
    monkeypatch.setattr(rag, "today", lambda: date(2026, 12, 31))
    assert construction_notices(["2561", "2074", "76123"]) == []


def test_rag_down_gives_no_notices_and_is_logged(monkeypatch, capsys):
    def down(url, timeout):
        raise URLError("connection refused")

    monkeypatch.setattr(rag, "urlopen", down)
    assert construction_notices(["2074"]) == []
    assert json.loads(capsys.readouterr().out)["event"] == "rag_failed"
