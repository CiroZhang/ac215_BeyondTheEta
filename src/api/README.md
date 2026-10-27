# API

Backend service that answers the page's chat messages with ranked, reliability-scored trip options.

## Endpoints
- `GET /health`: liveness check
- `POST /chat` with `{"message": "...", "history": [{"role": "user" or "app", "text": "..."}]}`: returns `{"reply", "trip", "routes", "focus", "notices"}` for the frontend to draw. `history` is the conversation so far, so follow-ups work.

Interactive docs: http://localhost:8000/docs

Sample run: `samples/api/` has a request, the api's response, and the model, rag and api logs for that one request.

## How /chat works
`chat.py` runs these steps for each message:
1. **Gemini reads the message** (with the conversation) into trip fields: origin, destination, leave time, route asked about (structured output, `TripRequest` in `schemas.py`).
2. **The code computes the routes** (`reliability.py`). `stops_table.py` gives each trip's MBTA stop IDs and walks. The MBTA V3 API schedule (Monday's, for now) gives the next departures. **Ciro's model** (`POST http://model:8001/predict`) predicts when that bus reaches the stop where you get off: usual = `predicted`, latest = the top of its 80% `range`. Routes get usual and latest minutes, a reliability level, and are ranked by latest arrival. Times before 3 AM count as late that night, like the MBTA's own schedule, and a bus with no more trips that night is left out (the reply says so). Walk times are estimates (`WALK` in `reliability.py`, `walk_to_start`/`walk_from_end` in `stops_table.py`).
3. **Construction notices** come from Leo's search (`GET http://rag:8001/search?q=...`, called in `rag.py`) for the route shown. They are past reports found by text search, so they may not apply.
4. **Gemini writes the reply** from those numbers, the notices and the conversation. With no routes (small talk, or a place we don't cover), it says what the app can do.

The route numbers sent to the page always come from step 2, never from Gemini's text. Without `GEMINI_API_KEY`, or if Gemini can't be reached, the chat says so. Only SEC <-> Widener has routes so far. The api waits for the model and rag containers to be healthy.

Known limit: the model's 80% range is one fixed width for every route and hour, so every bus currently scores Medium.

## Gemini key
Get a free key at https://aistudio.google.com/apikey (no billing needed; free-tier prompts may be used by Google to improve its products, so don't send anything private). Then from the repo root:
```bash
cp .env.example .env   # paste the key after GEMINI_API_KEY=
```
`.env` is gitignored. Docker Compose passes it to the api container.

## Build & run
From the repo root, run the api with the model it needs:
```bash
docker compose up --build --no-deps model api
```
It only runs inside Docker, because it reaches the model and rag containers by name.

