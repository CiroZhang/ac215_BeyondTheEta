# Checks the search question sent to Leo's rag container and the notices built from its answer.
# Uses the fake rag from conftest.py; one test replaces it with a rag that can't be reached.
from urllib.error import URLError
from urllib.parse import quote

from beyond_eta_api import rag
from beyond_eta_api.rag import construction_notices
from beyond_eta_api.reliability import score
from beyond_eta_api.schemas import Leg

ROUTE = score(name="Bus 66", bus=[1, 5], times=[], legs=[
    Leg(label="Walk to N Harvard St @ Western Ave", med=4, p90=5),
    Leg(label="Bus 66 to Harvard Upper Busway", med=9, p90=16),
])


def test_searches_with_the_route_steps_and_keeps_two_short_notices(services):
    notices = construction_notices(ROUTE)
    question = "Construction on Walk to N Harvard St @ Western Ave, Bus 66 to Harvard Upper Busway"
    assert services.urls() == [f"{rag.RAG_URL}/search?q={quote(question)}"]
    assert [n.report for n in notices] == ["2025 Week of May 5", "2025 Week of June 9"]
    assert notices[0].text == " ".join(f"word{i}" for i in range(30)) + " …"
    assert notices[0].url == "https://example.org/may5.pdf"


def test_rag_down_gives_no_notices(monkeypatch):
    def down(url, timeout):
        raise URLError("connection refused")

    monkeypatch.setattr(rag, "urlopen", down)
    assert construction_notices(ROUTE) == []
