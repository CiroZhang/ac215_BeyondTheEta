# API

Backend service that serves reliability scores and ranked trip options to the frontend / agent.

## Endpoints
- `GET /health`: liveness check
- `POST /chat` with `{"message": "...", "history": [{"role": "user" or "app", "text": "..."}]}`: returns `{"reply", "trip", "routes", "focus", "notices"}` for the frontend to draw. `history` is the conversation so far, so follow-ups work. `notices` are construction passages from the rag container.

Interactive docs: http://localhost:8000/docs

## How /chat works
`chat.py` runs three steps for each message:
1. **Gemini reads the message** (with the conversation) into trip fields: origin, destination, leave time, route asked about (structured output, `TripRequest` in `schemas.py`).
2. **The code computes the routes** (`reliability.py`): `stops_table.py` gives each bus route's MBTA stop IDs and street names; each bus leg carries the model's input (`route`, `start_id`, `end_id`); routes get usual (median) and latest (90th percentile) minutes and are ranked by latest arrival. Bus departures come from the MBTA V3 API schedule (Monday's, for now): the bus you catch sets `scheduled_time`. **Ciro's model** (`POST http://model:8001/predict`) predicts when that bus reaches the stop where you get off: usual = `predicted`, latest = the top of its 80% `range`. Walk times are estimates (`WALK`, `stops_table.py`).
3. **Gemini writes the reply** from those numbers and the conversation. With no routes (small talk, or a place we don't cover), it says what the app can do.

The route numbers sent to the page always come from step 2, never from Gemini's text. Without `GEMINI_API_KEY`, or if Gemini can't be reached, the chat says so. Only SEC <-> Widener has routes so far. Construction passages come from Leo's search (`GET http://rag:8001/search?q=...`, called in `rag.py`) for the recommended route; Gemini sees them and the page shows them as notices. The api waits for the model and rag containers to be healthy.

## Gemini key
Get a free key at https://aistudio.google.com/apikey (no billing needed; free-tier prompts may be used by Google to improve its products, so don't send anything private). Then from the repo root:
```bash
cp .env.example .env   # paste the key after GEMINI_API_KEY=
```
`.env` is gitignored. Docker Compose passes it to the api container.

## Build & run
From the repo root, build and run this service on its own:
```bash
docker compose run --build --rm --no-deps api
```
Locally (from this folder): `uv run beyond-eta-api`

