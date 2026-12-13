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


# What it checks: Street names come from stop names ("@", "opp", numbers, "- Dawes Island"); Harvard is Harvard Sq.
# Why it matters: Construction on the rider's streets would be missed if the wrong streets were searched.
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


# What it checks: Only Cambridge stops' streets are searched, each once; Bus 66 Nubian to Coolidge Corner gets none.
# Why it matters: Riders would get Cambridge construction notices for streets in other towns.
def test_only_cambridge_stops_are_searched():
    assert cambridge_streets(["64", "102", "75"]) == ["Massachusetts Ave", "Prospect St"]
    assert cambridge_streets(["64000", "1526"]) == []


# What it checks: A street is found as "Mass Ave", "Massachusetts Avenue" or "Mass. Ave.", not "Massachusetts Hall".
# Why it matters: Reports naming the street another way would be missed, or unrelated places taken for the street.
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


# What it checks: "2026 Week of November 9" gives 11/9/2026; a name with no week, or an impossible date, gives None.
# Why it matters: Old reports could be shown as recent, or an odd report name could crash the search.
def test_report_weeks_come_from_the_report_names():
    assert report_week("2026 Week of November 9") == date(2026, 11, 9)
    assert report_week("Special bulletin") is None
    assert report_week("2026 Week of February 30") is None  # not a real date


# What it checks: At 2 AM on 11/26 in UTC, today is still 11/25, the date in Boston.
# Why it matters: Today decides which reports are recent, so a UTC server would pick the wrong reports at night.
def test_today_is_the_date_in_boston(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    utc_now = datetime(2026, 11, 26, 2, 0, tzinfo=UTC)
    monkeypatch.setattr(reliability, "datetime", SimpleNamespace(now=lambda tz: utc_now.astimezone(tz)))
    assert real_today() == date(2026, 11, 25)


# What it checks: Bus 86's streets get one rag search; recent Harvard Sq and Mt Auburn St reports are kept (30 words).
# Why it matters: Riders would miss construction on their route, or see the 2024 report or the Massachusetts Hall one.
def test_keeps_recent_reports_that_name_a_street_on_the_route(services):
    notices = construction_notices(["2561", "2074", "76123"])
    assert services.urls() == [f"{rag.RAG_URL}/search?q={quote('Construction on Mt Auburn St, University Rd, Harvard Sq')}"]
    assert [(n.report, n.page) for n in notices] == [("2026 Week of November 9", 2), ("2026 Week of November 16", 1)]
    assert notices[0].text.endswith(" …") and len(notices[0].text.split()) == 31  # 30 words and the ellipsis


# What it checks: A trip with no Cambridge stops gets no notices and sends no request to rag.
# Why it matters: We'd waste rag calls and time on trips the reports can't cover.
def test_a_trip_outside_cambridge_asks_nothing(services):
    assert construction_notices(["64000", "1526"]) == []
    assert services.urls() == []


# What it checks: If today were 12/31/2026, the 11/9 and 11/16 reports (more than 28 days old) are left out.
# Why it matters: Riders would be warned about construction that has likely finished.
def test_old_reports_are_left_out(monkeypatch):
    monkeypatch.setattr(rag, "today", lambda: date(2026, 12, 31))
    assert construction_notices(["2561", "2074", "76123"]) == []


# What it checks: When rag can't be reached, there are no notices and a rag_failed event is logged.
# Why it matters: A rag outage would otherwise break the chat, and the team wouldn't see it in the logs.
def test_rag_down_gives_no_notices_and_is_logged(monkeypatch, capsys):
    def down(url, timeout):
        raise URLError("connection refused")

    monkeypatch.setattr(rag, "urlopen", down)
    assert construction_notices(["2074"]) == []
    assert json.loads(capsys.readouterr().out)["event"] == "rag_failed"
