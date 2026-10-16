# RAG

Construction PDFs → chunks → Chroma → retrieved passages.

## MS2 data

- Source: [Cambridge Weekly Construction Highlights](https://www.cambridgema.gov/departments/publicworks/cityprojects/weeklyconstructionhighlights).
- Downloads linked reports from 2022 onward; some weeks are missing.
- `data/raw/`: PDFs and source/hash manifest (gitignored).
- `data/chroma/`: persistent vector database (gitignored).
- Downloads skip existing PDFs; ingestion replaces each PDF's chunks.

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

## Docker

From the repository root, with Docker Desktop running:

```bash
# Validate configuration
docker compose config --quiet

# Full pipeline: data → model + RAG → API
docker compose up --build

# Confirm all four services exited with code 0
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

- PDFs/database: `./src/rag/data` mounted at `/app/data`.
- Embedding cache: persistent `rag-model-cache` volume.
- First run needs internet and may take several minutes.
- Expected RAG log: download → ingest → query → three passages with sources.
- Avoid running local and Docker database writers simultaneously.
