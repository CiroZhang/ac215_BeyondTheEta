"""Extract PDF text and store overlapping chunks in local Chroma.

Each built index gets a version ID (a hash of the PDFs, the chunk settings, the embedding model and this code),
written to index_manifest.json next to the index, so you can tell which reports a running rag service searches.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import chromadb
import pymupdf

from .config import COLLECTION, DATA

CHUNK_WORDS = 120  # words per chunk; short chunks suit the default embedding model
CHUNK_STEP = 100  # a new chunk starts every 100 words, so neighbouring chunks overlap by 20
EMBEDDING_MODEL = "all-MiniLM-L6-v2"  # Chroma's default embedding model (384-dimensional ONNX)
MANIFEST = "index_manifest.json"


def index_version(pdf_hashes: list[str]) -> str:
    """A 12-character ID for an index: the same PDFs, chunk settings, embedding model and code give the same ID,
    and a new or changed report, a different chunk size or an edited ingest.py give a new one."""
    key = json.dumps({"pdfs": sorted(pdf_hashes), "chunk_words": CHUNK_WORDS, "chunk_step": CHUNK_STEP,
                      "embedding_model": EMBEDDING_MODEL,
                      "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}, sort_keys=True)
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def report_date(report: dict) -> str:
    """The report's week as YYYY-MM-DD ("Week of May 12" in 2025 -> 2025-05-12), or its year when the label differs."""
    try:
        return datetime.strptime(f"{report['label'].removeprefix('Week of ')} {report['year']}", "%B %d %Y").date().isoformat()
    except ValueError:
        return str(report["year"])


def write_manifest(chroma_dir: Path, reports: list[dict], chunks: int) -> dict:
    """Records what the index was built from, next to the index, for serve.py's /version and for DVC."""
    newest = max(reports, key=report_date)
    manifest = {
        "index_version": index_version([r["sha256"] for r in reports]),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reports": len(reports),
        "chunks": chunks,
        "newest_report": f"{newest['year']} {newest['label']}",
        "report_years": [min(r["year"] for r in reports), max(r["year"] for r in reports)],
        "chunk_words": CHUNK_WORDS,
        "chunk_step": CHUNK_STEP,
        "embedding_model": EMBEDDING_MODEL,
    }
    (chroma_dir / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main():
    raw = DATA / "raw"
    pdfs = sorted(raw.glob("*.pdf"))
    if not pdfs:
        raise SystemExit("No PDFs found. Run beyond_eta_rag.download first.")
    manifest = json.loads((raw / "manifest.json").read_text())
    reports = {r["filename"]: r for r in manifest["reports"].values()}
    chroma_dir = DATA / "chroma"
    collection = chromadb.PersistentClient(path=str(chroma_dir)).get_or_create_collection(COLLECTION)
    # a report whose PDF is gone would otherwise stay searchable and not match the index version
    on_disk = {pdf.name for pdf in pdfs}
    for name in {m["filename"] for m in collection.get(include=["metadatas"])["metadatas"]} - on_disk:
        collection.delete(where={"filename": name})
        print(f"Removed {name}: no longer in raw/", flush=True)
    total = skipped = 0
    for pdf in pdfs:
        report = reports[pdf.name]
        # skip anything already indexed with same content by hash
        indexed = collection.get(where={"filename": pdf.name}, limit=1, include=["metadatas"])["metadatas"]
        if indexed and indexed[0].get("sha256") == report["sha256"]:
            skipped += 1
            continue
        ids, texts, metadata = [], [], []
        with pymupdf.open(pdf) as document:
            for page_number, page in enumerate(document, start=1):
                words = page.get_text(sort=True).split()
                if not words:
                    print(f"Warning: no text in {pdf.name}, page {page_number}", flush=True)
                # Short chunks suit the default embedding model; overlap preserves context.
                for start in range(0, len(words), CHUNK_STEP):
                    ids.append(f"{pdf.stem}:{page_number}:{start}")
                    texts.append(" ".join(words[start:start + CHUNK_WORDS]))
                    metadata.append({
                        "filename": pdf.name, "page": page_number,
                        "source_url": report["url"], "sha256": report["sha256"],
                        "report_year": report["year"], "report_label": report["label"],
                    })
        if not texts:
            raise SystemExit(f"No extractable text in {pdf.name}; OCR may be needed.")
        # Replace this PDF's chunks so reruns do not duplicate old text.
        collection.delete(where={"filename": pdf.name})
        for start in range(0, len(ids), 64):
            collection.upsert(ids=ids[start:start + 64], documents=texts[start:start + 64],
                              metadatas=metadata[start:start + 64])
        total += len(ids)
        print(f"Indexed {pdf.name}: {len(ids)} chunks", flush=True)
    built = write_manifest(chroma_dir, [reports[pdf.name] for pdf in pdfs], collection.count())
    print(f"Indexed {total} chunks from {len(pdfs) - skipped} PDFs; skipped {skipped} unchanged PDFs; database: {chroma_dir}")
    print(f"Index version {built['index_version']}: {built['reports']} reports, newest {built['newest_report']}")


if __name__ == "__main__":
    main()
