# Finds recent Cambridge construction reports that name a street the bus uses, so the reply can point them out.
# chat_reply() calls construction_notices() with the stops of the buses shown; this file asks Leo's rag container to search.
import json
import os
import re
from datetime import date, datetime
from urllib.parse import quote
from urllib.request import urlopen

from .reliability import log_event, today
from .schemas import Notice
from .stops_table import STOPS, TOWNS

# The address of Leo's rag container: its name on the Docker network, unless the RAG_URL setting gives another (on Cloud Run).
# construction_notices() sends its searches here.
RAG_URL = os.environ.get("RAG_URL", "http://rag:8001")

REPORTS_TOWN = "Cambridge"  # the reports are Cambridge's weekly construction highlights
RECENT_DAYS = 28  # a report counts as current if its week started at most this many days ago

# Short and long forms of street types, so "Mass Ave" in a report matches the stop name "Massachusetts Ave".
STREET_TYPES = {"St": "Street", "Ave": "Avenue", "Rd": "Road", "Sq": "Square", "Blvd": "Boulevard", "Dr": "Drive",
                "Pl": "Place", "Pkwy": "Parkway"}
# Other names for the first part of a street name.
NAME_FORMS = {"Massachusetts": ["Massachusetts", "Mass"], "Mt": ["Mt", "Mount"]}
# Stops whose names hold no street: the Harvard busway is under Harvard Square.
STOP_STREETS = {"Harvard": ["Harvard Sq"]}


# Picks the street names out of an MBTA stop name: "Massachusetts Ave @ Prospect St" gives both streets,
# "77 Massachusetts Ave" gives Massachusetts Ave, and a name without a street type ("Nubian") gives none.
# cambridge_streets() calls it for each stop.
def stop_streets(stop_name: str) -> list[str]:
    if stop_name in STOP_STREETS:
        return STOP_STREETS[stop_name]
    streets = []
    for part in re.split(r" @ | opp ", stop_name.split(" - ")[0]):
        part = re.sub(r"^\d+\s+", "", part.strip())  # a house number, as in "77 Massachusetts Ave"
        if part.split()[-1] in STREET_TYPES:
            streets.append(part)
    return streets


# Gives the streets named by the stops that are in Cambridge, in order, without repeats.
# construction_notices() searches with them; none means the buses don't stop in Cambridge.
def cambridge_streets(stop_ids: list[str]) -> list[str]:
    streets = []
    for stop_id in stop_ids:
        if TOWNS.get(stop_id) == REPORTS_TOWN:
            streets += [street for street in stop_streets(STOPS[stop_id][0]) if street not in streets]
    return streets


# Says whether a passage names a street, in any of its usual spellings ("Mass Ave", "Massachusetts Avenue",
# "Mount Auburn Street"). Whole words only, so "Massachusetts Hall" doesn't count as Massachusetts Ave.
def names_street(text: str, street: str) -> bool:
    name, street_type = street.rsplit(" ", 1)
    first, *rest = name.split(" ", 1)
    names = [" ".join([form, *rest]) for form in NAME_FORMS.get(first, [first])]
    pattern = rf"\b(?:{'|'.join(map(re.escape, names))})\.?\s+(?:{street_type}|{STREET_TYPES[street_type]})\b\.?"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


# Gives the date a report's week starts, from its name ("2026 Week of November 9"), or None if the name doesn't say.
def report_week(report: str) -> date | None:
    found = re.match(r"(\d{4}) Week of ([A-Za-z]+) (\d{1,2})", report)
    if not found:
        return None
    try:
        return datetime.strptime(" ".join(found.groups()), "%Y %B %d").date()
    except ValueError:
        return None


# Searches the construction reports for the Cambridge streets the buses use, and keeps at most 2 passages that are from
# the last RECENT_DAYS days and name one of those streets, cut to 30 words. No Cambridge stop, nothing recent and
# relevant, or the rag container unreachable (logged) all give no notices. Called by chat_reply().
def construction_notices(stop_ids: list[str]) -> list[Notice]:
    streets = cambridge_streets(stop_ids)
    if not streets:
        return []
    search_url = f"{RAG_URL}/search?q={quote('Construction on ' + ', '.join(streets))}"
    try:
        with urlopen(search_url, timeout=5) as response:
            search_results = json.load(response)
    except (OSError, ValueError) as err:
        log_event("WARNING", "rag_failed", error=err)
        return []

    notices = []
    for result in search_results:
        week = report_week(result["report"])
        recent = week is not None and 0 <= (today() - week).days <= RECENT_DAYS
        if recent and any(names_street(result["text"], street) for street in streets):
            first_words = " ".join(result["text"].split()[:30])
            notices.append(Notice(text=first_words + " …", report=result["report"], page=result["page"], url=result["url"]))
    return notices[:2]
