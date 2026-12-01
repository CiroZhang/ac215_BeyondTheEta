# RAG

Construction PDFs → chunks → Chroma → retrieved passages.

- Chunking: PyMuPDF extracts text per page; 120-word chunks with 20-word overlap.
- Embeddings: Chroma’s default ONNX `all-MiniLM-L6-v2` model produces 384-dimensional vectors for chunks and queries.

## MS2 data

- Source: [Cambridge Weekly Construction Highlights](https://www.cambridgema.gov/departments/publicworks/cityprojects/weeklyconstructionhighlights).
- Downloads linked reports from 2022 onward; some weeks are missing.
- `data/raw/`: PDFs and source/hash manifest (gitignored).
- `data/chroma/`: persistent vector database (gitignored).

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
- Rebuild the image to pick up new reports.
- Build, deploy and log commands: [root README](../../README.md#deploy-to-google-cloud-cloud-run).
