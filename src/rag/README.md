# RAG

Construction PDFs → chunks → Chroma → retrieved passages.

- Chunking: PyMuPDF extracts text per page; 120-word chunks with 20-word overlap.
- Embeddings: Chroma’s default ONNX `all-MiniLM-L6-v2` model produces 384-dimensional vectors for chunks and queries.

## MS2 data

- Source: [Cambridge Weekly Construction Highlights](https://www.cambridgema.gov/departments/publicworks/cityprojects/weeklyconstructionhighlights).
- Downloads linked reports from 2022 onward; some weeks are missing.
- `data/raw/`: PDFs and source/hash manifest (gitignored; versioned with DVC, see below).
- `data/chroma/`: persistent vector database and its `index_manifest.json` (gitignored; versioned with DVC).

## Index versioning

Every index `ingest.py` builds gets a **version ID**: a 12-character hash of each report's SHA-256, the chunk
settings (120 words, a new chunk every 100), the embedding model (`all-MiniLM-L6-v2`) and `ingest.py` itself. The
same reports and settings always give the same ID; a new or changed report, a different chunk size or an edited
`ingest.py` give a new one. Reports whose PDF is no longer in `data/raw/` are removed from the index, so the ID
matches what is searchable.

`ingest.py` writes the version to `data/chroma/index_manifest.json` with when the index was built, how many
reports and chunks it holds, the newest report, and the chunk and embedding settings. The running service reports
it, so you can tell which index is live, including the one built into a Cloud Run image:
- `GET /health` → `{"status": "ok", "index_version": "96726ce3a6a9"}`
- `GET /version` → the whole manifest ([API docs](../../docs/ms4/api/API.md#get-version))

**Stored versions (DVC).** `data/raw/` (the PDFs and their manifest) and `data/chroma/` (the index) are tracked
with DVC in the same remote as the MBTA data, `gs://beyond-the-eta-ml/dvc`. Git holds the pointer files
`src/rag/data/raw.dvc` and `src/rag/data/chroma.dvc`. From the repo root:
```bash
dvc pull src/rag/data/raw.dvc src/rag/data/chroma.dvc   # get the reports and index for this commit
```
After downloading new reports and re-ingesting, record and upload the new version:
```bash
uv run --locked python -m beyond_eta_rag.download && uv run --locked python -m beyond_eta_rag.ingest   # in src/rag
dvc add src/rag/data/raw src/rag/data/chroma                                                          # repo root
git add src/rag/data/raw.dvc src/rag/data/chroma.dvc && git commit -m "RAG: index <version>"
dvc push
```
Going back to an older index: check out its commit and `dvc pull` (or `dvc checkout`).

## Local pipeline

From the repository root:

```bash
cd src/rag
uv sync --locked
uv run --locked beyond-eta-rag
```

- Uses the RAG service's `.venv` and `uv.lock`.
- First ingestion downloads the embedding model; no API key required.
- `--skip-download`: use saved PDFs.
- `--question "..."`: change the sample question.
- `RAG_DATA_DIR`: optional data directory override.

## Individual steps

From `src/rag`:

```bash
uv run --locked python -m beyond_eta_rag.download
uv run --locked python -m beyond_eta_rag.ingest
uv run --locked python -m beyond_eta_rag.query "Construction on Mount Auburn Street"
```

- Downloader: `--refresh` re-downloads PDFs.
- Query: three passages with report labels, pages, and source URLs.
- No date filtering, route mapping, or generated LLM answer yet.
- Our MS2 run log and an example query with its output are in [`research/rag-ms2/`](../../research/rag-ms2/README.md).

## Docker

From the repository root, with Docker Desktop running:

```bash
# Validate configuration
docker compose config --quiet

# Full pipeline: data → model + RAG → API
docker compose up --build

# Check that data and model exited with code 0 (rag, api, and frontend keep running)
docker compose ps -a

# Query saved data without downloading or ingesting again
docker compose run --rm --no-deps rag uv run --locked python -m beyond_eta_rag.query "Construction on Mount Auburn Street"

# Stop/remove containers; keep data and cache
docker compose down
```

RAG only:

```bash
docker compose run --build --rm --no-deps rag
```

- In the full pipeline rag keeps running afterwards and serves `/search?q=...` to the api.
  The search server is a FastAPI app: `GET /search?q=...`, `GET /health`, and interactive docs at `/docs`
  (http://localhost:8002/docs under Docker Compose). Full reference: [`docs/ms4/api/API.md`](../../docs/ms4/api/API.md#6-rag-construction-report-search).
- Embedding cache: persistent `rag-model-cache` volume.
- First run needs internet and may take several minutes.
- Expected RAG log: download → ingest → query → three passages with sources.
- Avoid running local and Docker database writers simultaneously.

## Cloud Run (MS3)

Deployed as the `rag` service: https://rag-229039346162.us-east4.run.app/search?q=...

- The image downloads and indexes the reports at build time, so the service starts with its index ready.
- On Cloud Run only the search server runs (`python -m beyond_eta_rag.serve`); the api finds it through `RAG_URL`.
- Rebuild the image to pick up new reports; `GET /version` on the deployed service shows which index it holds.
- Build, deploy and log commands: [root README](../../README.md#deploy-to-google-cloud-cloud-run).
