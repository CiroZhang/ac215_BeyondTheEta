# API

Backend service that serves reliability scores and ranked trip options to the frontend / agent.

## Endpoints
- `GET /health`: liveness check
- `GET /reliability?origin=...&destination=...`: route options with usual (median) and latest (90th percentile) minutes, a reliability level, and Google's estimate, ranked by latest arrival
- `POST /chat` with `{"message": "...", "leave_at": "HH:MM"}`: returns `{"reply", "trip", "routes", "focus"}` for the frontend to draw

`/chat` is the harness. Right now a scripted stand-in writes the reply; later Gemini writes it, calling `/reliability` (and the RAG search) as tools. The route numbers always come from the reliability code, never from the reply text.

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
