# API

Backend service that answers the page's chat messages with ranked, reliability-scored trip options.

## Endpoints
- `GET /health`: liveness check
- `POST /warm`: answers `202 {"status": "waking"}` at once, then wakes the model (its `/health`) and rag (one search) in the background, at most once a minute. The page calls it when it opens, so on Cloud Run the services are awake by the first question.
- `POST /chat` with `{"message": "...", "history": [{"role": "user" or "app", "text": "..."}]}`: returns `{"reply", "trips", "notices", "alerts"}` for the frontend to draw: `trips` has one entry per leg (`{"trip": {"origin", "destination", "leave_at"}, "routes": [...], "focus"}`, several when the trip has stops, empty when there is no trip to show); each route has its `name` ("Bus 66", "Bus 66 → Bus 1" for two buses with a change, "Walk"), `legs` (steps with usual `med` and latest `p90` minutes), totals `med`/`p90`, `level` (`"High"`, `"Medium"`, `"Low"`, or `null` when timed by the timetable only), `departures` (of the first bus), `path` (map points) and `bus` (`[start, end]` indexes in `path` of each bus part, two for a change; `null` for walking). `history` is the conversation so far, so follow-ups work. The message must be 1–500 characters, otherwise the api answers 422. Past the chat limit (below) it answers `429` with `{"detail": "<message for the page>"}`.

Interactive docs: http://localhost:8000/docs locally, https://api-229039346162.us-east4.run.app/docs deployed. How it is deployed: [Deploy to Google Cloud](../../README.md#deploy-to-google-cloud-cloud-run) in the main README.

Sample run: `samples/api/` has a request, the api's response, and the model, rag and api logs for that one request.

## How /chat works
`chat.py` runs these steps for each message:
1. **Gemini reads the message** (with the conversation) into trip fields: origin, any stops on the way (in order), destination, leave time, route asked about (structured output, `TripRequest` in `schemas.py`). The start and destination must be names from our places list (or `"other"` for a place we don't cover, or empty when missing or unclear); Gemini gets the list and its nicknames ("the SEC", "HBS", "Dudley Square").
2. **The code finds the buses** (`places.py`, `plan_trip()` in `chat.py`). Each place's coordinates come from the list. For each route, it takes the trip the model knows (`RIDES`) with the least walking: a boarding stop near the start and a stop near the destination, each within 900 m in a straight line. The walks to and from the bus follow the streets: their minutes and paths were looked up once from the OpenStreetMap walking router (`WALKS`, 348 place–stop pairs). Walking the whole way is asked from that router (`walk_route()`), once per pair of places, then remembered; if the router can't be reached, the straight-line distance × 1.3 ÷ 80 m per minute and a straight line are used, and the failure is logged (`walk_router_failed`). The map line goes start → walk to the stop → the bus's street path from stop to stop (the part of the MBTA's path for that route that passes both stops, `street_line()`) → walk to the destination. **Two buses with one change** are offered only when no single bus connects the places (`transfer_options()`): the first bus to a stop that the second route serves, or one within 300 m; for each pair of routes the quickest by usual minutes, and the 2 quickest overall. The second bus is the next one leaving after the first usually arrives plus the walk between stops; if the first bus's latest arrival would miss it, the wait step says "a late Bus 66 can miss it" and the route is rated Low. Walking the whole way is offered up to 60 minutes. With one place missing, the reply asks for it; with a place we don't cover or no bus between the two, the reply says so. **A trip with stops** ("MIT to Widener to the SEC") is planned leg by leg: each later leg starts when you'd usually arrive by the recommended route of the leg before, and after a leg with no route the rest isn't planned.
3. **The code computes the routes** (`reliability.py`). The MBTA V3 API schedule gives the next departures, from today's timetable (`service_day()`: buses until 3 AM count as the day before, and a leave time more than 30 minutes ago means tomorrow, which the reply says). **Ciro's model** (`POST http://model:8001/predict`) predicts when that bus reaches the stop where you get off: usual = `predicted`, latest = the top of its 80% `range`. Each bus route's steps are: walk to the stop, wait for the bus (by the timetable; left out when the bus is due as you arrive), ride (the model's usual and latest), walk to the destination. Routes get usual and latest minutes counted from when you leave, a reliability level, and are ranked by latest arrival. A requested leave time before 3 AM counts as late that night. The MBTA and model responses already contain dates; those dates are kept when calculating durations, so crossing midnight or 3 AM does not create negative trips. A bus with no more trips that night is left out (the reply says so).
4. **Construction notices** come from Leo's search (`GET http://rag:8001/search?q=...`, called in `rag.py`) over Cambridge's weekly construction reports. Because the reports cover Cambridge only, the api searches only for the buses shown that stop in Cambridge (each stop's town is in `TOWNS`), asking about the streets in those stops' names ("Massachusetts Ave @ Prospect St" gives Massachusetts Ave and Prospect St). It keeps at most 2 passages that are from reports of the last 28 days (the week in the report's name) and name one of those streets in any usual spelling ("Mass Ave", "Massachusetts Avenue"); otherwise the reply has no notice. The rag returns only its 3 closest passages from an index that isn't refreshed, so today most searches keep nothing (see Known limits).
5. **MBTA alerts on the proposed routes** (`alerts.py`). The api asks the MBTA for all alerts on our routes (one call, remembered for 2 minutes, 4 s timeout) and keeps only those that matter to this trip: in effect when the leg starts, and either about a whole route one of its buses uses (a delay, a detour) or about the stop where you get on or off (moved, closed, skipped). Each has `affects` (the proposed routes it touches), `effect` and the MBTA's `header`. The page shows them beside the routes and adds a heads-up to each affected route's line; `alerts` is `null` when the MBTA's alerts couldn't be reached.
6. **Gemini writes the reply** from those numbers, the notices, the alerts (only if there are any, so it is never given alerts that don't concern the trip) and the conversation. With no routes (small talk, or a place we don't cover), it says what the app can do.

**When a service fails.** Every MBTA and model request is tried once more after 1 second (the model gets 30 s per try, the MBTA 5 s). The bus options are timed at the same time, up to 4 at once (`PARALLEL` in `reliability.py`), and the walking router is asked alongside them, so a chat waits for the slowest call, not for all of them in turn. If the model still doesn't answer, that bus is timed by the MBTA timetable instead (`timetable_arrival()`): it shows with no reliability level ("Timetable only") and is ranked after the predicted routes. If the MBTA doesn't answer, that bus is left out and the reply says its times can't be reached, so the chat still answers with walking. If rag doesn't answer, the reply has no construction notices. If the MBTA's alerts don't answer, the reply has none and the page says they can't be reached; the failure is remembered for 2 minutes so each chat doesn't wait again. If Gemini can't be reached, the chat says so.

**Logs.** The api writes one JSON line per chat (`"event": "chat"`: the trip, leave time, each route's minutes and level, unavailable buses, notices, whether the reply was written, seconds taken) and one per retry or failure (`retry`, `model_failed`, `mbta_failed`, `rag_failed`, `gemini_failed`). Cloud Logging stores the fields so they can be searched, e.g. `jsonPayload.event="mbta_failed"`.

The route numbers sent to the page always come from steps 2–3, never from Gemini's text. The api waits for the model and rag containers to be healthy.

**The places and stops** (`stops_table.py`, generated once, not typed by hand):
- `STOPS`: the 289 timepoint stops on the 30 routes that begin or end a trip below (`STOPS`, `RIDES`, `TOWNS` and `SHAPES` are generated by `make_stops_table.py`). The model knows only timepoints, because the MBTA records actual arrival times only there.
- `RIDES`: every trip Ciro's model can predict (`src/model-deploy/weights/ride_times.json`), keeping only trips whose two stops that route serves at least 10 times a day in the MBTA timetable (checked 11/25/2026). The 2025 data also lists stops a route no longer serves (e.g. the 70 at Green St), and rare bus-yard trips.
- `PLACES`: 84 places riders can name, each with one of our stops within 900 m; coordinates looked up once from OpenStreetMap (Back Bay is placed near Mass Ave and Newbury St, where the bus stops). `NICKNAMES`: other names for some of them, including neighborhoods ("Brighton" is Brighton Center).
- `SHAPES`: each route's street paths from the MBTA (`/shapes`), as encoded polylines, for the map. To add a place, add its name and coordinates to `PLACES`; `test_places.py` checks it has a stop within walking distance.

Known limits:
- On Cloud Run the services scale to zero when idle, and the model takes about 30 s to start again (it loads the four forests). The page's `/warm` call wakes it when the page opens; if a chat still reaches a sleeping model, the api waits 30 s and tries once more, so the chat is slow (about 30–40 s) rather than failing. The api waits 5 s for rag, so a reply sent while rag is still starting has no construction notices.
- Places only work along the 30 routes, with at most one change between them (about 2% of place pairs have neither a direct bus nor one change).
- Walking the whole way relies on a free, fair-use OpenStreetMap router (`WALK_ROUTER_URL`); when it's down, the straight-line estimate is used.
- Construction notices: Leo's rag returns only its 3 closest passages, has no date filter, and its reports were downloaded when its image was built, so recent relevant notices are rarely found. It needs more results per search, a date filter, and a refreshed, versioned index.
- A malformed clock time returned by Gemini still causes an API error.

## Reading the code
Start at `chat()` in `app.py`: FastAPI has already checked the request against `ChatRequest`, and `chat()` hands it to `chat_reply()` in `chat.py`, which runs steps 1–4 above in order. Every function starts with two comment lines: what it does, then who calls it and what it hands off to.

## Gemini through Vertex AI
The api uses Gemini through Vertex AI in our Google Cloud project `beyond-the-eta`, so there is no API key. Google checks who is calling and whether they may use Vertex AI in that project, and the project is billed.

On your laptop, the api uses your own Google login. Once:
1. Ask Yanyu to add your Google account to the project with the **Vertex AI User** role.
2. Install the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and run `gcloud auth application-default login`.

That saves a login file at `~/.config/gcloud/application_default_credentials.json` (macOS/Linux). `docker-compose.vertex.yml` shares it with the api container, read-only, at `/app/adc.json` and sets `GEMINI_MODE=vertex`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_APPLICATION_CREDENTIALS`: `docker compose -f docker-compose.yml -f docker-compose.vertex.yml up --build`. The file is never copied into the image or committed. On Cloud Run and Kubernetes the api uses its service account instead, so no file is needed.

**Without a login** (plain `docker compose up`, the default), `GEMINI_MODE=fake` replaces Gemini with `fake_gemini.py`: simple rules read the places, time and bus from the message, and a template writes the reply from the same facts Gemini would get. Routes and times are unchanged; replies end with "(Demo mode: ...)". It is for local demos only.

## Settings
| Variable | Default | What it is |
| --- | --- | --- |
| `GEMINI_MODE` | `vertex` | `vertex`: Gemini on Vertex AI; `fake`: the rule-based stand-in for local demos (`fake_gemini.py`; the Compose default) |
| `GOOGLE_CLOUD_PROJECT` | (set in `docker-compose.vertex.yml`) | Google Cloud project Gemini runs in and bills to |
| `MODEL_URL` | `http://model:8001/predict` | Ciro's model; set to its Cloud Run address there |
| `RAG_URL` | `http://rag:8001` | Leo's rag; set to its Cloud Run address there |
| `WALK_ROUTER_URL` | `https://routing.openstreetmap.de/routed-foot/route/v1/foot` | OpenStreetMap walking router for walking the whole way |
| `CHAT_LIMIT_PER_MINUTE` | `20` | Chats this api copy answers per minute, from all visitors together (`ratelimit.py`) |
| `CHAT_LIMIT_PER_DAY` | `500` | Chats this api copy answers per day, Boston time; past either limit `/chat` answers 429 before calling Gemini |

## Build & run
From the repo root, get a model folder first (forests and lookups) (not in git; without them the model container stops and the api never starts), then run the api with the containers it needs:
```bash
gcloud storage cp "gs://beyond-the-eta-ml/models/42bf66d69fab/live_model/1039674624444465152/*" src/model-deploy/weights/
docker compose up --build --no-deps model rag api
```
Locally it reaches the model and rag containers by name, unless `MODEL_URL` / `RAG_URL` are set.

## Tests
**Tools:** pytest (tests), pytest-cov (coverage), Playwright with Google Chrome (system tests), Ruff (lint), FastAPI's `TestClient`.

From `src/api`:
```bash
uv sync                                                         # once: the api and its test tools
uv run ruff check                                               # lint
uv run pytest --cov=beyond_eta_api --cov-report=term-missing    # all tests, with coverage
uv run pytest tests/test_system.py                              # only the system tests (opens Chrome, headless)
```
The system tests need Google Chrome installed (Playwright uses it, so no browser download). Without Playwright installed they are skipped.

Gemini, the MBTA, Ciro's model and Leo's rag are replaced with fixed answers (`tests/conftest.py`), so the tests need no login or containers and cost nothing; only the system tests load Leaflet and map tiles from the internet. There are three kinds:
- **Unit tests** (one function at a time): `test_alerts.py` (through `/chat`), `test_reliability.py`, `test_places.py`, `test_chat.py`, `test_rag.py`, `test_ratelimit.py`.
- **Integration tests** (a real request through FastAPI and all of our code, with the outside services faked): `test_api.py`.
- **System tests** (a real browser using the real page with the real api, like a user): `test_system.py`.

What each file checks:
- `test_api.py`: `/health`; `/warm` (what it wakes, at most once a minute, a failed wake-up only logged); connections offered only without a direct bus; trips with stops (planned leg by leg, a stop we don't cover, a leg with no route stopping the planning); `/chat` end to end (routes ranked with hand-worked usual and latest times, map lines, focus, trip, notices, both directions); small talk; Gemini unreachable or unreadable, for reading and for writing; late-night buses left out and trips across midnight; a missing place, a place we don't cover, and places no bus connects; the MBTA being down (walking only); the log line per chat; no time given means now in Boston; bad messages rejected with 422.
- `test_system.py`: in Chrome, a question shows the thinking bubble with Send disabled, then the reply, its sources, the routes and a map that opens and closes; a route's details; a reply without routes hides the old results; New chat clears the conversation; a server error and the chat limit each show their own message; a trip with a stop shows one block per leg; a two-bus trip draws both buses on its map; the Places button lists every place the api knows.
- `test_places.py`: the connections found when no single bus fits, the saved walks to and from stops (and the estimate when a pair isn't saved), looking up places, the buses and stops found between two places, the street path between two stops (and joining the stops without one), decoding a street path, walking minutes, and that the generated lists fit together (every place near a stop, every trip's stops known).
- `test_reliability.py`: scoring and reliability levels, building a bus route, ranking, walking the whole way from the router (asked once, the estimate when it's down), a connection timed bus by bus (a tight one rated Low, one with no more buses, the MBTA failing), a retried call, the model's 30-second wait, timing buses at once, the model or the MBTA being down, each kind of bad MBTA answer (an HTTP error like its 429, an answer that isn't JSON, missing fields), times after midnight, which day's timetable is used (today, tomorrow, weekends, after midnight), what the MBTA and the model are asked, and the `MODEL_URL` / `RAG_URL` settings.
- `test_chat.py`: the facts Gemini writes from, clock formatting, and that Gemini is called through Vertex AI in our project.
- `test_rag.py`: streets from stop names, searching only Cambridge stops, finding a street in its usual spellings, report weeks and today's date in Boston, keeping only recent reports that name a street on the route, old reports left out, and the rag being down.
- `test_ratelimit.py`: the per-minute and per-day chat limits (with a fake clock), that a refused chat doesn't count, that `/chat` answers 429 without calling Gemini or any service, and that `/health` is never limited.

They don't check Gemini's wording, the live services, or the deployed app.

**CI:** `.github/workflows/ci.yml` runs on every push and pull request: it builds the api and frontend images, runs `ruff check` and ESLint on the page, and runs all the tests above with coverage (the run fails under 50%; the report is kept as the `test-results-api` artifact). Details are in [`.github/ci.md`](../../.github/ci.md).
