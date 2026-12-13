# Checks how PDFs become searchable chunks: chunk size and overlap, the report details kept with each chunk,
# and that reruns skip unchanged reports and replace changed ones without duplicates.
import json

import chromadb
import pytest
from conftest import words

from beyond_eta_rag import ingest
from beyond_eta_rag.config import COLLECTION


def stored(data_dir):
    return chromadb.PersistentClient(path=str(data_dir / "chroma")).get_collection(COLLECTION)


# What it checks: A page is split into 120-word chunks starting every 100 words (20 overlap); the last one is shorter.
# Why it matters: Wrong chunking would cut passages badly, so search would return less useful text to the chatbot.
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


# What it checks: Each chunk keeps its filename, page, report year and label, source URL and sha256.
# Why it matters: Without these the api could not tell riders which report and page an answer came from.
def test_each_chunk_keeps_its_report_and_page(data_dir, add_report):
    name = add_report("a", ["first page text", "second page text"], year=2024, label="Week of June 3")
    ingest.main()
    metadatas = stored(data_dir).get(include=["metadatas"])["metadatas"]
    assert sorted(m["page"] for m in metadatas) == [1, 2]
    for m in metadatas:
        assert m["filename"] == name
        assert (m["report_year"], m["report_label"]) == (2024, "Week of June 3")
        assert m["source_url"].endswith(name) and len(m["sha256"]) == 64


# What it checks: Running ingest again skips an unchanged report and keeps the same 3 chunks.
# Why it matters: Reruns would re-embed everything or add duplicate chunks to the index.
def test_rerun_skips_unchanged_reports(data_dir, add_report, capsys):
    add_report("a", [words(250)])
    ingest.main()
    ingest.main()
    assert "skipped 1 unchanged PDFs" in capsys.readouterr().out
    assert stored(data_dir).count() == 3


# What it checks: A report whose content changed has its old chunks removed and replaced by the new ones.
# Why it matters: Old and new text would both be searchable, giving riders outdated or duplicate passages.
def test_changed_report_replaces_its_old_chunks(data_dir, add_report):
    add_report("a", [words(250)])
    ingest.main()
    add_report("a", ["lane closure on Mount Auburn Street"])  # same file, new content and hash
    ingest.main()
    assert stored(data_dir).get()["documents"] == ["lane closure on Mount Auburn Street"]


# What it checks: Ingest with no PDFs exits with "No PDFs found".
# Why it matters: An empty index would be built silently and the chatbot would find nothing.
def test_no_pdfs_exits_with_a_hint(data_dir):
    with pytest.raises(SystemExit, match="No PDFs found"):
        ingest.main()


# What it checks: A PDF with no extractable text makes ingest exit with "No extractable text".
# Why it matters: A scanned or blank report would be skipped silently instead of being flagged to the team.
def test_pdf_without_text_exits(data_dir, add_report):
    add_report("blank", [""])
    with pytest.raises(SystemExit, match="No extractable text"):
        ingest.main()


# What it checks: The index version ID ignores PDF order but changes with a new or changed report or chunk settings.
# Why it matters: The version on /health and /version would not tell the team which index is being served.
def test_index_version_is_stable_and_changes_with_any_input(monkeypatch):
    base = ingest.index_version(["a", "b"])
    assert len(base) == 12
    assert ingest.index_version(["b", "a"]) == base  # the order of the PDFs doesn't matter
    assert ingest.index_version(["a", "c"]) != base  # a new or changed report
    monkeypatch.setattr(ingest, "CHUNK_WORDS", 200)
    assert ingest.index_version(["a", "b"]) != base  # different chunk settings


# What it checks: Ingest writes index_manifest.json: version ID, report and chunk counts, newest report and years.
# Why it matters: /version reads this file, so without it the team cannot see what the served index was built from.
def test_ingest_writes_the_index_manifest(data_dir, add_report):
    add_report("a", [words(250)], year=2024, label="Week of June 3")
    add_report("b", ["lane closure on Mount Auburn Street"], year=2025, label="Week of May 12")
    ingest.main()
    built = json.loads((data_dir / "chroma" / ingest.MANIFEST).read_text())
    raw = json.loads((data_dir / "raw" / "manifest.json").read_text())
    assert built["index_version"] == ingest.index_version([r["sha256"] for r in raw["reports"].values()])
    assert (built["reports"], built["chunks"]) == (2, 4)
    assert built["newest_report"] == "2025 Week of May 12" and built["report_years"] == [2024, 2025]


# What it checks: Adding a report and running ingest again gives a new index version.
# Why it matters: A new index would look the same as the old one, so the team could not tell it was updated.
def test_a_new_report_gives_a_new_index_version(data_dir, add_report):
    add_report("a", [words(250)])
    ingest.main()
    first = json.loads((data_dir / "chroma" / ingest.MANIFEST).read_text())["index_version"]
    add_report("b", ["sewer repairs on Massachusetts Avenue"], label="Week of July 21")
    ingest.main()
    assert json.loads((data_dir / "chroma" / ingest.MANIFEST).read_text())["index_version"] != first


# What it checks: A report whose PDF was removed from raw/ is dropped from the index on the next ingest.
# Why it matters: Removed reports would stay searchable and the index version would not match what is in it.
def test_a_removed_report_leaves_the_index(data_dir, add_report):
    add_report("a", [words(250)])
    gone = add_report("b", ["sewer repairs on Massachusetts Avenue"])
    ingest.main()
    (data_dir / "raw" / gone).unlink()
    ingest.main()
    assert {m["filename"] for m in stored(data_dir).get(include=["metadatas"])["metadatas"]} == {"2025-a.pdf"}
