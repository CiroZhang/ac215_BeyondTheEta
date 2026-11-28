# API

Backend service that answers the page's chat messages with ranked, reliability-scored trip options.

## Endpoints
- `GET /health`: liveness check
- `POST /chat` with `{"message": "...", "history": [{"role": "user" or "app", "text": "..."}]}`: returns `{"reply", "trip", "routes", "focus", "notices"}` for the frontend to draw. `history` is the conversation so far, so follow-ups work. The message must be 1–500 characters, otherwise the api answers 422. Past the chat limit (below) it answers `429` with `{"detail": "<message for the page>"}`.

Interactive docs: http://localhost:8000/docs locally, https://api-229039346162.us-east4.run.app/docs deployed. How it is deployed: [Deploy to Google Cloud](../../README.md#deploy-to-google-cloud-cloud-run) in the main README.

Sample run: `samples/api/` has a request, the api's response, and the model, rag and api logs for that one request.

## How /chat works
`chat.py` runs these steps for each message:
1. **Gemini reads the message** (with the conversation) into trip fields: origin, destination, leave time, route asked about (structured output, `TripRequest` in `schemas.py`).
2. **The code computes the routes** (`reliability.py`). `stops_table.py` gives each trip's MBTA stop IDs and walks. The MBTA V3 API schedule (Monday's, for now) gives the next departures. **Ciro's model** (`POST http://model:8001/predict`) predicts when that bus reaches the stop where you get off: usual = `predicted`, latest = the top of its 80% `range`. Routes get usual and latest minutes, a reliability level, and are ranked by latest arrival. A requested leave time before 3 AM counts as late that night. The MBTA and model responses already contain dates; those dates are kept when calculating durations, so crossing midnight or 3 AM does not create negative trips. A bus with no more trips that night is left out (the reply says so). Walk times are estimates (`WALK` in `reliability.py`, `walk_to_start`/`walk_from_end` in `stops_table.py`).
3. **Construction notices** come from Leo's search (`GET http://rag:8001/search?q=...`, called in `rag.py`) for the route shown. They are past reports found by text search, so they may not apply.
4. **Gemini writes the reply** from those numbers, the notices and the conversation. With no routes (small talk, or a place we don't cover), it says what the app can do.

The route numbers sent to the page always come from step 2, never from Gemini's text. If Gemini can't be reached (no Google Cloud login, or an outage), the chat says so. Only SEC <-> Widener has routes so far. The api waits for the model and rag containers to be healthy.

Known limits:
- On Cloud Run the services scale to zero when idle. The model takes about 30 s to start again (it loads the four forests), but the api waits only 10 s for it, so the first chat after idle can fail; sending it again works once the model is up. The api waits 5 s for rag, so a slow rag start leaves that reply without construction notices.
- The last SEC-side Bus 66 (about 1:30 AM) ends at Harvard Sq @ Garden St, not the Upper Busway, but is still shown as going to the Upper Busway.
- A failed MBTA/model request or a malformed clock time returned by Gemini still causes an API error. These cases do not produce substitute travel times.

## Reading the code
Start at `chat()` in `app.py`: FastAPI has already checked the request against `ChatRequest`, and `chat()` hands it to `chat_reply()` in `chat.py`, which runs steps 1–4 above in order. Every function starts with two comment lines: what it does, then who calls it and what it hands off to.

## Gemini through Vertex AI
The api uses Gemini through Vertex AI in our Google Cloud project `beyond-the-eta`, so there is no API key. Google checks who is calling and whether they may use Vertex AI in that project, and the project is billed.

On your laptop, the api uses your own Google login. Once:
1. Ask Yanyu to add your Google account to the project with the **Vertex AI User** role.
2. Install the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and run `gcloud auth application-default login`.

That saves a login file at `~/.config/gcloud/application_default_credentials.json` (macOS/Linux). `docker-compose.yml` shares it with the api container, read-only, at `/app/adc.json` and sets `GOOGLE_CLOUD_PROJECT` and `GOOGLE_APPLICATION_CREDENTIALS`. The file is never copied into the image or committed. On Cloud Run the api uses its service account instead, so no file is needed.

## Settings
| Variable | Default | What it is |
| --- | --- | --- |
| `GOOGLE_CLOUD_PROJECT` | (set in `docker-compose.yml`) | Google Cloud project Gemini runs in and bills to |
| `MODEL_URL` | `http://model:8001/predict` | Ciro's model; set to its Cloud Run address there |
| `RAG_URL` | `http://rag:8001` | Leo's rag; set to its Cloud Run address there |
| `CHAT_LIMIT_PER_MINUTE` | `20` | Chats this api copy answers per minute, from all visitors together (`ratelimit.py`) |
| `CHAT_LIMIT_PER_DAY` | `500` | Chats this api copy answers per day, Boston time; past either limit `/chat` answers 429 before calling Gemini |

## Build & run
From the repo root, get the model's forests first (not in git; without them the model container stops and the api never starts), then run the api with the containers it needs:
```bash
gcloud storage cp "gs://beyond-the-eta-ml/models/ff5237b7d195/live_model/live_forest_*.joblib" src/model-deploy/weights/
docker compose up --build --no-deps model rag api
```
Locally it reaches the model and rag containers by name, unless `MODEL_URL` / `RAG_URL` are set.

## Tests
From `src/api`:
```bash
uv sync
uv run pytest --cov=beyond_eta_api --cov-report=term-missing
```
The tests run offline: Gemini, the MBTA, Ciro's model and Leo's rag are replaced with fixed answers (`tests/conftest.py`), so they need no login, containers or internet, and cost nothing. They check:
- `test_api.py`: `/health`; `/chat` end to end (routes ranked with hand-worked usual and latest times, focus, trip, notices, both directions); small talk; Gemini unreachable or unreadable, for reading and for writing; late-night buses left out and trips across midnight; no time given means now in Boston; bad messages rejected with 422.
- `test_reliability.py`: scoring and reliability levels, building a bus route, ranking, times after midnight, the coming Monday, what the MBTA and the model are asked, and the `MODEL_URL` / `RAG_URL` settings.
- `test_chat.py`: the facts Gemini writes from, clock formatting, and that Gemini is called through Vertex AI in our project.
- `test_rag.py`: the construction search question, keeping 2 short notices, and the rag being down.
- `test_ratelimit.py`: the per-minute and per-day chat limits (with a fake clock), that a refused chat doesn't count, that `/chat` answers 429 without calling Gemini or any service, and that `/health` is never limited.

They don't check Gemini's wording, the live services, or the deployed app.
