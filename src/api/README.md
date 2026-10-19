# API

Backend service that serves reliability scores and ranked trip options to the frontend / agent.

## Endpoints
- `GET /health`: liveness check
- `POST /chat` with `{"message": "..."}`: returns `{"reply", "trip", "routes", "focus", "notices"}` for the frontend to draw. The trip leaves now, in Boston time

`/chat` is the harness (`chat.py`). Right now a scripted stand-in writes the reply; later Gemini writes it, calling the reliability code (`reliability.py`) and the RAG search as tools. Each route comes with usual (median) and latest (90th percentile) minutes, a reliability level, and Google's estimate, ranked by latest arrival. The route numbers always come from `reliability.py`, never from the reply text. `notices` are construction passages from the rag container.

Interactive docs: http://localhost:8000/docs

## Plan
The routes are sample numbers for now. Next: load the model artifact from `src/model` and pull live data from the MBTA V3 API.

## Build & run
From the repo root, build and run this service on its own:
```bash
docker compose run --build --rm --no-deps api
```
Locally (from this folder): `uv run beyond-eta-api`

Tests (from this folder): `uv run pytest`
