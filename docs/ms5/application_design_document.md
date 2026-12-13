> Milestone 5 snapshot of [`docs/application_design_document.md`](../application_design_document.md) (made by `docs/make_ms5_docs.py`).

# Application design document: Beyond the ETA

Beyond the ETA tells a rider when a bus trip will usually arrive and how late it could be. A rider types a question such as "How do I get from the SEC to Widener Library at 9am?" and gets back every way to make the trip. Each option is a direct bus, two buses with one change, or a walk, and each one comes with a usual arrival time, a latest arrival time and a reliability rating. The app also draws the route on a map, flags any MBTA service alert on it and links any recent construction on it.

The times come from our model of MBTA bus delays, which is trained on the latest 12 months of scheduled and actual arrival times and retrained every month by our pipeline. Gemini reads the question and writes the reply, but every number in the reply comes from our code. The app covers 30 MBTA bus routes and 289 of their stops: every bus into Harvard Square, plus Cambridge, Somerville, Allston, Brighton, Brookline, Longwood, the Fenway, Back Bay, the South End, Roxbury, Jamaica Plain, Watertown, Belmont, Arlington and Waltham. A rider can name one of 84 listed places, or any building or street address near those routes.

Contents:
1. [User interface](#1-user-interface)
2. [Solution architecture](#2-solution-architecture)
3. [Technical architecture](#3-technical-architecture)
4. [Data flow](#4-data-flow)
5. [Sequence diagram: one chat](#5-sequence-diagram-one-chat)
6. [API contract](#6-api-contract)
7. [Code organization](#7-code-organization)

## 1. User interface

### Screen flow

<img src="../ms4/screen_flow.png" alt="Screen flow of the app: ask, reply and routes, map, details, two buses, a trip with a stop" width="900">

We took these screenshots on Nov 30, running the app locally against the live MBTA data, our model and Gemini. The page has gained a few features since then. They are described in each step below and listed in [Added since these screenshots](#added-since-these-screenshots).

On a wide screen the page has two columns: the chat on the left, and the latest answer's routes on the right, above cards for the weather, the MBTA alerts on the trip and the rider's saved trips. On a phone everything stacks in one column.

### Main user flow

#### 1. Ask a question

The start page explains what the app covers and offers three example questions. The rider can type a question, click one of the examples or reopen a saved or recent trip. A shared link (`/app?q=...`) asks its question as soon as the page opens. As soon as the page opens, it asks the API to wake the model and RAG services, because Cloud Run puts them to sleep when nobody is using them.

<img src="../ms4/ui_1_start.png" alt="Start screen" width="480">

#### 2. Wait for the answer

Three pulsing dots show that the app is working, and the Send button stays disabled until the answer arrives. The rider can still press New chat, which cancels the question.

<img src="../ms4/ui_2_thinking.png" alt="Waiting for the answer" width="480">

#### 3. Read the reply and compare the routes

The reply appears as if it were being typed. Below it, a timeline shows each option as a bar that runs from its usual arrival to its latest arrival, which is the time that 9 in 10 trips beat. The options are sorted by latest arrival and each one shows its reliability rating, with a short line that describes the journey: where to board, the bus and the wait, and where to get off. If the MBTA has posted an alert that touches a route, such as a delay or detour on its bus or a moved stop where the rider gets on or off, that route's line says so and the alert appears in the side card. If a Cambridge street on the bus route has recent construction, links to those reports appear under the reply.

Under the results, "Need to be there by" takes a time and shows which routes make it 9 times in 10. Follow-up buttons ask about leaving 15 minutes later or earlier, or the trip back, as new chat messages. The star saves the trip in the browser, and Share copies a link to it.

<img src="../ms4/ui_3_reply_and_results.png" alt="Reply and routes" width="480">

#### 4. See the route on a map

"Show map" opens a map of the selected route. Walks are drawn as dashed lines and the bus ride is drawn in red, and both follow the streets. Clicking another route on the timeline redraws the map for that route. "Race the routes" sends every option along its real path at once, sped up, so the rider can watch when each one usually arrives and how late it could be.

<img src="../ms4/ui_4_map.png" alt="Map of the selected route" width="480">

#### 5. Look at the steps

"Details" lists the steps of a route in order. For a bus route, that means the walk to the stop, the wait for the bus, the ride and the walk to the destination. The ride is marked as the step that varies the most. This screen also shows the next three scheduled buses, a button that downloads a calendar event for the trip (with a reminder 10 minutes before leaving) and a link to Google Maps so the rider can compare.

<img src="../ms4/ui_5_details.png" alt="Route details" width="480">

#### 6. Two buses with one change

When no single bus connects two places, the app offers trips that change buses once, and the map draws both buses. If a late first bus could make the rider miss the second one, the wait step warns about it and the route is rated Low.

<img src="../ms4/ui_6_two_buses.png" alt="A trip with two buses" width="480">

#### 7. A trip with a stop

A question like "MIT to Widener Library, then to the SEC" is planned one leg at a time. Each leg gets its own results and its own map. The second leg starts at the time the rider would usually reach the first stop.

<img src="../ms4/ui_7_trip_with_a_stop.png" alt="A trip with a stop" width="480">

#### 8. See where the app works

The Coverage button at the top opens a list of the areas our buses serve, each with the bus routes that stop there. A rider can ask about any place, building or street address in those areas, such as a dorm, an office or "1 Oxford St".

<img src="../ms4/ui_8_places.png" alt="The areas the app covers (screenshot from before the Coverage screen replaced the list of places)" width="480">

*This screenshot shows the earlier Places screen, a list of the 84 named places. The Coverage screen replaced it on Dec 2.*

The app also handles a few other cases:
- If a message names only a destination, such as "how do I get to Central Square?", the app asks where the rider is starting from.
- If a place is not on our list of 84, such as a dorm or a street address, the API looks it up with the OpenStreetMap address search in Greater Boston and plans from there, as long as one of our stops is within 1.5 km. Gemini also suggests the full, correctly spelled address, so a typo or a short name ("connant hall") still works. If nothing is found, the trip is planned from the closest listed place and the reply says so. Only when that also fails does the reply say the place isn't covered.
- A server error, a lost connection and the chat limit each get their own message.
- New chat clears the conversation at any time.

### Added since these screenshots

These features were added on Dec 1–2, after the screenshots above:
- **30 bus routes** instead of 4, and any address near them (see above).
- **MBTA service alerts** for the proposed routes, in each affected route's line and in a side card. If the MBTA's alerts can't be reached, the card says so.
- **Weather.** The page reads the Open-Meteo forecast for Cambridge directly, refreshed every 15 minutes, and the assistant suggests what to bring and when to leave a bit earlier, for example in heavy snow. This is only a comment: the model doesn't use the weather.
- **The Coverage screen**, which replaced the list of places.
- **Follow-up buttons** for leaving later or earlier and for the trip back, plus saved and recent trips, sharing and the calendar file.

### Earlier design (MS2)

The Milestone 2 mock-up already used a chat layout with a timeline, a map and a Details screen. It only covered one trip, from the SEC to Widener Library, using Monday's timetable. Riders can now pick any of the 84 places or an address along 30 routes, plan trips with stops and get two-bus trips, all on today's timetable. We also changed a few things on the page. Construction reports now show up as links under the reply instead of as a second message, the map opens only when asked, and the wait for the bus is its own step.

<img src="../ms2/wireframe.png" alt="Milestone 2 mock-up" width="560">

## 2. Solution architecture

The app runs as five containers: frontend, API, model, RAG and data. A sixth, model training, runs only when asked, locally or as a pipeline step. Locally, `docker compose up --build` starts the five on one Docker network. On Google Cloud, each container is a Cloud Run service with its own HTTPS address. The browser only talks to the frontend, where nginx forwards API calls, so the page and the API share one address.

Every diagram in this document uses the same colors. Blue is the frontend, green is the API, orange is the model and data work, and gray is a service run by someone else.

<img src="../ms4/diagrams/solution_architecture.png" alt="Solution architecture: browser, nginx, the API and its parts, the model and RAG services, Gemini, the MBTA, OpenStreetMap and Open-Meteo">

Source: [`solution_architecture.svg`](../ms4/diagrams/solution_architecture.svg)

The numbers follow the order of one chat. The answer goes back along the same path. The API returns JSON to nginx, nginx passes it to the browser and the page draws it. Two calls sit outside that order:
- **OpenStreetMap** is used only when needed: to walk the whole way, and to look up an address that isn't on our list.
- **Open-Meteo:** the browser reads the weather forecast directly, since it doesn't go through our API.

Each part of the API has one job:

| Part | Files | What it does |
| --- | --- | --- |
| Check request | `app.py`, `ratelimit.py` | Validates the message (Pydantic, 1–500 characters), applies the chat limit and answers `/warm` and `/health` |
| Conversation | `chat.py` | Asks Gemini to read the message, plans each leg of the trip and asks Gemini to write the reply |
| Plan and time routes | `places.py`, `reliability.py`, `stops_table.py` | Finds the places (or looks up an address), the direct and two-bus options and the walks, gets the next buses from the MBTA and the predicted arrivals from the model, then rates and ranks the routes |
| MBTA alerts | `alerts.py` | Keeps only the MBTA alerts that touch a proposed bus, or the stop where the rider gets on or off, at the leave time |
| Construction notices | `rag.py` | Searches the construction reports for the streets of the route shown |

| Part | Locally | On Cloud Run |
| --- | --- | --- |
| Frontend | http://localhost:8080/app | https://frontend-229039346162.us-east4.run.app/app |
| API | http://localhost:8000 (docs at /docs) | https://api-229039346162.us-east4.run.app |
| Model | `model:8001` on the Docker network; http://localhost:8001 from the host | https://model-229039346162.us-east4.run.app |
| RAG | `rag:8001` on the Docker network; http://localhost:8002 from the host | https://rag-229039346162.us-east4.run.app |
| Data | runs once, writes a snapshot, exits | runs as a step of the Vertex AI pipeline |
| Model training | `docker compose run --build --rm --no-deps model-training` | runs as a step of the Vertex AI pipeline, once a month |

On Cloud Run, each service and the pipeline runs as its own service account with only the permissions it needs, and only the API's account can read the MBTA key.

We monitor and test the app outside the request path:
- **Logs and metrics.** Cloud Run keeps the logs and request metrics for each service. The API also writes a JSON log line for every chat and for every retry or failure, such as `mbta_failed`, `model_failed`, `geocoder_failed` or `walk_router_failed`. That lets us trace a bad answer back to the part that caused it.
- **Prediction quality.** The model service logs every prediction. Each month the pipeline's `evaluate_live` step grades those predictions against the arrivals the MBTA published.
- **Uptime.** An uptime check calls `/health` every 15 minutes and emails us if it fails.
- **CI.** GitHub Actions builds every image, runs the linters and runs each service's tests on every push and pull request.

## 3. Technical architecture

| Part | Technologies | Why |
| --- | --- | --- |
| Frontend | One HTML page with plain JavaScript; Leaflet 1.9.4 with Esri map tiles; nginx; Open-Meteo forecast fetched by the browser | No build step. nginx serves the page and forwards API calls, so the browser needs no second address and no CORS setup. Saved trips stay in the browser (localStorage). |
| API | Python 3.12, FastAPI, Pydantic, Uvicorn; Google Gen AI SDK for Gemini on Vertex AI; MBTA V3 API; OpenStreetMap address search (Nominatim) and walking router | Pydantic checks every request and the structure Gemini must answer in. Vertex AI uses the service's Google identity, so there is no API key. |
| Model service | FastAPI; scikit-learn and quantile-forest; joblib | One quantile forest per horizon (5, 15, 30 minutes ahead, and none) gives a median and an 80% range. The model isn't in the image: the service loads the folder named by `LIVE_MODEL_DIR` (on Cloud Run, from the bucket), so a new model needs no rebuild. With 30 routes it takes about 2.3 GB, so the service gets 4 GiB on Cloud Run. |
| Model training | Python scripts in a container (`train_live.py`, `evaluate_live.py`); pandas, scikit-learn, quantile-forest; Weights & Biases | Training runs as its own container, separate from serving, as a step of the pipeline rather than in a notebook. W&B records each run's settings and scores. The notebooks in `research/model/` are the experiments these scripts came from. |
| Data | pandas, Parquet; DVC with a Google Cloud Storage remote | Each snapshot's ID is a hash of the raw files, the settings and the cleaning code (now cleaning version 3), so the same inputs always give the same snapshot. |
| RAG | PyMuPDF, ChromaDB with the all-MiniLM-L6-v2 embedding model | Searches construction reports by meaning rather than exact words. On Cloud Run the index is built into the image, so it is ready when the service starts; locally it is built on the first run. Each index has a version ID (`GET /version`), and the reports and the index are stored with DVC. |
| Pipeline | Vertex AI Pipelines, defined with the Kubeflow Pipelines SDK; Cloud Run Admin API | Once a month (on the 8th) it runs the data and training containers as serverless jobs that share files in a bucket, and switches the model service to the new model only if it passes the checks. |
| Running and deploying | Docker, Docker Compose, Artifact Registry, Cloud Run | The same images run locally and on Cloud Run; only environment variables change. |
| Tests and CI | pytest, pytest-cov, Playwright with Chrome, Ruff, GitHub Actions | Unit, integration and system tests, with outside services replaced by fixed answers. |

We follow these design patterns:
- Each job runs in its own container with its own Dockerfile, locked dependencies and README. Services find each other through settings like `MODEL_URL` and `RAG_URL`. Locally these point at a container name, and on Cloud Run they point at an HTTPS address.
- nginx works as a reverse proxy. It serves the page and forwards `/chat`, `/warm` and `/health` to the API.
- **Gemini handles the words, our code handles the numbers.** Gemini turns the question into a fixed structure: places from our list (or "other" with the words as written and its best guess at the full address), a time and a route. Later it writes the reply from facts our code computed, so routes, times, ratings and alerts never come from Gemini.
- **Every outside call has a timeout and a fallback.**
  - Every MBTA and model call is tried twice. If the model is down, the app times the bus with the MBTA timetable and marks it "Timetable only". If the MBTA is down, the chat still answers with walking.
  - MBTA alerts are fetched at most once every 2 minutes for all routes. If they can't be reached, the page says so.
  - The address search sends at most one request a second. If it is down, the place is treated as not found.
  - If the walking router is down, the app uses a straight-line estimate.
  - Every failure is logged.
- **The lookup tables are generated.** `make_stops_table.py` builds `stops_table.py` from a data snapshot and the MBTA API: 289 stops, 1,498 trips, the places, the walks and the street path of each of the 30 routes. The tests check that its parts fit together.
- **Data, models and the RAG index are versioned.**
  - Each snapshot is named by a hash of its contents and stored with DVC, and each model folder records the snapshot it was trained on.
  - The pipeline keeps a record of every model it promoted, kept or rolled back.
  - Each RAG index has its own version ID.

## 4. Data flow

Some of the data behind an answer is prepared ahead of time. That includes the cleaned arrival history, the trained model and the construction index. The rest is fetched for each question, such as today's timetable, live bus positions, MBTA alerts, an address lookup and Gemini's reply. The dashed arrow is the monitoring loop: the model service logs its predictions, and the next monthly run grades them.

<img src="../ms4/diagrams/data_flow.png" alt="Data flow from the MBTA arrival data and the construction reports to the page">

Source: [`data_flow.svg`](../ms4/diagrams/data_flow.svg)

Here is each step from the raw data to the page:

1. **Ingestion.** The data container downloads the MBTA's bus arrival and departure times. In the monthly pipeline (`WINDOW_MONTHS=12`) it takes the latest 12 months the MBTA has published, for example Nov 2025 to Oct 2026. Run on its own, it takes 2025. Each row is one bus at one timepoint stop, and the container records where and when the files came from.
2. **Cleaning.** The container keeps the routes named in `ROUTES` (the pipeline passes all 30) and converts all times to Boston time. A clock check stops the run if a month's times look an hour off. It then computes each bus's delay and the time since the previous bus, and it drops bad rows. The result is a snapshot with a manifest of its sources and settings.
3. **Training.** The model-training container runs `train_live.py` on the snapshot as a pipeline step, not in a notebook.
   - It trains the four quantile forests the model service uses. They predict how late a bus will be at a stop, with an 80% range. Their inputs are the stop and the time, plus the bus's live position when it is due within 30 minutes.
   - It scores the new forests and the live ones on the same test days and logs both to W&B.
   - A new model may go live only if all of these hold:
     - every forest's 80% range holds 77–83% of test buses;
     - no forest is more than 0.05 min worse (mean absolute error) than the live one;
     - its data is newer.
   - `evaluate_live.py` grades the live model's logged predictions against the new snapshot.
   - The `promote` step points the model service at the new folder, checks `/health` and `/predict`, and rolls back if either fails.
   - The notebooks in `research/model/` (`baseline.ipynb`, `live_model.ipynb`) are where these methods were developed.
4. **Inference.** For each bus option, the API asks the MBTA for the next departures and sends the next one to the model service. If that bus is due within 30 minutes, the model also looks up its live position. It returns the usual and latest arrival, and logs the prediction for grading.
5. **API.** The API adds the walks and the wait to each bus ride and works out a latest arrival for the whole route. It rates and sorts the routes, picks the MBTA alerts that touch them, searches the construction reports, then asks Gemini to write the reply.
6. **Frontend.** The page shows the reply, the timeline of routes, the map, the MBTA alerts and any construction notices. It adds the Open-Meteo weather forecast, which it reads itself.

## 5. Sequence diagram: one chat

This diagram shows the order of calls for one question, such as "How do I get from the SEC to Widener Library at 9am?". Each circled number is one call, in order.
- **Steps 8 and 9** happen only when a place isn't on our list and has to be looked up by address.
- **Steps 10 to 13** run at the same time, once for each bus option, and the walking call in steps 14 and 15 runs alongside them.
- **Steps 16 and 17** fetch the MBTA alerts for the proposed routes. The answer is reused for 2 minutes.

<img src="../ms4/diagrams/sequence.png" alt="Sequence diagram of one chat">

Source: [`sequence.mmd`](../ms4/diagrams/sequence.mmd)

## 6. API contract

FastAPI generates interactive OpenAPI documentation from the code. It is at http://localhost:8000/docs locally and at https://api-229039346162.us-east4.run.app/docs on Cloud Run. The model service has its own at http://localhost:8001/docs, and RAG at http://localhost:8002/docs. The full reference, with every field, error and limit, is [`ms4/api/API.md`](api.md).

### Endpoints

| Service | Method and path | Request | Response |
| --- | --- | --- | --- |
| Frontend | `GET /app` | none (optional `?q=` asks a shared question) | the page |
| API | `GET /health` | none | `{"status": "ok"}` |
| API | `POST /warm` | none | `202 {"status": "waking"}`; wakes the model and rag in the background, at most once a minute |
| API | `POST /chat` | `{"message": str, "history": [{"role": "user" or "app", "text": str}]}` | `{"reply", "trips", "notices", "alerts"}`, described below |
| Model | `POST /predict` | `{"route", "start_id", "stop_id", "scheduled"}`, or a list of them | per trip: `departure` and `arrival`, each with `scheduled`, `predicted` and an 80% `range`, plus the forest used, any live reading, `model_version` and the `weather` forecast; 400 for an unknown stop or a route that doesn't go between the two stops |
| Model | `GET /health` | none | `{"status": "ok" or "degraded", "model_version", "dependencies"}`; "degraded" when the last MBTA or weather call failed |
| Model | `GET /health/dependencies` | none | calls the MBTA and the weather service now and reports whether each answered |
| RAG | `GET /health` | none | `{"status": "ok", "index_version"}` once the index is open |
| RAG | `GET /version` | none | what the running index was built from: version ID, build time, reports and chunks, chunk and embedding settings |
| RAG | `GET /search?q=...` | the question as text | the 3 closest passages: `[{"text", "report", "page", "url"}]` |

`/chat` returns 422 when a message is empty or longer than 500 characters. It returns 429 once the chat limit is reached, which is 20 chats a minute or 500 a day for each copy of the API. Any unexpected error gives a 500. If Gemini, the MBTA, the model or the RAG service fails, `/chat` still returns 200 and uses a fallback.

### `/chat` response

Here is an actual answer to "How do I get from the SEC to Widener Library at 9am?". We shortened it by cutting the full `path`, which has 148 points, and the other two routes. There were no recent construction reports for this route, so `notices` is empty. The `alerts` field was added after we recorded this answer. It is shown as it comes back when the MBTA has no alert on these routes.

```json
{
  "reply": "For your 9:00 AM trip to Widener Library, walking takes 25 minutes usually and gets you there by 9:25 AM. Bus 66 is usually faster at 20 minutes with a 9:11 AM bus, but it can take up to 31 minutes.",
  "trips": [
    {
      "trip": {"origin": "Harvard Science and Engineering Complex", "destination": "Widener Library", "leave_at": "09:00"},
      "focus": "Walk",
      "routes": [
        {
          "name": "Bus 66",
          "level": "Low",
          "med": 20,
          "p90": 31,
          "departures": ["09:11", "09:24", "09:39"],
          "legs": [
            {"label": "Walk to N Harvard St @ Western Ave", "med": 5, "p90": 6},
            {"label": "Wait for Bus 66", "med": 6, "p90": 6},
            {"label": "Bus 66 to Harvard", "med": 4, "p90": 15},
            {"label": "Walk to Widener Library", "med": 5, "p90": 6}
          ],
          "path": [[42.36312, -71.1263], "..."],
          "bus": [[60, 111]]
        },
        "... Walk and Bus 86 ..."
      ]
    }
  ],
  "notices": [],
  "alerts": []
}
```

| Field | Meaning |
| --- | --- |
| `trips` | One entry per leg: one for a simple trip, more for a trip with stops, none for small talk or a missing or uncovered place |
| `trip` | The leg's start, destination and leave time (24-hour "HH:MM") |
| `focus` | The route the page highlights: the recommended one, or the one the rider asked about |
| `name` | "Bus 66", "Bus 66 → Bus 1" for two buses with a change, or "Walk" |
| `level` | "High", "Medium" or "Low" by the gap between usual and latest; `null` when the model was down and the times are the MBTA timetable's |
| `med`, `p90` | Usual and latest minutes from leaving to arriving |
| `departures` | The next scheduled departures of the first bus |
| `legs` | The steps, each with its usual and latest minutes |
| `path` | [latitude, longitude] points of the whole route along the streets |
| `bus` | `[start, end]` positions in `path` of each bus part (two for a change); `null` for walking |
| `notices` | Up to 2 recent Cambridge construction reports that name a street the bus shown uses |
| `alerts` | MBTA service alerts in effect at the leave time that touch a proposed route, either its bus or the stop where the rider gets on or off. Each has `id`, `affects` (the route names, such as "Bus 66"), `effect` (such as "Delay", "Detour" or "Stop move") and `header` (the MBTA's own text). It is `null` when the MBTA's alerts couldn't be reached |

## 7. Code organization

The frontend, backend and data science code sit in separate folders under `src/`. Each folder builds one container and has its own Dockerfile, locked Python dependencies and README. The arrows show which folders depend on which, and the dotted arrows show the pipeline running the data step and then training. `research/` holds the notebooks and experiments behind the model, which are not part of any container. Purple marks the files at the repository root that the whole project shares.

<img src="../ms4/diagrams/code_organization.png" alt="Code organization, color-coded: frontend blue, API green, model and data orange, shared purple">

Source: [`code_organization.svg`](../ms4/diagrams/code_organization.svg)

The repository root holds the files the whole project shares. `docker-compose.yml` starts the app with one command, and `.github/workflows/ci.yml` lints everything and tests and builds each service whose files changed. `data/` holds DVC pointer files for the raw data and snapshots, whose contents are stored in Google Cloud Storage. `docs/` holds this document and the screenshots for each milestone. `samples/` holds small example inputs and outputs for the data container and the API.
