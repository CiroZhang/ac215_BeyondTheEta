# RAG

Development of RAG for the user-facing LLM that will 
present model results interactively and use RAG for 
factoring in qualitative details. 

## MS2 data

Construction data was downloaded from [Cambridge Weekly Construction Highlights](https://www.cambridgema.gov/departments/publicworks/cityprojects/weeklyconstructionhighlights).

## Local development

From the repository root:

```bash
cd src/rag
uv sync --locked
uv run --locked beyond-eta-rag
```

`uv sync` creates the local `.venv`. Dependencies are recorded in `pyproject.toml`
and `uv.lock`; no runtime packages are needed for this placeholder.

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
