# Checks retrieval: the closest passage comes first, both from the command line (query.py) and from GET /search,
# the endpoint the api calls, which must answer in the shape the api reads: text, report, page, url.
import json
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer

import pytest

from beyond_eta_rag import ingest, query, serve


@pytest.fixture
def indexed(add_report):
    add_report("mtauburn", ["Daily single lane closure on Mount Auburn Street for ductbank excavation"],
               label="Week of May 12")
    add_report("massave", ["Sewer repairs on Massachusetts Avenue near Porter Square"], label="Week of July 21")
    ingest.main()


@pytest.fixture
def search_url(indexed, monkeypatch):
    """Runs serve.py's request handler on a free local port; returns its address."""
    handler = {}

    class Capture:
        def __init__(self, address, handler_class):
            handler["class"] = handler_class

        def serve_forever(self):
            pass

    monkeypatch.setattr(serve, "HTTPServer", Capture)
    serve.main()
    server = HTTPServer(("127.0.0.1", 0), handler["class"])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/search"
    server.shutdown()


def test_query_prints_the_closest_passage_first(indexed, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["query", "lane closure Mount Auburn Street"])
    query.main()
    out = capsys.readouterr().out
    assert out.index("Mount Auburn") < out.index("Massachusetts")
    assert "2025 Week of May 12 | page 1" in out


def test_query_before_ingest_exits(data_dir, monkeypatch):
    monkeypatch.setattr("sys.argv", ["query", "anything"])
    with pytest.raises(SystemExit, match="ingest first"):
        query.main()


def test_search_answers_in_the_shape_the_api_reads(search_url):
    with urllib.request.urlopen(f"{search_url}?q=Mount+Auburn+lane+closure") as response:
        assert response.headers["Content-Type"] == "application/json"
        passages = json.load(response)
    assert 1 <= len(passages) <= 3
    assert set(passages[0]) == {"text", "report", "page", "url"}
    assert "Mount Auburn" in passages[0]["text"]
    assert passages[0]["report"] == "2025 Week of May 12" and passages[0]["page"] == 1


def test_search_without_a_question_is_400(search_url):
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(search_url)
    assert error.value.code == 400
