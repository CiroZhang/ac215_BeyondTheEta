"""Builds a one-report construction corpus for the rag service in the integration tests, then rag indexes it.

The real reports (hundreds of PDFs from cambridgema.gov) take a long while to download, so the rag container starts
with this one: a PDF dated last week that names Harvard Square (where the test trip's buses stop) and Mount Auburn
Street, with the manifest download.py would have written. ingest.py then indexes it with the real embedding model.
Runs inside the rag container (it needs pymupdf): see tests/integration/docker-compose.yml.
"""
import hashlib
import json
import os
from datetime import date, timedelta
from pathlib import Path

import pymupdf

raw = Path(os.environ.get("RAG_DATA_DIR", "/app/data")) / "raw"
raw.mkdir(parents=True, exist_ok=True)
monday = date.today() - timedelta(days=date.today().weekday() + 7)  # last week's Monday: recent on any time zone
label = f"Week of {monday:%B} {monday.day}"
text = (f"Weekly Construction Highlights, {label}. Lane closure at Harvard Square on Massachusetts Avenue for utility "
        "work, 7 AM to 3 PM. Mount Auburn Street at University Road: sidewalk reconstruction, one lane open, "
        "expect bus delays. Police details will direct traffic.")

pdf = raw / "integration-report.pdf"
document = pymupdf.open()
document.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=11)
document.save(pdf)
url = "https://www.cambridgema.gov/integration-report.pdf"
report = {"year": monday.year, "label": label, "url": url, "filename": pdf.name,
          "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest()}
(raw / "manifest.json").write_text(json.dumps({"source": "integration test", "reports": {url: report}}, indent=2))
print(f"wrote {pdf} ({label})", flush=True)
