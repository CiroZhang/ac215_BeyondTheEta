# Application design document: Beyond the ETA

Beyond the ETA tells a rider when a bus trip will usually arrive and how late it could be. A rider types a question such as "How do I get from the SEC to Widener Library at 9am?" and gets back every way to make the trip. Each option is a direct bus, two buses with one change, or a walk, and each one comes with a usual arrival time, a latest arrival time and a reliability rating. The app also draws the route on a map and links any recent construction on it.

The times come from our model of MBTA bus delays, which we trained on a year of scheduled and actual arrival times. Gemini reads the question and writes the reply, but every number in the reply comes from our code. The app covers 84 places along MBTA bus routes 1, 66, 70 and 86, from Cambridge and Boston out to Brookline, Watertown and Waltham.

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

<img src="ms4/screen_flow.png" alt="Screen flow of the app: ask, reply and routes, map, details, two buses, a trip with a stop" width="900">

These screenshots show the current app. We ran it locally against the live MBTA data, our model and Gemini.

### Main user flow

#### 1. Ask a question

The start page explains what the app covers and offers three example questions. The rider can type a question or click one of the examples. As soon as the page opens, it asks the API to wake the model and RAG services, because Cloud Run puts them to sleep when nobody is using them.

<img src="ms4/ui_1_start.png" alt="Start screen" width="480">

#### 2. Wait for the answer

Three pulsing dots show that the app is working, and the Send button stays disabled until the answer arrives. The rider can still press New chat, which cancels the question.

<img src="ms4/ui_2_thinking.png" alt="Waiting for the answer" width="480">

#### 3. Read the reply and compare the routes

The reply appears as if it were being typed. Below it, a timeline shows each option as a bar that runs from its usual arrival to its latest arrival, which is the time that 9 in 10 trips beat. The options are sorted by latest arrival and each one shows its reliability rating. If a Cambridge street on the bus route has recent construction, links to those reports appear under the reply.

<img src="ms4/ui_3_reply_and_results.png" alt="Reply and routes" width="480">

#### 4. See the route on a map

"Show map" opens a map of the selected route. Walks are drawn as dashed lines and the bus ride is drawn in red, and both follow the streets. Clicking another route on the timeline redraws the map for that route.

<img src="ms4/ui_4_map.png" alt="Map of the selected route" width="480">

#### 5. Look at the steps

"Details" lists the steps of a route in order. For a bus route, that means the walk to the stop, the wait for the bus, the ride and the walk to the destination. The ride is marked as the step that varies the most. This screen also shows the next three scheduled buses and links to Google Maps so the rider can compare.

<img src="ms4/ui_5_details.png" alt="Route details" width="480">

#### 6. Two buses with one change

When no single bus connects two places, the app offers trips that change buses once, and the map draws both buses. If a late first bus could make the rider miss the second one, the wait step warns about it and the route is rated Low.

<img src="ms4/ui_6_two_buses.png" alt="A trip with two buses" width="480">

#### 7. A trip with a stop

A question like "MIT to Widener Library, then to the SEC" is planned one leg at a time. Each leg gets its own results and its own map. The second leg starts at the time the rider would usually reach the first stop.

<img src="ms4/ui_7_trip_with_a_stop.png" alt="A trip with a stop" width="480">

#### 8. See the places the app covers

The Places button at the top opens a list of all 84 places, grouped by area. A rider can use any of them as a start, a stop on the way or a destination. When a rider names a place that is not on the list, the reply points to this button.

<img src="ms4/ui_8_places.png" alt="The list of places the app covers, by area" width="480">

The app also handles a few other cases:
- If a message names only a destination, such as "how do I get to Central Square?", the app asks where the rider is starting from.
- If a place is not on our list, such as a street address, the app says so and lists the areas it covers.
- A server error, a lost connection and the chat limit each get their own message.
- New chat clears the conversation at any time.

### Earlier design (MS2)

The Milestone 2 mock-up already used a chat layout with a timeline, a map and a Details screen. It only covered one trip, from the SEC to Widener Library, using Monday's timetable. Riders can now pick any of the 84 places, plan trips with stops and get two-bus trips, all on today's timetable. We also changed a few things on the page. Construction reports now show up as links under the reply instead of as a second message, the map opens only when asked, and the wait for the bus is its own step.

<img src="ms2/wireframe.png" alt="Milestone 2 mock-up" width="560">

## 2. Solution architecture

The app runs as five containers. Locally, `docker compose up --build` starts all of them on one Docker network. On Google Cloud, each container is a Cloud Run service with its own HTTPS address. The browser only talks to the frontend, where nginx forwards API calls, so the page and the API share one address.

Every diagram in this document uses the same colors. Blue is the frontend, green is the API, orange is the model and data work, and gray is a service run by someone else.

<img src="ms4/diagrams/solution_architecture.png" alt="Solution architecture: browser, nginx, the API and its parts, the model and RAG services, Gemini, the MBTA and the walking router">

Source: [`solution_architecture.svg`](ms4/diagrams/solution_architecture.svg)

The numbers follow the order of one chat. The answer goes back along the same path. The API returns JSON to nginx, nginx passes it to the browser and the page draws it.

| Part | Locally | On Cloud Run |
| --- | --- | --- |
| Frontend | http://localhost:8080/app | https://frontend-229039346162.us-east4.run.app/app |
| API | http://localhost:8000 (docs at /docs) | https://api-229039346162.us-east4.run.app |
| Model | `model:8001` on the Docker network | https://model-229039346162.us-east4.run.app |
| RAG | `rag:8001` on the Docker network | https://rag-229039346162.us-east4.run.app |
| Data | runs once, writes a snapshot, exits | runs as a step of the Vertex AI pipeline |

We monitor and test the app outside the request path:
- Cloud Run keeps the logs and request metrics for each service. The API also writes a JSON log line for every chat and for every retry or failure, such as `mbta_failed` or `model_failed`. That lets us trace a bad answer back to the part that caused it.
- An uptime check calls `/health` every 15 minutes and emails us if it fails.
- GitHub Actions builds every image, runs the linters and runs each service's tests on every push and pull request.

## 3. Technical architecture

| Part | Technologies | Why |
| --- | --- | --- |
| Frontend | One HTML page with plain JavaScript; Leaflet 1.9.4 with Esri map tiles; nginx | No build step. nginx serves the page and forwards API calls, so the browser needs no second address and no CORS setup. |
| API | Python 3.12, FastAPI, Pydantic, Uvicorn; Google Gen AI SDK for Gemini on Vertex AI | Pydantic checks every request and the structure Gemini must answer in. Vertex AI uses the service's Google identity, so there is no API key. |
| Model service | FastAPI; scikit-learn and quantile-forest; joblib | One quantile forest per horizon (5, 15, 30 minutes ahead, and none) gives a median and an 80% range. |
| Model training | Jupyter notebooks in a container; pandas; Weights & Biases | Training runs as its own container, separate from serving. W&B records the settings, the loss curves and the results. |
| Data | pandas, Parquet; DVC with a Google Cloud Storage remote | Each snapshot's ID is a hash of the raw files, the settings and the cleaning code, so the same inputs always give the same snapshot. |
| RAG | PyMuPDF, ChromaDB with the all-MiniLM-L6-v2 embedding model | Searches construction reports by meaning rather than exact words. On Cloud Run the index is built into the image, so it is ready when the service starts; locally it is built on the first run. |
| Pipeline | Vertex AI Pipelines, defined with the Kubeflow Pipelines SDK | Runs the data and training containers as serverless jobs that share files in a bucket. |
| Running and deploying | Docker, Docker Compose, Artifact Registry, Cloud Run | The same images run locally and on Cloud Run; only environment variables change. |
| Tests and CI | pytest, pytest-cov, Playwright with Chrome, Ruff, GitHub Actions | Unit, integration and system tests, with outside services replaced by fixed answers. |

We follow these design patterns:
- Each job runs in its own container with its own Dockerfile, locked dependencies and README. Services find each other through settings like `MODEL_URL` and `RAG_URL`. Locally these point at a container name, and on Cloud Run they point at an HTTPS address.
- nginx works as a reverse proxy. It serves the page and forwards `/chat`, `/warm` and `/health` to the API.
- Gemini handles the words and our code handles the numbers. Gemini turns the question into a fixed structure with places from our list, a time and a route. Later it writes the reply from facts our code computed, so routes, times and ratings never come from Gemini.
- Calls to other services have retries and fallbacks. Every MBTA and model call is tried twice. If the model is down, the app times the bus with the MBTA timetable and marks it "Timetable only". If the MBTA is down, the chat still answers with walking. Every failure is logged.
- The lookup tables are generated. `stops_table.py` holds the stops, the places, the walks and the street paths of each route. We generated it once from the MBTA, the model's files and OpenStreetMap, and the tests check that its parts fit together.
- Data is versioned. Each snapshot is named by a hash of its contents and stored with DVC, and each service records which snapshot it uses.

## 4. Data flow

Some of the data behind an answer is prepared ahead of time. That includes the cleaned arrival history, the trained model and the construction index. The rest is fetched for each question, such as today's timetable, live bus positions and Gemini's reply.

<img src="ms4/diagrams/data_flow.png" alt="Data flow from the MBTA arrival data and the construction reports to the page">

Source: [`data_flow.svg`](ms4/diagrams/data_flow.svg)

Here is each step from the raw data to the page:

1. Ingestion. The data container downloads the MBTA's 2025 bus arrival and departure times. Each row is one bus at one timepoint stop, and the container records where and when the files came from.
2. Cleaning. The container keeps routes 1, 66, 70 and 86 and converts all times to Boston time. It then computes each bus's delay and the time since the previous bus, and it drops bad rows. Out of 1,903,095 rows, 1,830,610 remain. The result is a snapshot with a manifest of its sources and settings.
3. Training. The notebooks train on the snapshot. `baseline.ipynb` compares a random forest and an MLP with simple baselines and logs the results to W&B. It runs as the training step of the Vertex AI pipeline. `live_model.ipynb` trains the four quantile forests that the model service uses. They predict how late a bus will be at a stop, with an 80% range. Their inputs are the stop and the time, plus the bus's live position when it is due soon.
4. Inference. For each bus option, the API asks the MBTA for the next departures and sends the next one to the model service. If that bus is due within 30 minutes, the model also looks up its live position. It returns the usual and latest arrival.
5. API. The API adds the walks and the wait to each bus ride and works out a latest arrival for the whole route. It rates and sorts the routes, then asks Gemini to write the reply.
6. Frontend. The page shows the reply, the timeline of routes, the map and any construction notices.

## 5. Sequence diagram: one chat

This diagram shows the order of calls for one question, such as "How do I get from the SEC to Widener Library at 9am?". Each circled number is one call, in order. Steps 8 to 11 run at the same time, once for each bus option, and the walking call in steps 12 and 13 runs alongside them.

<img src="ms4/diagrams/sequence.png" alt="Sequence diagram of one chat">

Source: [`sequence.mmd`](ms4/diagrams/sequence.mmd)

## 6. API contract

FastAPI generates interactive OpenAPI documentation from the code. It is at http://localhost:8000/docs locally and at https://api-229039346162.us-east4.run.app/docs on Cloud Run. The model service has its own at http://localhost:8001/docs.

### Endpoints

| Service | Method and path | Request | Response |
| --- | --- | --- | --- |
| Frontend | `GET /app` | none | the page |
| API | `GET /health` | none | `{"status": "ok"}` |
| API | `POST /warm` | none | `202 {"status": "waking"}`; wakes the model and rag in the background, at most once a minute |
| API | `POST /chat` | `{"message": str, "history": [{"role": "user" or "app", "text": str}]}` | `{"reply", "trips", "notices"}`, described below |
| Model | `POST /predict` | `{"route", "start_id", "stop_id", "scheduled"}`, or a list of them | per trip: `departure` and `arrival`, each with `scheduled`, `predicted` and an 80% `range`, plus the forest used and any live reading |
| Model | `GET /health` | none | the service is up |
| RAG | `GET /search?q=...` | the question as text | the 3 closest passages: `[{"text", "report", "page", "url"}]` |

`/chat` returns 422 when a message is empty or longer than 500 characters. It returns 429 once the chat limit is reached, which is 20 chats a minute or 500 a day for each copy of the API. Any unexpected error gives a 500. If Gemini, the MBTA, the model or the RAG service fails, `/chat` still returns 200 and uses a fallback.

### `/chat` response

Here is an actual answer to "How do I get from the SEC to Widener Library at 9am?". We shortened it by cutting the full `path`, which has 148 points, and the other two routes. There were no recent construction reports for this route, so `notices` is empty.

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
  "notices": []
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

## 7. Code organization

The frontend, backend and data science code sit in separate folders under `src/`. Each folder builds one container and has its own Dockerfile, locked Python dependencies and README. The arrows show which folders depend on which, and the dotted arrow shows the pipeline running the data step and then training. Purple marks the files at the repository root that the whole project shares.

<img src="ms4/diagrams/code_organization.png" alt="Code organization, color-coded: frontend blue, API green, model and data orange, shared purple">

Source: [`code_organization.svg`](ms4/diagrams/code_organization.svg)

The repository root holds the files the whole project shares. `docker-compose.yml` starts the app with one command, and `.github/workflows/` has the CI for the API and frontend. `data/` holds DVC pointer files for the raw data and snapshots, whose contents are stored in Google Cloud Storage. `docs/` holds this document and the screenshots for each milestone. `samples/` holds small example inputs and outputs for the data container and the API.
