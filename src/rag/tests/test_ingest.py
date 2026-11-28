# Checks how PDFs become searchable chunks: chunk size and overlap, the report details kept with each chunk,
# and that reruns skip unchanged reports and replace changed ones without duplicates.
import chromadb
import pytest
from conftest import words

from beyond_eta_rag import ingest
from beyond_eta_rag.config import COLLECTION


def stored(data_dir):
    return chromadb.PersistentClient(path=str(data_dir / "chroma")).get_collection(COLLECTION)


def test_chunks_are_120_words_starting_every_100(data_dir, add_report):
    name = add_report("a", [words(250)])
    ingest.main()
    chunks = stored(data_dir).get(include=["documents", "metadatas"])
    by_id = dict(zip(chunks["ids"], chunks["documents"]))
    stem = name.removesuffix(".pdf")
    assert sorted(by_id) == [f"{stem}:1:0", f"{stem}:1:100", f"{stem}:1:200"]
    assert by_id[f"{stem}:1:0"].split() == words(120).split()
    assert by_id[f"{stem}:1:100"].split()[0] == "w100"  # 20 words overlap with the chunk before
    assert len(by_id[f"{stem}:1:200"].split()) == 50


def test_each_chunk_keeps_its_report_and_page(data_dir, add_report):
    name = add_report("a", ["first page text", "second page text"], year=2024, label="Week of June 3")
    ingest.main()
    metadatas = stored(data_dir).get(include=["metadatas"])["metadatas"]
    assert sorted(m["page"] for m in metadatas) == [1, 2]
    for m in metadatas:
        assert m["filename"] == name
        assert (m["report_year"], m["report_label"]) == (2024, "Week of June 3")
        assert m["source_url"].endswith(name) and len(m["sha256"]) == 64


def test_rerun_skips_unchanged_reports(data_dir, add_report, capsys):
    add_report("a", [words(250)])
    ingest.main()
    ingest.main()
    assert "skipped 1 unchanged PDFs" in capsys.readouterr().out
    assert stored(data_dir).count() == 3


def test_changed_report_replaces_its_old_chunks(data_dir, add_report):
    add_report("a", [words(250)])
    ingest.main()
    add_report("a", ["lane closure on Mount Auburn Street"])  # same file, new content and hash
    ingest.main()
    assert stored(data_dir).get()["documents"] == ["lane closure on Mount Auburn Street"]


def test_no_pdfs_exits_with_a_hint(data_dir):
    with pytest.raises(SystemExit, match="No PDFs found"):
        ingest.main()


def test_pdf_without_text_exits(data_dir, add_report):
    add_report("blank", [""])
    with pytest.raises(SystemExit, match="No extractable text"):
        ingest.main()
