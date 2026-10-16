# RAG

Development of RAG for the user-facing LLM that will 
present model results interactively and use RAG for 
factoring in qualitative details. 

## MS2 data

Construction data is downloaded from [Cambridge Weekly Construction Highlights](https://www.cambridgema.gov/departments/publicworks/cityprojects/weeklyconstructionhighlights).

Download all linked reports from 2022 onward (matching our model data). 
Run before testing RAG, pdfs themselves are not saved in repo for both
data size and privacy/legality reasons. 

```bash
cd src/rag
uv run --locked python -m beyond_eta_rag.download
```

PDFs and a source/hash manifest are saved in `src/rag/data/raw/` and ignored by
Git and Docker builds. Reruns skip existing PDFs; add `--refresh` to re-download.
Only reports listed on the source page are available, so some weeks are missing.
The downloader uses Python's standard library; no extra packages are needed.

Then index the PDFs and search their text (from `src/rag`):

```bash
uv run --locked python -m beyond_eta_rag.ingest
uv run --locked python -m beyond_eta_rag.query "Construction on Mount Auburn Street"
```

Ingestion extracts page text, splits it into overlapping chunks, and embeds it
with Chroma's default local model (downloaded on first use). The database is
saved in `data/chroma/` and ignored by Git. Reruns replace each PDF's chunks.
Queries return three matching text passages with report labels, page numbers,
and source URLs. This baseline searches all years; it does not filter dates,
map routes to streets, or generate an LLM answer.

## Local development

From the repository root:

```bash
cd src/rag
uv sync --locked
uv run --locked beyond-eta-rag
```

`uv sync` creates the local `.venv`. Dependencies are recorded in `pyproject.toml`
and `uv.lock`.

## Docker

From the repository root, run this service alone:

```bash
docker compose run --build --rm --no-deps rag
```

Or run the full skeleton:

```bash
docker compose up --build
```

The data service runs first. Model and RAG then run independently; the API starts
only after both finish successfully. Docker Desktop must be running.
