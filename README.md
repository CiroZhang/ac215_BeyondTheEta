# AC215 Project: Beyond the ETA

A reliability-aware campus travel assistant for Harvard (Cambridge and Allston). Map apps give one arrival
time; we measure how far MBTA buses actually stray from their schedules and show a typical and a bad-case
time for each option, so students can pick the trip least likely to make them late.

We don't build a trip planner. For Milestone 2 the app compares fixed options for preset trips (the Science
and Engineering Complex ↔ Widener Library by bus 66, bus 86 or on foot), and later milestones plug into
existing planners. Our value is the data: a year of MBTA scheduled vs. actual bus times and Cambridge
construction reports.

**Team:** Ciro Zhang, Leo Zhang, Mark Hu, Yanyu Lei

> **Draft note (remove before submitting):** sections marked "to confirm" TBD, rag/api branches merged. 

## Contents
- [Milestone 2 deliverables](#milestone-2-deliverables)
- [Architecture](#architecture)
- [Repository structure](#repository-structure)
- [Setup](#setup)
- [Run the pipeline](#run-the-pipeline)
- [Deploy to Google Cloud (Cloud Run)](#deploy-to-google-cloud-cloud-run)
- [Data and preprocessing](#data-and-preprocessing)
- [Data versioning](#data-versioning)
- [Model: methodology and experiments](#model-methodology-and-experiments)
- [RAG over construction reports](#rag-over-construction-reports)
- [App](#app)
- [Limitations and next steps](#limitations-and-next-steps)
- [References](#references)

## Milestone 2 deliverables

Where each item from the [Milestone 2 guidelines](https://harvard-iacs.github.io/2026-AC215/milestone2/) lives.

| Deliverable | Where |
| --- | --- |
| Virtual environment setup + screenshot of running instances | [Setup](#setup); screenshot: `docs/ms2/running_containers.png` |
| Dockerfile, uv `pyproject.toml` and README per container | `src/data`, `src/model-training`, `src/model-deploy`, `src/api`, `src/rag`, `src/frontend` (static page, no Python) |
| One-command pipeline | `docker compose up --build` ([Run the pipeline](#run-the-pipeline)) |
| Pipeline documentation with exact run steps | this README and each service's README |
| End-to-end evidence: logs + sample input → output | Data: `samples/data/` (raw sample → cleaned snapshot + manifest) and `samples/data/run_log.txt` (full 2025 run from a fresh clone: download → snapshot `ff5237b7d195`). RAG: `src/rag/MS2_materials/` (query → retrieved chunks, full run log). Model: metrics below, training log `src/model-training/logs/training_log.txt`, test-set predictions `src/model-training/output/`. API: `samples/api/` (request → response, plus the model, rag and api log for that request) |
| Data versioning, and which data version each container uses | [Data versioning](#data-versioning) |
| RAG: chunking, vectorization, vector DB, one retrieval example | [RAG over construction reports](#rag-over-construction-reports) |
| Ingestion + preprocessing pipeline | [Data and preprocessing](#data-and-preprocessing) |
| Baseline model: datasets, hyperparameters, model versions, experiment logs, next iteration | [Model](#model-methodology-and-experiments) |
| Wireframe + minimal working app (UI ↔ backend) | [App](#app); mock-up: `docs/ms2/wireframe.png`; app: `src/frontend/index.html` |
| Slides | `docs/` (to add) |

## Architecture

```
                         docker compose up --build
                                    │
            ┌───────────────────────┴───────────────────────┐
            ▼                                               ▼
   data  (runs, then exits)                       rag  (first run: download + index PDFs,
   MBTA CSVs → cleaned snapshot                         then serves GET /search on rag:8001)
   writes ./data/processed/<snapshot-id>/                   │
            │                                               │
            ▼                                               │
   model  (serves POST /predict on :8001)                   │
            │                                               │
            └──────────────────┬────────────────────────────┘
                               ▼
   api  (FastAPI on :8000, POST /chat)  ── also calls the MBTA V3 schedules API and Gemini (Vertex AI)
                               ▲
                               │ nginx forwards /chat and /health to api:8000
   frontend  (nginx on container port 80, reached at localhost:8080)
                               ▲
                               │ the browser loads /app and sends messages to /chat
                            browser
```

- **Start order:** `data` must finish successfully before `model` and `rag` start. `api` waits until `model`
  passes its health check; if `rag` fails, `api` starts anyway and replies without construction notices.
- **How containers talk:** Compose puts every service on one network, and they call each other by service
  name (for example, `api` calls `http://model:8001/predict` and `http://rag:8001/search`).
- **How the page calls the API:** nginx serves `/app` (and `/`) and forwards `/chat` and `/health`
  to the API. The browser calls relative `/chat`, so requests and replies use the same website address.
  `src/frontend/default.conf.template` defines the routes. The frontend settings default to `PORT=80`
  and `API_UPSTREAM=http://api:8000`. On Cloud Run (planned, not deployed yet), each container is its own
  service: the frontend gets `API_UPSTREAM` set to the api's https address, and Cloud Run supplies `PORT`.
  Restart the frontend after recreating the API container so nginx resolves its current address. Port
  8000 remains published locally for direct API debugging.
- **How data moves:** the repo's `data/` folder is mounted into the data container at `/data`. Each
  snapshot's ID is recorded where it's used (see [Data versioning](#data-versioning)).

## Repository structure

```
src/
├── data/      # ingestion + preprocessing: MBTA CSVs → versioned snapshots (Mark)
├── model-training/  # baseline training notebook + training log (Ciro)
├── model-deploy/    # model API on :8001, serving the saved weights (Ciro)
├── rag/       # construction-report retrieval: download, chunk, embed, search (Leo)
├── api/       # backend (FastAPI): /health, /chat (Yanyu) (Leo - RAG Integration)
└── frontend/  # web app (nginx): index.html, which talks to the api (Yanyu)
scripts/
└── explore_month.py   # one-off exploration of one month of MBTA data
samples/
├── data/              # small sample input → output for the data container
└── api/               # sample request → response + run log for the api
docker-compose.yml     # runs the full pipeline with one command
```

Each Python service has its own `Dockerfile`, `pyproject.toml`, `uv.lock` and `README.md`.

## Setup

**Environment.** We run everything locally with Docker Desktop: each service is a container with its own
Python 3.12 environment, built with uv from the service's locked dependencies (`uv sync --locked`), so
every machine installs the same versions.

**Prerequisites**
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (includes Docker Compose)
- [uv](https://docs.astral.sh/uv/) (only needed for local development and tests)
- For the chat: the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and access to our Google Cloud
  project `beyond-the-eta` with the Vertex AI User role (ask Yanyu)

**Credentials.** The chat uses Gemini through Vertex AI in our Google Cloud project, so there is no API key.
Log in once with your Google account:
```bash
gcloud auth application-default login
```
This saves a login file in `~/.config/gcloud/` (macOS/Linux). Compose shares it with the api container,
read-only, at run time (`volumes` in `docker-compose.yml`); it is never copied into an image or committed.
Without it the app still runs, and the chat replies that it can't reach Gemini. The `.gitignore` also excludes
`.env`, `*.json.key` and `secrets/`, so no key file reaches the repo. On Cloud Run the api uses its own
service account instead. Details: [`src/api/README.md`](src/api/README.md).

## Run the pipeline

From the repo root:
```bash
docker compose up --build
```
Then open http://localhost:8080/app and ask about a trip, for example "How do I get from SEC to Widener at
8:30?". The api's interactive docs are at http://localhost:8000/docs.

What happens, in order:

| Service | What it does | First run | Later runs |
| --- | --- | --- | --- |
| `data` | downloads the 2025 MBTA zip if `data/raw/2025/` is empty, incomplete or re-published, cleans it, writes a snapshot, exits | ~1–2 min | ~3 s (snapshot already exists) |
| `model` | loads the saved models and serves `POST /predict` on port 8001 | seconds | seconds |
| `rag` | downloads the construction PDFs, indexes them, then serves `GET /search` | up to ~10 min | quick (unchanged PDFs are skipped) |
| `api` | serves `POST /chat` on port 8000 | seconds | seconds |
| `frontend` | serves the page on port 8080 | seconds | seconds |

Useful commands:
```bash
docker compose logs data                  # one service's logs
docker compose run --build --rm --no-deps data   # run one service on its own
docker compose up --build --no-deps model rag api frontend # just the app, without the data pipeline
docker compose down                       # stop and remove the containers
```

**Local development and tests** (dependencies are managed per service with uv):
```bash
cd src/<service>
uv sync
uv run beyond-eta-<service>
uv run pytest            # data, model-deploy and api have test suites
```

## Deploy to Google Cloud (Cloud Run)

**Live app:** https://frontend-229039346162.us-east4.run.app/app

Each container runs as its own public Cloud Run service in project `beyond-the-eta`, region `us-east4`.
A service only needs the address of what it calls, so they are deployed in this order:

| Service | Address | Calls | Settings |
| --- | --- | --- | --- |
| `model` | https://model-229039346162.us-east4.run.app | nothing | port 8001 |
| `api` | https://api-229039346162.us-east4.run.app | model, MBTA, Gemini (Vertex AI), rag | port 8000, `GOOGLE_CLOUD_PROJECT`, `MODEL_URL` |
| `frontend` | https://frontend-229039346162.us-east4.run.app | api (nginx forwards `/chat` and `/health`) | `API_UPSTREAM` |
| `rag` | not deployed yet | nothing | port 8001 |

Until rag is deployed, the chat works without construction notices. The api runs as the project's default
service account, which is how it reaches Gemini on Vertex AI without a key. `--max-instances 2` caps how many
copies of each service run at once.

**Access:** to build and deploy, your Google account needs the **Editor** and **Cloud Run Admin** roles on
`beyond-the-eta` (ask Yanyu), and the [gcloud CLI](https://cloud.google.com/sdk/docs/install) logged in with
`gcloud auth login` and pointed at the project with `gcloud config set project beyond-the-eta`. Cloud Run Admin
is what allows making a service public.

**One-time setup** (already done): one Artifact Registry repository holds every image.
```bash
gcloud artifacts repositories create beyond-the-eta --repository-format=docker --location=us-east4
```

**Build** each image in Cloud Build, from the repo root. Building in the cloud gives the x86 images Cloud Run
needs (Apple Silicon Macs build ARM images by default).
```bash
gcloud builds submit src/model-deploy --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/model:v1
gcloud builds submit src/api --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/api:v1
gcloud builds submit src/frontend --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/frontend:v1
```

**Deploy**, in order:
```bash
gcloud run deploy model --image us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/model:v1 --region us-east4 --port 8001 --memory 1Gi --max-instances 2 --allow-unauthenticated
gcloud run deploy api --image us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/api:v1 --region us-east4 --port 8000 --max-instances 2 --allow-unauthenticated --set-env-vars GOOGLE_CLOUD_PROJECT=beyond-the-eta,MODEL_URL=https://model-229039346162.us-east4.run.app/predict
gcloud run deploy frontend --image us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/frontend:v1 --region us-east4 --max-instances 2 --allow-unauthenticated --set-env-vars API_UPSTREAM=https://api-229039346162.us-east4.run.app
```
Our Harvard project does not allow `--no-invoker-iam-check`, so services are made public with
`--allow-unauthenticated`.

**Redeploy after a code change:** build the changed service with a new tag (`v2`, `v3`, …) and run its
`gcloud run deploy` line again with that tag. The service keeps its address and settings. To connect rag once
it is deployed:
```bash
gcloud run services update api --region us-east4 --update-env-vars RAG_URL=<rag service address>
```

**Use the API directly:**
```bash
curl https://api-229039346162.us-east4.run.app/health
curl -X POST https://api-229039346162.us-east4.run.app/chat -H "Content-Type: application/json" -d '{"message": "I am leaving SEC for Widener at 8am"}'
```
Interactive docs: https://api-229039346162.us-east4.run.app/docs

The deployed api answering a chat request: [`docs/ms3/api_curl.png`](docs/ms3/api_curl.png).

**Monitoring:** a Cloud Monitoring uptime check (`frontend health`) calls the frontend's `/health` every
15 minutes from several regions (30 s timeout). nginx forwards it to the api, so it covers both. If it fails, an
alert policy sends an email (currently to Yanyu). Each service's requests, response times and errors are under Cloud Run →
service → Metrics, and its logs under Logs, or:
```bash
gcloud run services logs read api --region us-east4 --limit 50
```

## Data and preprocessing

**Source.** [MBTA Bus Arrival Departure Times 2025](https://www.arcgis.com/sharing/rest/content/items/924df13d845f4907bb6a6c3ed380d57a/data)
from the MBTA open data portal (public, CC0): twelve monthly CSVs, ~400 MB zipped. One row is one bus at
one timepoint stop on one trip, with its scheduled and actual time.

**What `src/data` does** (details in [`src/data/README.md`](src/data/README.md)):
1. Downloads the zip if it isn't on disk and records where and when it came from (`SOURCE.json`).
2. Keeps routes 1, 66, 70 and 86 (the `ROUTES` setting), reading each month in chunks to keep memory low.
3. Converts times to Boston time and computes `delay_min` (actual − scheduled), `headway_min` (minutes since
   the previous bus at that stop), hour and day of week.
4. Applies the cleaning rules, counting what each one removes:

| Rule | Why | Rows (2025) |
| --- | --- | --- |
| Drop rows with no trip id | can't be linked to a trip | 104 |
| Drop trips with no actual time at any stop, but count them per route | possibly cancelled buses: reported, not hidden | 28,383 |
| Drop other rows with no actual time | arrival time is what we measure, so we never fill it in | 43,998 |
| Blank headway gaps over 60 min on headway trips | time since a stop's last service period, not a real wait | 701 gaps |
| Keep early buses | for a rider, an early bus is a missed bus | — |

Result: 1,903,095 rows in, 1,830,610 out.

**What the exploration found** (`scripts/explore_month.py`):
- Routes 1 and 66 run almost entirely on headways ("a bus every N minutes"), so we judge them by the wait
  between buses, not the timetable. At Harvard Square on weekdays, the 66's gap is about 9–10 minutes
  typically but 22+ minutes in the worst 10%.
- On schedule-based trips, delay peaks at 5–6 PM (worst 10%: about 12 minutes late over the year).
- About 1.5% of trips have no recorded arrivals at all (about 2% on the 1 and 66).

**Time encoding.** The MBTA re-published the 2025 files on 2026-10-15. The new files write times on a fixed
UTC−5 clock (Eastern Standard Time all year, no daylight saving) even though the values end in "Z"; the
earlier copy was true UTC. We found this when the snapshot ID changed, and confirmed it by matching rows
between the two versions: every month is exactly 5 hours behind, summer and winter. The cleaning code
handles the current files (cleaning version 2).

## Data versioning

Each output of the data container is a **snapshot** in `data/processed/<snapshot-id>/`:
- `stop_events.parquet`: the cleaned data
- `manifest.json`: source files with their SHA-256 hashes, the download source, settings, date range, and
  how many rows each cleaning rule removed

The **snapshot ID** is a hash of the raw files' SHA-256 hashes, the settings (routes, year),
`CLEANING_VERSION` and the SHA-256 of the cleaning code itself (`src/data/src/beyond_eta_data/clean.py`).
The same inputs always give the same ID, on any machine; any change gives a new ID and a new folder, and a
rerun with an existing ID does nothing. Hashing the code means a rule edited without bumping
`CLEANING_VERSION` still gives a new snapshot. `data/processed/LATEST` holds the newest ID for downstream
containers.

The container also makes sure the raw files are the right ones before hashing them. If they were downloaded
by the container (they have a `SOURCE.json`), it downloads the year again when:
- the MBTA re-published it since our download (the portal's "modified" time differs from `SOURCE.json`), or
- a finished year has fewer than 12 monthly CSVs (some were deleted).

A raw file edited on disk changes its hash, so it always gives a new snapshot. A snapshot only counts as
existing when both `manifest.json` and `stop_events.parquet` are there. If the portal can't be reached, the
files on disk are used and a warning is logged.

| Container | Data version used |
| --- | --- |
| `data` | snapshot `f3db9ee24e97`: 2025 files published 2026-10-15, cleaning version 2 |
| `model` | trained on snapshot `ff5237b7d195` (recorded in `src/model-deploy/weights/ranges.json`): the same rows as `f3db9ee24e97`, made before the cleaning code was part of the ID |
| `rag` | 134 Cambridge construction PDFs (2022–2026) downloaded on 2026-10-15, with a data versioning note in the README |
| sample | `samples/data/processed/30d6796fdf1c/` (67 real rows in, 46 out) |
| `api` | no data of its own; calls `model` and `rag` |

An earlier snapshot, `76fe45e51097`, came from the first 2025 download; the MBTA has since replaced those
raw files, so it can't be re-made from them. That's the case the hash is built to catch, and why the raw
files are now stored with DVC.

### Stored versions (DVC)
The snapshot ID tells data versions apart; [DVC](https://dvc.org) stores them so they can be brought back.
`data/raw/2025/` (the raw MBTA files) and `data/processed/` (all snapshots) are kept in the bucket
`gs://beyond-the-eta-ml/dvc`. Git holds only the small pointer files `data/raw/2025.dvc` and
`data/processed.dvc`, which record the hash of each folder, so every commit names the exact data that goes
with it.

Setup (once): install DVC with `uv tool install "dvc[gs]"`, then log in with an account that can read the
bucket: `gcloud auth application-default login`.

Get the data for the commit you have checked out:
```bash
dvc pull
```

After the data container makes a new snapshot (or downloads a re-published year), record and upload it:
```bash
dvc add data/raw/2025 data/processed
git add data/raw/2025.dvc data/processed.dvc
git commit -m "Data: snapshot <id>"
dvc push
```

To go back to an older version, check out its commit and run `dvc checkout` (or `dvc pull` if it isn't in
your local cache).

## Model: methodology and experiments

**Task.** Predict `delay_min` (minutes late) for one bus at one timepoint stop, with an 80% range.

**Data and split.** Snapshot `ff5237b7d195`, split by time to avoid leakage: train on Jan–Sep 2025
(1,355,327 rows), test on Oct–Dec 2025 (475,283 rows).

**Features.** Only what is known before the trip: route, direction, stop, headway or schedule trip, stop type,
stop order in the trip, day of week, and scheduled time of day (as minutes and as sine/cosine, so 11:59 PM
and 12:00 AM are close). We deliberately leave out the previous stop's actual delay: it isn't known when a
rider plans a trip, so using it would make the model look better in testing than in practice.

**Models and hyperparameters**
- Random forest: 100 trees, `min_samples_leaf=50`, `max_samples=0.2`, categorical features ordinal-encoded.
- MLP: hidden layers (64, 32), batch size 1024, at most 30 epochs with early stopping (patience 3, on a random
  10% of the training rows), one-hot categorical and standardized numeric features. It ran all 30 epochs:
  early stopping never triggered and validation R² was still rising (0.128 → 0.171).

**Results on Oct–Dec 2025** (point predictions):

| Model | MAE (min) | RMSE (min) | R² |
| --- | --- | --- | --- |
| Zero (bus is on schedule) | 4.626 | 6.780 | −0.081 |
| Global mean | 4.536 | 6.524 | −0.001 |
| Historical mean by route / direction / stop / hour | 4.430 | 6.259 | 0.079 |
| MLP | 4.338 | 6.115 | 0.121 |
| **Random forest** | **4.321** | **6.111** | **0.122** |

**80% ranges.** Each model is refit on Jan–Jul; the 10th and 90th percentiles of its errors on Aug–Sep become
fixed offsets around its prediction. On Oct–Dec:

| Model | Coverage (target 0.80) | Width (min) |
| --- | --- | --- |
| MLP | 0.773 | 12.8 |
| Random forest | 0.769 | 12.6 |

**Experiment log.** [`src/model-training/logs/training_log.txt`](src/model-training/logs/training_log.txt) has the settings, the MLP's
loss and validation R² per epoch, and the results above.

**Experiment tracking (MS3).** Each training run is also logged to Weights & Biases (project `beyond-the-eta`): settings,
MLP loss and validation R² per epoch, the results tables and the saved models. Run it with
`export WANDB_API_KEY=<key>` then `docker compose run --build --rm --no-deps model-training`; details in
[`src/model-training/README.md`](src/model-training/README.md).

**Reading the results.** The models beat every simple baseline, but modestly: the random forest's MAE is 2.5%
lower than the historical mean's. Most bus delay is not explained by the stop and time alone. The ranges are
close to their target but slightly narrow (77% vs. 80%), possibly because fall delays run higher than the
summer months used to set the offsets. The MLP's validation R² (0.171) is higher than its test R² (0.121)
because its validation rows are a random sample of Jan–Sep, not later months.

**Model version served.** `src/model-deploy/weights/random_forest.joblib` (default) and `mlp.joblib`, trained on
snapshot `ff5237b7d195`. The api calls `POST /predict` with a route, boarding stop, exit stop and scheduled
time, and gets predicted departure and arrival times with 80% ranges. See [`src/model-deploy/README.md`](src/model-deploy/README.md).

**Training and serving are separate containers**, following the course template: `src/model-training` runs
the notebook (`docker compose run --build --rm --no-deps model-training`, kept out of `docker compose up`
because training takes a while) and writes models to `data/models/<snapshot>/`; `src/model-deploy` serves
the copies in its `weights/` folder and has tests (`uv run pytest`).

**Next iteration**
- Train the MLP longer (it hadn't converged at 30 epochs).
- Add the median as a baseline, and have model-deploy load the newest models from `data/models/` instead of
  copies made by hand.
- Recalibrate ranges on recent months, and report calibration by route and hour.
- Add features available before a trip: weather, construction near the route, recent reliability.
- Compare against the MBTA's own live predictions, which needs a logger collecting them from now on.

## RAG over construction reports

Construction often explains why a route is unreliable, so the app looks up relevant passages in Cambridge's
[Weekly Construction Highlights](https://www.cambridgema.gov/departments/publicworks/cityprojects/weeklyconstructionhighlights).

1. **Collect** (`download.py`): downloads every linked report from 2022 on.
2. **Chunk** (`ingest.py`): extracts each page's text with PyMuPDF and splits it into 120-word chunks, one
   starting every 100 words, so neighboring chunks overlap by 20 words.
3. **Vectorize + store** (`ingest.py`): embeds each chunk with Chroma's default local embedding model (all-MiniLM-L6-v2) and
   stores it with its report, page and link in a persistent Chroma collection. Reports that haven't changed
   are skipped on reruns.
4. **Retrieve** (`query.py`, `serve.py`): embeds the question with the same model and returns the 3 closest
   chunks; `serve.py` offers this as `GET /search?q=...` for the api.

**Example** (full log in `src/rag/MS2_materials/last_run.txt`):

| Query | Top results (of 2,870 chunks) |
| --- | --- |
| "Construction on Mount Auburn Street" | 2025, week of May 12, p. 7: ductbank excavation with a sidewalk closure and daily single-lane closure on Mt. Auburn St · 2025, week of July 21, p. 1: full street closure at 221 Mt Auburn St · 2025, week of July 28, p. 1: the same closure, repeated |

It doesn't yet filter by date or map streets to bus routes.

## App

The MS1 wireframe of the route comparison page grew into the working app: a single page,
`src/frontend/index.html`, served by nginx, that talks to the FastAPI backend:

1. The page sends the chat message to `POST /chat`.
2. Gemini reads the message into structured fields: origin, destination, leave time, route.
3. The api builds each option: the next scheduled buses from the MBTA V3 API, the predicted arrival and its
   range from the model, walking legs, and construction notices from RAG.
4. The api combines the legs into a usual and a latest trip time, rates reliability High / Medium / Low, and
   ranks the options.
5. Gemini writes a two-to-three-sentence reply from those numbers only. Times and routes always come from
   the code, never from the LLM.

The page shows the reply, the ranked options and a map.

Mock-up: `docs/ms2/wireframe.png` (screen flow, refined from the MS1 mock-up). Working app: `src/frontend/index.html`.

## Limitations and next steps

- **Rating existing predictions.** The app shows only our own predictions for now. MS3 adds the MBTA’s live predictions and scores how reliable they are against actual arrivals, which is the project’s core goal.
- **Model.** Modest gains over the historical average; training runs in a notebook rather than the pipeline;
  ranges slightly under-cover.
- **Scope.** Four routes and preset trips; real trip options will come from existing planners.
- **Data freezing.** The manifest detects a changed source, but doesn't keep the old files.

## References

1. Brier, G. W. (1950). Verification of forecasts expressed in terms of probability. *Monthly Weather Review*,
   78(1), 1–3.
2. Gneiting, T., & Raftery, A. E. (2007). Strictly proper scoring rules, prediction, and estimation.
   *Journal of the American Statistical Association*, 102(477), 359–378.
3. Gneiting, T., Balabdaoui, F., & Raftery, A. E. (2007). Probabilistic forecasts, calibration and sharpness.
   *Journal of the Royal Statistical Society: Series B*, 69(2), 243–268.
4. Furth, P. G., & Muller, T. H. J. (2006). Service reliability and hidden waiting time: Insights from
   automatic vehicle location data. *Transportation Research Record*, 1955, 79–87.
5. Kittelson & Associates et al. (2013). *Transit Capacity and Quality of Service Manual, Third Edition*
   (TCRP Report 165). Transportation Research Board.
6. Breiman, L. (2001). Random forests. *Machine Learning*, 45(1), 5–32.
7. Lewis, P., et al. (2020). Retrieval-augmented generation for knowledge-intensive NLP tasks. *Advances in
   Neural Information Processing Systems*, 33.
8. MBTA / MassDOT Open Data Portal. MBTA Bus Arrival Departure Times 2025 (CC0).
9. City of Cambridge Department of Public Works. Weekly Construction Highlights.
