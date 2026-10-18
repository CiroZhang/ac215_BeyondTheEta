"""Extract PDF text and store overlapping chunks in local Chroma."""

import json

import chromadb
import pymupdf

from .config import COLLECTION, DATA


def main():
    raw = DATA / "raw"
    pdfs = sorted(raw.glob("*.pdf"))
    if not pdfs:
        raise SystemExit("No PDFs found. Run beyond_eta_rag.download first.")
    manifest = json.loads((raw / "manifest.json").read_text())
    reports = {r["filename"]: r for r in manifest["reports"].values()}
    collection = chromadb.PersistentClient(path=str(DATA / "chroma")).get_or_create_collection(COLLECTION)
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
                for start in range(0, len(words), 100):
                    ids.append(f"{pdf.stem}:{page_number}:{start}")
                    texts.append(" ".join(words[start:start + 120]))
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
    print(f"Indexed {total} chunks from {len(pdfs) - skipped} PDFs; skipped {skipped} unchanged PDFs; database: {DATA / 'chroma'}")


if __name__ == "__main__":
    main()
