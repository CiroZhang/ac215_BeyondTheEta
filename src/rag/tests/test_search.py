# Checks retrieval: the closest passage comes first, both from the command line (query.py) and from GET /search,
# the endpoint the api calls, which must answer in the shape the api reads: text, report, page, url.
import pytest
from fastapi.testclient import TestClient

from beyond_eta_rag import ingest, query, serve


@pytest.fixture
def indexed(add_report):
    add_report("mtauburn", ["Daily single lane closure on Mount Auburn Street for ductbank excavation"],
               label="Week of May 12")
    add_report("massave", ["Sewer repairs on Massachusetts Avenue near Porter Square"], label="Week of July 21")
    ingest.main()


@pytest.fixture
def client(indexed):
    """serve.py's app, started the way uvicorn starts it (the index is opened at startup)."""
    with TestClient(serve.app) as client:
        yield client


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


def test_search_answers_in_the_shape_the_api_reads(client):
    response = client.get("/search", params={"q": "Mount Auburn lane closure"})
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"
    passages = response.json()
    assert 1 <= len(passages) <= 3
    assert set(passages[0]) == {"text", "report", "page", "url"}
    assert "Mount Auburn" in passages[0]["text"]
    assert passages[0]["report"] == "2025 Week of May 12" and passages[0]["page"] == 1


@pytest.mark.parametrize("params", [{}, {"q": ""}])
def test_search_without_a_question_is_422(client, params):
    assert client.get("/search", params=params).status_code == 422


# GET /health answers once the index is open, with the index's version ID.
def test_health(client):
    health = client.get("/health").json()
    assert health["status"] == "ok" and len(health["index_version"]) == 12


# GET /version returns the index manifest: version, report count, newest report, chunk and embedding settings.
def test_version_says_what_the_index_was_built_from(client):
    built = client.get("/version").json()
    assert built["index_version"] == client.get("/health").json()["index_version"]
    assert (built["reports"], built["newest_report"]) == (2, "2025 Week of July 21")
    assert built["chunk_words"] == 120 and built["embedding_model"] == "all-MiniLM-L6-v2"


# An index built before versioning still serves, with no version on /health and a 404 on /version.
def test_index_without_a_manifest_has_no_version(client, data_dir):
    (data_dir / "chroma" / ingest.MANIFEST).unlink()  # an index built before versioning
    with TestClient(serve.app) as fresh:
        assert fresh.get("/health").json()["index_version"] is None
        assert fresh.get("/version").status_code == 404


def test_interactive_docs_list_search(client):
    assert client.get("/docs").status_code == 200
    assert "/search" in client.get("/openapi.json").json()["paths"]


def test_server_does_not_start_without_an_index(data_dir):
    with pytest.raises(Exception, match="does not exist"), TestClient(serve.app):
        pass
