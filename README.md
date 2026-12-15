# AC215 Project: Beyond the ETA

A reliability-aware campus travel assistant for Harvard (Cambridge and Allston). Map apps give one arrival
time; we measure how far MBTA buses actually stray from their schedules and show a typical and a bad-case
time for each option, so students can pick the trip least likely to make them late.

We don't build a trip planner. The app compares bus options (direct, or two buses with one change) and walking for
trips between any places near 30 MBTA bus routes: every bus into Harvard Square, and Harvard, Allston, Brighton,
Brookline, Longwood, Roxbury, Back Bay, Central Square, MIT, Watertown, Waltham. A rider can name one of 84 places or
any building or street address near these buses. Later milestones plug into existing planners. Our value
is the data: a year of MBTA scheduled vs. actual bus times and Cambridge construction reports.

**Live app:** https://frontend-229039346162.us-east4.run.app/app (Cloud Run) and http://136.90.109.82/app (Kubernetes)

**Team:** Ciro Zhang, Leo Zhang, Mark Hu, Yanyu Lei

**Slides (MS4):** [`docs/ms4/AC215_MS4_slides.pdf`](docs/ms4/AC215_MS4_slides.pdf)

**Milestone 5 documents** (CI/CD, tests, Kubernetes, ML pipeline, video slides, blog): [`docs/ms5/`](docs/ms5/README.md)

**Milestone 5 evidence** (screenshots of each requirement): [`docs/ms5/evidence.md`](docs/ms5/evidence.md)

## Milestone 5 deliverables

Where each item from the [Milestone 5 guidelines](https://harvard-iacs.github.io/2026-AC215/milestone5/) lives.
Screenshots and logs for each: [`docs/ms5/evidence.md`](docs/ms5/evidence.md).

### Objectives

| # | Requirement | Where | Evidence |
| --- | --- | --- | --- |
| 1 | Deploy the application to a Kubernetes cluster | [`k8s/`](k8s/): GKE Autopilot cluster `beyond-eta`, a Deployment, Service and HorizontalPodAutoscaler per service ([Deploy to Kubernetes](#deploy-to-kubernetes-gke)) | Live at http://136.90.109.82/app; [deployments and autoscalers](docs/ms5/screenshots/05b_deploy_to_gke.png) |
| 2 | Scale up and down with the load; document the commands, with screenshots or logs | [`k8s/load_test.sh`](k8s/load_test.sh); commands in [`k8s/README.md`](k8s/README.md#scaling-demo) | api 2 → 6 copies under load, back to 2 after: [up](docs/ms5/screenshots/08_scaling_up.png), [load test output](docs/ms5/screenshots/08b_load_test_output.png), [down](docs/ms5/screenshots/09_scaling_down.png), [log](docs/ms5/scaling_log.txt) |
| 3 | CI: unit tests across every container | [`ci.yml`](.github/workflows/ci.yml): `Test (<service>)` for api, data, model-deploy, model-training, rag; frontend tests in `Lint` ([Continuous integration](#continuous-integration)) | [PR checks](docs/ms5/screenshots/01_pr_checks.png); every test: [`docs/testing.md`](docs/testing.md) |
| 4 | CI: integration tests on the exposed API on every pull request | `Integration (running API)` in `ci.yml`: the real frontend, api, model and rag containers called over HTTP ([`tests/integration/`](tests/integration/README.md)) | [PR checks](docs/ms5/screenshots/01_pr_checks.png), [14 tests passing](docs/ms5/screenshots/02_integration_tests.png) |
| 5 | CD: deploy to the Kubernetes cluster when changes merge into `main` | [`deploy.yml`](.github/workflows/deploy.yml): after CI passes on `main`, builds the changed images, `kubectl apply -k k8s/`, rolls back if unhealthy | [Deploy run after a merge](docs/ms5/screenshots/05a_deploy_images.png) ([to GKE](docs/ms5/screenshots/05b_deploy_to_gke.png)) |
| 6 | At least 70% line coverage for the API and backend (frontend encouraged) | `--cov-fail-under=70` in every `Test` check; 10 frontend JavaScript tests in `Lint` | api 99%, data 95%, model-deploy 95%, model-training 78%, rag 94% ([api](docs/ms5/screenshots/03a_coverage_api.png), [data, model-deploy](docs/ms5/screenshots/03b_coverage_data_model-deploy.png), [model-training, rag](docs/ms5/screenshots/03c_coverage_model-training_rag.png)) |
| 7 | Document the functions and modules without tests | [`.github/ci.md`](.github/ci.md#what-is-not-unit-tested-and-why): each one, why, and what checks it instead | |
| 8 | ML pipeline: preprocessing, training and evaluation | Vertex AI pipeline: `data` → `train_live` → `evaluate_live` → `promote` ([ML pipeline](#ml-pipeline-vertex-ai), [`src/pipeline/README.md`](src/pipeline/README.md)) | [Pipeline run, all steps green](docs/ms5/screenshots/07_vertex_pipeline_run.png) |
| 9 | Automated retraining and deployment on new data or code changes | New data: monthly schedule. Code: [`retrain.yml`](.github/workflows/retrain.yml) after a merge that changes `src/data`, `src/model-training` or `src/pipeline`. `promote` switches the served model | [Retrain run after a merge](docs/ms5/screenshots/06_retrain_run.png) → [pipeline run](docs/ms5/screenshots/07_vertex_pipeline_run.png); its model went live on Dec 14 |
| 10 | Deploy only models that pass performance thresholds; document the metrics | The go-live gate: every forest's 80% range holds 77–83% of test buses and its MAE is at most the live model's + 0.05 min; `promote` then checks `/health` and `/predict` and rolls back otherwise ([`src/pipeline/README.md`](src/pipeline/README.md)) | Each run's `decision.json` in `gs://beyond-the-eta-ml/pipeline-runs/<run>/` |

### Repository and README

| # | Requirement | Where |
| --- | --- | --- |
| 11 | Well-structured, modular codebase | One container per service in `src/` (data, model-training, model-deploy, rag, api, frontend, pipeline), each with its own README and tests ([Repository structure](#repository-structure)) |
| 12 | Prerequisites and setup instructions | [Setup](#setup) |
| 13 | Deployment instructions | [Deploy to Kubernetes](#deploy-to-kubernetes-gke) and [`k8s/README.md`](k8s/README.md); [Cloud Run](#deploy-to-google-cloud-cloud-run); [ML pipeline](#ml-pipeline-vertex-ai) |
| 14 | Usage details and examples | [Run locally](#run-locally-docker-compose) (example questions), [Use the API directly](#use-the-api-directly) (`curl` examples), [App](#app) |
| 15 | Known issues and limitations | [Known issues and limitations](#known-issues-and-limitations) |
| 16 | Submit the `main` branch | `main` |

### Other deliverables

| Requirement | Where |
| --- | --- |
| Video: 6 minutes, MP4, at least 720p (problem and solution, architecture, live demo, challenges) | Submitted through the course portal; slides in [`docs/ms5/slides/`](docs/ms5/slides/) |
| Blog post: 600–800 words for a general audience, with visuals | Source in [`docs/ms5/blog/`](docs/ms5/blog/), diagrams in [`docs/ms5/diagrams/`](docs/ms5/diagrams/); link submitted through the course portal |
| Self and peer review forms | Submitted through the course portal |
| Showcase (Dec 14): app live on GCP at a public URL, with a QR code | http://136.90.109.82/app (GKE) and https://frontend-229039346162.us-east4.run.app/app (Cloud Run) |
| Submission | Repository link (`main`), video file, blog post link and review forms through the course portal by Dec 15, 10 PM ET |

### Milestone 4 feedback

| Feedback | What we did | Where |
| --- | --- | --- |
| Running locally needs a Google Cloud login and a model download | `docker compose up --build` works with nothing set up: a small sample model in git (2.3 MB, same 30 routes) and a fake Gemini that reads the message with simple rules. One override file switches to real Gemini, one variable to the full model | [Run locally](#run-locally-docker-compose), [`src/model-deploy/sample_model/`](src/model-deploy/sample_model/), [`src/api/README.md`](src/api/README.md) |
| Everyone should be able to explain CI | A one-minute walk-through of every check and the deploy | [`.github/ci.md`](.github/ci.md#ci-in-one-minute-what-to-say-when-asked) |
| No JavaScript tests for the frontend | The page's pure helpers moved to `src/frontend/helpers.js`, with 10 unit tests (Node's test runner) run in CI's Lint check; the rest of the page is covered by the Chrome system tests | [`src/frontend/tests/helpers.test.js`](src/frontend/tests/helpers.test.js), [`docs/testing.md`](docs/testing.md) |
| The rate limit is counted per instance | Documented: each api copy counts on its own, so the real limit grows with the number of copies; a shared counter (Redis) is the fix | [Cost controls](#cost-controls), [`k8s/README.md`](k8s/README.md#notes) |

## Changes since Milestone 4

- **Kubernetes:** the four app containers run on GKE with autoscaling, deployed by GitHub Actions on every merge into
  `main`, logging in to Google without a stored key.
- **Run locally without setup:** sample model and fake Gemini by default.
- **Frontend tests:** JavaScript unit tests for the page's helpers, in CI.
- **CI:** coverage gate raised to 70%; integration tests against the running containers on every pull request;
  retraining when the data or training code changes (`retrain.yml`).
- **Pipeline:** `pipeline-sa` may now wait for Cloud Run's model switch, so a code change retrains and deploys end to end.
- **Docs:** CI walk-through, every test listed ([`docs/testing.md`](docs/testing.md)), MS5 evidence ([`docs/ms5/`](docs/ms5/README.md)).

## Milestone 4 deliverables

Where each item from the [Milestone 4 guidelines](https://harvard-iacs.github.io/2026-AC215/milestone4/) lives.
Submitted on branch `milestone4`.

### Objectives

| # | Requirement | Where | Evidence |
| --- | --- | --- | --- |
| 1 | Design document: UI mockups and flow, solution and technical architecture, data flow, sequence diagram, API contract, code organization | [`docs/ms4/application_design_document.md`](docs/ms4/application_design_document.md), sections 1–7; diagram sources in [`docs/ms4/diagrams/`](docs/ms4/diagrams/) | Screenshots of the app: [`docs/ms4/screen_flow.png`](docs/ms4/screen_flow.png), `docs/ms4/ui_*.png` |
| 2 | Frontend and API in containers, running locally with one command; URL and port documented | `docker compose up --build` ([Run locally](#run-locally-docker-compose)): the page at http://localhost:8080/app, the api's docs at http://localhost:8000/docs | The same images run the [live app](https://frontend-229039346162.us-east4.run.app/app); steps and ports in [Run locally](#run-locally-docker-compose) |
| 3 | CI with GitHub Actions: build, lint and test on every push and pull request, each component on its own | [`.github/workflows/ci.yml`](.github/workflows/ci.yml); [Continuous integration](#continuous-integration); [`.github/ci.md`](.github/ci.md). Only the services a change touches are tested and built | [Actions tab](https://github.com/CiroZhang/ac215_BeyondTheEta/actions/workflows/ci.yml): every run's lint, test (with coverage table) and build checks |
| 4 | Unit, integration and system tests, at least 50% coverage, reported in CI | `src/*/tests/`; every test check runs `pytest --cov-fail-under=50` and shows a coverage table | Coverage: api 99%, data 97%, model-deploy 97%, model-training 84%, rag 97% |
| 5 | Test documentation: strategy, tools, how to run the tests by hand | Strategy and tools: [`.github/ci.md`](.github/ci.md#test-strategy); every test by service: [`docs/testing.md`](docs/testing.md); commands: [Continuous integration](#continuous-integration) | |
| 6 | API contract | [`docs/ms4/api/API.md`](docs/ms4/api/API.md); interactive docs at https://api-229039346162.us-east4.run.app/docs | |
| 7 | Least-privilege service accounts (MS3 question) | One account per service and for the pipeline, each with only the roles its code uses: [Deploy to Google Cloud](#deploy-to-google-cloud-cloud-run) | |

### Milestone 3 feedback

| Feedback | What we did | Where |
| --- | --- | --- |
| One consistent slide style | One theme for every slide, with the same colors as the diagrams | Slides: [`docs/ms4/AC215_MS4_slides.pdf`](docs/ms4/AC215_MS4_slides.pdf) |
| The web app covers few routes and stops | 30 bus routes and 84 places; any address in Greater Boston is matched to the closest place; trips with two buses and trips with a stop | [App](#app), [`src/api/README.md`](src/api/README.md) |
| The API uses next Monday's schedule, so live predictions are never used | The api asks for today's timetable; buses due within 30 minutes get the live model's prediction | [Live model for serving](#live-model-for-serving) |
| Train the live model in the pipeline, not a notebook | Monthly Vertex AI pipeline: `data` → `train_live` → `evaluate_live` → `promote` | [ML pipeline (Vertex AI)](#ml-pipeline-vertex-ai), [`src/pipeline/README.md`](src/pipeline/README.md) |
| Version the RAG index | Each index has a version ID, shown on `GET /health` and `GET /version`; the reports and the index are stored with DVC | [Data versioning](#data-versioning), [`src/rag/README.md`](src/rag/README.md#index-versioning) |
| Timeouts, retries and fallbacks for the model and the MBTA API | Every MBTA and model call has a timeout and is tried twice; model down: timetable only; MBTA down: walking only | [Design document](docs/ms4/application_design_document.md#3-technical-architecture) |
| Monitor prediction quality against actual arrivals | Every prediction is logged; the pipeline grades them against the published arrivals and raises an alert when they get worse | [`src/pipeline/README.md`](src/pipeline/README.md) |
| Random split by day: show nearby days don't leak | Holding out random days, weeks or months gives the same error (4.01, 4.02, 4.06 min) | [Model](#model-methodology-and-experiments) |
| Rate limits should match what is deployed | Documented as deployed: 20 chats a minute and 500 a day per api copy, at most 2 copies | [Cost controls](#cost-controls) |

### Deliverables and submission

| Requirement | Where |
| --- | --- |
| Code for all components, organized and documented | `src/*`, one README per service ([Repository structure](#repository-structure)) |
| Changes since Milestone 3 highlighted | [Changes since Milestone 3](#changes-since-milestone-3) |
| Slides for the TF presentation | [`docs/ms4/AC215_MS4_slides.pdf`](docs/ms4/AC215_MS4_slides.pdf) |
| Submission | branch `milestone4`; full commit hash on Canvas |

## Changes since Milestone 3

- **App:** 30 bus routes and 84 places, address lookup, trips with two buses or a stop, MBTA alerts on the
  proposed routes, and today's timetable with live predictions.
- **Pipeline:** the live model is retrained, graded and promoted monthly in Vertex AI, with a rollback if the new
  model doesn't answer. The live model now covers 30 routes: average error 2.25–3.71 min, 79–80% of buses inside
  the 80% range.
- **Monitoring:** every prediction is logged and graded against actual arrivals, with alerts.
- **Reliability:** timeouts, retries and fallbacks for every outside call.
- **Security:** each service and the pipeline runs as its own least-privilege service account instead of the
  project's default Editor account ([Deploy to Google Cloud](#deploy-to-google-cloud-cloud-run)).
- **Data:** cleaning version 3 (Boston clock with daylight saving, checked month by month) and a rolling 12-month
  window.
- **RAG:** a version ID for each index, stored with DVC.
- **CI and tests:** GitHub Actions lints, tests and builds only the services a change touches; unit, integration and
  system tests with at least 50% coverage, listed in [`docs/testing.md`](docs/testing.md).
- **Design document:** [`docs/ms4/application_design_document.md`](docs/ms4/application_design_document.md).

<br>

---
---

# Project documentation

*Everything below documents the full system (Milestones 1–5). The Milestone 5 summary is at the top.*

## Contents
- [Architecture](#architecture)
- [Repository structure](#repository-structure)
- [Setup](#setup)
- [Run locally (Docker Compose)](#run-locally-docker-compose)
- [Continuous integration](#continuous-integration)
- [Deploy to Kubernetes (GKE)](#deploy-to-kubernetes-gke)
- [Deploy to Google Cloud (Cloud Run)](#deploy-to-google-cloud-cloud-run)
- [ML pipeline (Vertex AI)](#ml-pipeline-vertex-ai)
- [Data and preprocessing](#data-and-preprocessing)
- [Data versioning](#data-versioning)
- [Model: methodology and experiments](#model-methodology-and-experiments)
- [RAG over construction reports](#rag-over-construction-reports)
- [App](#app)
- [Known issues and limitations](#known-issues-and-limitations)
- [Milestone 3 (archive)](#milestone-3-archive)
- [Milestone 2 (archive)](#milestone-2-archive)
- [References](#references)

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
                               │ nginx forwards /chat, /warm and /health to api:8000
   frontend  (nginx on container port 80, reached at localhost:8080)
                               ▲
                               │ the browser loads /app and sends messages to /chat
                            browser
```

- **Start order:** `data` must finish successfully before `model` and `rag` start. `api` waits until `model`
  and `rag` pass their health checks (on a first run `rag` takes up to ~10 min to index the reports); if `rag`
  fails, `api` starts anyway and replies without construction notices.
- **How containers talk:** Compose puts every service on one network, and they call each other by service
  name (for example, `api` calls `http://model:8001/predict` and `http://rag:8001/search`).
- **How the page calls the API:** nginx serves `/app` (and `/`) and forwards `/chat`, `/warm` and `/health`
  to the API. The browser calls relative `/chat`, so requests and replies use the same website address.
  `src/frontend/default.conf.template` defines the routes. The frontend settings default to `PORT=80`
  and `API_UPSTREAM=http://api:8000`. On Cloud Run, each container is its own
  service: the frontend gets `API_UPSTREAM` set to the api's https address, and Cloud Run supplies `PORT`.
  Restart the frontend after recreating the API container so nginx resolves its current address. Port
  8000 remains published locally for direct API debugging.
- **How data moves:** the repo's `data/` folder is mounted into the data container at `/data`. Each
  snapshot's ID is recorded where it's used (see [Data versioning](#data-versioning)).

## Repository structure

```
src/
├── data/      # ingestion + preprocessing: MBTA CSVs → versioned snapshots (Mark)
├── model-training/  # the monthly training + grading the pipeline runs: train_live.py, evaluate_live.py (Ciro)
├── model-deploy/    # model API on :8001; loads the model folder from the bucket, logs every prediction (Ciro)
├── rag/       # construction-report retrieval: download, chunk, embed, search (Leo)
├── api/       # backend (FastAPI): /health, /chat (Yanyu) (Leo - RAG Integration)
├── frontend/  # web app (nginx): index.html, which talks to the api (Yanyu)
└── pipeline/  # Vertex AI pipeline: data → train → grade → go live if better, monthly (Leo, Ciro)
k8s/                   # Kubernetes (GKE): Deployment, Service and autoscaler per service; setup.sh, load_test.sh
tests/integration/     # integration tests against the running containers (every pull request)
research/              # not run by the app: notebooks, experiments and logs behind the design, MS2 materials
├── model/             # baseline, improvements, intervals, live_model notebooks; experiments_live.py; logs/
├── data/              # explore_month.py: first look at the MBTA data
└── rag-ms2/           # MS2 RAG run log and example
samples/
├── data/              # small sample input → output for the data container
└── api/               # sample request → response + run log for the api
docs/                  # screenshots + slides: ms2/, ms3/, ms4/ (design doc), ms5/ (evidence, blog, video slides); testing.md
.github/               # workflows/: ci.yml (CI), deploy.yml (deploy to GKE), retrain.yml (retrain); ci.md, cd.md
ruff.toml              # Python lint settings, used by CI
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
- Only for real Gemini or the real model locally (the default local run needs neither): the
  [gcloud CLI](https://cloud.google.com/sdk/docs/install) and access to our Google Cloud project `beyond-the-eta`
  with the Vertex AI User role (ask Yanyu)

**Credentials (only for real Gemini locally).** Gemini runs through Vertex AI in our Google Cloud project, so there
is no API key. Log in once with your Google account:
```bash
gcloud auth application-default login
```
This saves a login file in `~/.config/gcloud/` (macOS/Linux). `docker-compose.vertex.yml` shares it with the api
container, read-only, at run time; it is never copied into an image or committed. The `.gitignore` also excludes
`.env`, `*.json.key` and `secrets/`, so no key file reaches the repo. On Cloud Run the api uses its own
service account instead. Details: [`src/api/README.md`](src/api/README.md).

## Run locally (Docker Compose)

**No setup needed.** On a fresh clone, from the repo root:
```bash
docker compose up --build
```
Then open http://localhost:8080/app and ask about a trip, for example "How do I get from the SEC to Widener at
8:30?", "Longwood to Central Square at 9am" (two buses with a change) or "MIT to Widener to the SEC" (a trip with a
stop). The api's interactive docs are at http://localhost:8000/docs.

This needs no Google Cloud login and no download, because two stand-ins are used by default:
- **Sample model:** `src/model-deploy/sample_model/` (a few MB, in git). It has the same inputs, forests, calibration
  and folder layout as the live model, but 10 trees per forest fitted on a sample of the 30-route data, so its errors
  are a little larger. It is built by `src/model-training/src/sample_model.py`.
- **Fake Gemini** (`GEMINI_MODE=fake`, `src/api/src/beyond_eta_api/fake_gemini.py`): simple rules read the places
  ("from X to Y", nicknames like "SEC"), the time and the bus, and a fixed template writes the reply. The routes and
  times are computed by the same code either way. Each reply ends with "(Demo mode: ...)".

To use the real ones (needs access to the `beyond-the-eta` Google Cloud project):
```bash
# real model (~560 MB)
mkdir -p src/model-deploy/weights
gcloud storage cp "gs://beyond-the-eta-ml/models/42bf66d69fab/live_model/1039674624444465152/*" src/model-deploy/weights/
MODEL_DIR=./src/model-deploy/weights docker compose up --build
# real Gemini on Vertex AI (after `gcloud auth application-default login`, see Setup)
docker compose -f docker-compose.yml -f docker-compose.vertex.yml up --build
```

What starts:

| Service | What it does | First run | Later runs |
| --- | --- | --- | --- |
| `model` | loads the model folder and serves `POST /predict` on port 8001 | seconds | seconds |
| `rag` | downloads the construction PDFs, indexes them, then serves `GET /search` | up to ~10 min (replies have no construction notices until then) | quick (unchanged PDFs are skipped) |
| `api` | serves `POST /chat` on port 8000 | seconds | seconds |
| `frontend` | serves the page on port 8080 | seconds | seconds |

The data pipeline (`data`, and retraining with `model-training`) runs only when asked:
`docker compose --profile pipeline up --build`. It downloads the MBTA data and writes a snapshot to `data/`.

Useful commands:
```bash
docker compose logs data                  # one service's logs
docker compose run --build --rm --no-deps data   # run one service on its own
docker compose down                       # stop and remove the containers
```

**Local development and tests** (dependencies are managed per service with uv):
```bash
cd src/<service>
uv sync
uv run beyond-eta-<service>
uv run pytest            # api, data, model-deploy and rag have test suites
```

## Continuous integration

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs on every push and pull request, on
GitHub's servers. A first check, `Changes`, picks the services a change touches; lint then runs with those services'
tests and builds. On every pull request (and on `main`), the integration tests start the real containers and call
them over HTTP. Any red check means something to fix. Full details, including how to fix common failures:
[`.github/ci.md`](.github/ci.md).

| Job | Checks | What it runs |
| --- | --- | --- |
| Lint | 1 | ruff on all Python (`ruff.toml`), ESLint and unit tests (`npm test`) on the page's JavaScript (`src/frontend`), `docker compose config` |
| Test | up to 5: api, data, model-deploy, model-training, rag | pytest with coverage; fails if a test fails or coverage is under 70% |
| Build | up to 6: one per service | `docker build` for each image, nothing pushed (rag with `BUILD_INDEX=0`: no report download) |
| Integration | 1, on pull requests and `main` | the frontend, api, model and rag images started with [`tests/integration/docker-compose.yml`](tests/integration/docker-compose.yml) (sample model, fake Gemini, MBTA faked), then 14 tests over HTTP: a trip question through nginx and every service, each service's contract and errors ([`tests/integration/README.md`](tests/integration/README.md)) |

**Test suites** (unit, integration and system; all run offline, with outside services replaced by fakes; every test
is listed in [`docs/testing.md`](docs/testing.md)):

| Service | Tests | What they cover |
| --- | --- | --- |
| api | 168 | `/chat` and `/health` end to end through FastAPI, route scoring and ranking, time rules, Gemini and rag calls, MBTA alerts, retries and fallbacks, rate limit; the real page in Chrome (system tests) |
| data | 38 | cleaning rules, the clock check, download and re-download logic, snapshot IDs, the full pipeline on sample data |
| model-deploy | 38 | predictions and ranges, live MBTA readings, choosing a forest, `/predict` and `/health`, the sample model in git |
| frontend | 10 | the page's helpers in `helpers.js` (Node's test runner): clock times, HTML escaping, Boston time, route sentences, where a dot is on the map |
| model-training | 12 | the go-live gate and the alert rules, on a small made-up snapshot |
| rag | 28 | PDF chunking and re-indexing, index version and manifest, retrieval order, `GET /search` answer shape, `/health`, `/version` and `/docs`, report download, the entry point |
| `.github` | 6 | which services a change tests and builds |

The model-deploy tests build small stand-in live forests when the real ones aren't in `weights/` (as in CI), and
the rag tests use a small offline embedding in place of Chroma's ~80 MB model, so no test needs Google Cloud or
the internet.

**Results:** the Actions tab on GitHub, and the checks next to each commit or pull request. Each test check's
summary page shows the test count and a coverage table; `junit.xml` and `coverage.xml` are attached as artifacts.

**Run the same checks locally:**
```bash
uvx ruff check .                                   # from the repo root; add --fix for import order
cd src/frontend && npm ci && npm run lint && npm test
cd src/<service> && uv run pytest --cov=<package> --cov-fail-under=70
# <package>: beyond_eta_api, beyond_eta_data, beyond_eta_model (model-deploy) or beyond_eta_rag
```

**Coverage** (at least 70% per service, enforced in CI): api 99%, data 95%, model-deploy 95%, model-training 78%,
rag 94%. What isn't unit tested (the Vertex pipeline definition, the page's JavaScript, entry points, live MBTA calls)
and what checks it instead: [`.github/ci.md`](.github/ci.md#what-is-not-unit-tested-and-why).

## Deploy to Kubernetes (GKE)

The four app containers also run on a GKE Autopilot cluster (`beyond-eta`, `us-east4`), defined in [`k8s/`](k8s/).
**Live on GKE:** http://136.90.109.82/app.
Each service is a Deployment with a HorizontalPodAutoscaler that scales it on CPU (the api from 2 to 6 copies), and
only the frontend has a public address. **Every merge into `main` deploys automatically**: once CI passes,
[`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) builds and pushes only the services whose code changed,
applies `k8s/` with `kubectl apply -k`, waits for every service to be healthy, and rolls a service back if it isn't.
GitHub logs in to Google with Workload Identity Federation, so no key is stored. Setup, the scaling demo
(`k8s/load_test.sh`; in our run the api went from 2 to 6 copies within 45 s) and notes: [`k8s/README.md`](k8s/README.md).

**Retraining on code changes:** when a merge into `main` changes `src/data/`, `src/model-training/` or `src/pipeline/`,
[`.github/workflows/retrain.yml`](.github/workflows/retrain.yml) builds those images from that commit and submits one
Vertex AI pipeline run; the new model goes live only if it passes the pipeline's gate ([ML pipeline](#ml-pipeline-vertex-ai)).
New data is retrained on by the monthly schedule. Details and setup: [`.github/cd.md`](.github/cd.md).

## Deploy to Google Cloud (Cloud Run)

**Live app:** https://frontend-229039346162.us-east4.run.app/app

Each container runs as its own public Cloud Run service in project `beyond-the-eta`, region `us-east4`.
A service only needs the address of what it calls, so they are deployed in this order:

| Service | Address | Calls | Settings |
| --- | --- | --- | --- |
| `model` | https://model-229039346162.us-east4.run.app | MBTA (only for a bus due within 30 min), Open-Meteo weather | port 8001; 4 GiB memory for the live forests |
| `rag` | https://rag-229039346162.us-east4.run.app | nothing | port 8001; search index built into the image |
| `api` | https://api-229039346162.us-east4.run.app | model, MBTA, Gemini (Vertex AI), rag | port 8000, `GOOGLE_CLOUD_PROJECT`, `MODEL_URL`, `RAG_URL` |
| `frontend` | https://frontend-229039346162.us-east4.run.app | api (nginx forwards `/chat`, `/warm` and `/health`) | `API_UPSTREAM` |

rag's image builds the search index (download + ingest) at build time, so the service starts ready; if rag
can't be reached, the chat replies without construction notices. Each service runs as its own service account
(below); the api's is how it reaches Gemini on Vertex AI without a key. `--max-instances 2` caps how many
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
gcloud builds submit src/model-deploy --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/model:v5  # no forests inside: they are read from the bucket
gcloud builds submit src/rag --region=us-east4 --timeout=30m --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/rag:v1  # downloads + indexes the reports
gcloud builds submit src/api --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/api:v2
gcloud builds submit src/frontend --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/frontend:v2
```

**Deploy**, in order:
```bash
# model: the full command, with the bucket mounts and LIVE_MODEL_DIR, is in src/pipeline/README.md ("The model service reads the model from the bucket")
gcloud run deploy rag --image us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/rag:v1 --region us-east4 --port 8001 --memory 2Gi --max-instances 2 --cpu-boost --allow-unauthenticated --service-account rag-sa@beyond-the-eta.iam.gserviceaccount.com --command=uv --args=run,--locked,python,-m,beyond_eta_rag.serve
gcloud run deploy api --image us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/api:v2 --region us-east4 --port 8000 --max-instances 2 --allow-unauthenticated --service-account api-sa@beyond-the-eta.iam.gserviceaccount.com --set-secrets MBTA_API_KEY=mbta-api-key:latest --set-env-vars GOOGLE_CLOUD_PROJECT=beyond-the-eta,MODEL_URL=https://model-229039346162.us-east4.run.app/predict,RAG_URL=https://rag-229039346162.us-east4.run.app
gcloud run deploy frontend --image us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/frontend:v2 --region us-east4 --max-instances 2 --allow-unauthenticated --service-account frontend-sa@beyond-the-eta.iam.gserviceaccount.com --set-env-vars API_UPSTREAM=https://api-229039346162.us-east4.run.app
```
Our Harvard project does not allow `--no-invoker-iam-check`, so services are made public with
`--allow-unauthenticated`.

**Redeploy after a code change:** build the changed service with a new tag (`v2`, `v3`, …) and run its
`gcloud run deploy` line again with that tag. The service keeps its address and settings. To change only a setting (no rebuild), e.g. point the api at rag:
```bash
RAG=$(gcloud run services describe rag --region us-east4 --format='value(status.url)')
gcloud run services update api --region us-east4 --update-env-vars RAG_URL=$RAG
```

### Deploying the live model
The `model` service loads the live model from the bucket, not from its image: `gs://beyond-the-eta-ml/models/` is
mounted read-only at `/models`, and `LIVE_MODEL_DIR` names the folder to load (e.g. `/models/ff5237b7d195/live_model`).
It also writes every prediction to the bucket's `prediction-logs/` (mounted at `/prediction-logs`), which the monthly
pipeline grades against the real arrivals. The monthly [pipeline](#ml-pipeline-vertex-ai) switches models by changing
`LIVE_MODEL_DIR` (a new revision, no rebuild). The one-time deploy with both mounts is in
[`src/pipeline/README.md`](src/pipeline/README.md#the-model-service-reads-the-model-from-the-bucket); the image only
needs rebuilding when the service's code changes.

- **Switch models by hand:** `gcloud run services update model --region us-east4 --update-env-vars LIVE_MODEL_DIR=/models/<snapshot>/live_model/<run>`
  (each switch the pipeline makes is in `gs://beyond-the-eta-ml/serving-history.jsonl`).
- **Check** which model answers: `curl https://model-229039346162.us-east4.run.app/health` gives `model_version`.
- **MBTA API key** (free at https://api-v3.mbta.com; without one the MBTA allows only 20 requests a minute, with one
  1,000): kept in Secret Manager as `mbta-api-key`, readable only by `api-sa`, and given to the api as an environment
  variable at run time (`--set-secrets MBTA_API_KEY=mbta-api-key:latest`), never in the image or the repo. Without it
  the api still works, at the lower limit:
  ```bash
  printf '%s' '<key>' | gcloud secrets create mbta-api-key --data-file=-
  gcloud secrets add-iam-policy-binding mbta-api-key --role=roles/secretmanager.secretAccessor \
    --member=serviceAccount:api-sa@beyond-the-eta.iam.gserviceaccount.com
  ```
- To go back to the Milestone 2 model without rebuilding:
  `gcloud run services update-traffic model --region us-east4 --to-revisions model-00001-s8t=100`.

The api needs no change: it reads the same fields (`predicted`, `range`) from the same address, and gets the new
ranges at once. Live data is used only for a bus due today within 30 minutes; the api asks about today's schedule
(`service_day()` in `src/api/src/beyond_eta_api/reliability.py`), so a trip leaving soon gets it.

### Use the API directly
```bash
curl https://api-229039346162.us-east4.run.app/health
curl -X POST https://api-229039346162.us-east4.run.app/chat -H "Content-Type: application/json" -d '{"message": "I am leaving SEC for Widener at 8am"}'
curl "https://rag-229039346162.us-east4.run.app/search?q=Construction%20on%20Mount%20Auburn%20Street"   # rag alone: 3 passages
```
**Service accounts (least privilege).** No service runs as the project's default account (which has Editor on the
whole project). Each has its own, with only what its code uses, so a compromised public service can't touch the rest:

| Account | Used by | Access |
| --- | --- | --- |
| `frontend-sa` | frontend | none (it only forwards to the api) |
| `rag-sa` | rag | none (its index is in the image) |
| `api-sa` | api | Gemini (`roles/aiplatform.user`); read the `mbta-api-key` secret |
| `model-sa` | model | `roles/storage.objectUser` on `gs://beyond-the-eta-ml` (read models, write prediction logs) |
| `pipeline-sa` | Vertex pipeline and its monthly schedule | `roles/aiplatform.user`; `roles/storage.objectAdmin` on the bucket; `roles/artifactregistry.reader` on the repository; `roles/run.developer` on the `model` service and `roles/iam.serviceAccountUser` on `model-sa` (to switch models); the custom role `runOperationsGet` on the project, only `run.operations.get` (to wait for the switch to finish: Cloud Run's operations are project-level); read the `wandb-api-key` secret |

Created once by the project Owner (`gcloud iam service-accounts create <name>`, then one `add-iam-policy-binding` per
row). To undo for one service if something breaks, redeploy it with
`--service-account 229039346162-compute@developer.gserviceaccount.com`.

Interactive docs: https://api-229039346162.us-east4.run.app/docs

The deployed api answering a chat request: [`docs/ms3/api_curl.png`](docs/ms3/api_curl.png).

### Monitoring

A Cloud Monitoring uptime check (`frontend health`) calls the frontend's `/health` every
15 minutes from several regions (30 s timeout). nginx forwards it to the api, so it covers both. If it fails, an
alert policy sends an email (currently to Yanyu). Two more alert policies email the same address: **"training pipeline
run failed"** (any monthly run that fails, e.g. the MBTA download failing after 4 tries) and **"live model getting
worse"** (the monthly grading on real buses breaks a rule); see [the pipeline README](src/pipeline/README.md). Each service's requests, response times and errors are under Cloud Run →
service → Metrics, and its logs under Logs, or:
```bash
gcloud run services logs read api --region us-east4 --limit 50
gcloud run services logs read rag --region us-east4 --limit 50
```

### Cost controls

The services are public, so three limits keep an exposed endpoint from running up a large bill:
- **Chat rate limit** (`src/api/src/beyond_eta_api/ratelimit.py`): each api copy answers at most 20 chats a minute
  and 500 a day (Boston time), counting all callers together. Past that, `/chat` answers `429 Too Many Requests`
  before calling Gemini, the MBTA or the model, and the page shows "try again in a minute". `/health` is not
  limited, so the uptime check keeps working. Change the limits without rebuilding:
  `gcloud run services update api --region us-east4 --update-env-vars CHAT_LIMIT_PER_MINUTE=10,CHAT_LIMIT_PER_DAY=300`.
- **At most 2 copies** of each service (`--max-instances 2`), so the worst case is 40 chats a minute and 1,000 a day.
  On Kubernetes the api scales from 2 to 6 copies, and each copy counts on its own, so there the worst case is 120 chats
  a minute and 3,000 a day.
- **Budget alert** on the project's billing account (Billing → Budgets & alerts), set by whoever has billing access.

The limit is shared by all visitors because nginx forwards every visitor's chat from the same address. A limit per
visitor would need nginx to pass the visitor's IP (`X-Forwarded-For`) and a shared counter across copies (e.g.
Redis); that's a next step.

## ML pipeline (Vertex AI)

`src/pipeline/pipeline.py` runs a Vertex AI pipeline **monthly** (8th, 6 AM Boston time, once MBTA has published the
previous month) that keeps the live model current without anyone touching it:
1. **data**: the latest 12 months of MBTA arrivals (e.g. Nov 2025 - Oct 2026) → a cleaned snapshot.
2. **train_live**: trains the four forests on it and scores them and the live model on the same test days. The new model
   may go live only if every forest's 80% range holds 77-83% of test buses and none is more than 0.05 min worse (MAE).
3. **evaluate_live**: grades the live model's logged predictions against the actual arrivals now published (MAE and
   coverage on real buses, per forest).
4. **promote**: if allowed, points the `model` service at the new model folder, checks `/health` and `/predict` answer
   with the new version, and puts the old folder back if not.

Every run's decision, evaluation and outcome are saved in `gs://beyond-the-eta-ml/pipeline-runs/<run>/` and logged to
W&B (key read from Secret Manager at run time). Setup, schedule and costs: [`src/pipeline/README.md`](src/pipeline/README.md).
From the repo root:
```bash
gcloud builds submit src/data --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/data:v4
gcloud builds submit src/model-training --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/model-training:v4
gcloud auth application-default login       # once
uv run src/pipeline/pipeline.py             # one run now
uv run src/pipeline/pipeline.py --schedule  # the monthly schedule
```
First run of the training step locally (Nov 2025 - Oct 2026 data): the model live since Nov 12 has drifted on 2026
buses (MAE 4.59 without live data, and its 80% range holds only 74%), while the retrained one scores 3.98 and 79%
([`src/model-training/README.md`](src/model-training/README.md#run-locally)).

## Data and preprocessing

**Source.** [MBTA Bus Arrival Departure Times 2025](https://www.arcgis.com/sharing/rest/content/items/924df13d845f4907bb6a6c3ed380d57a/data)
from the MBTA open data portal (public, CC0): twelve monthly CSVs, ~400 MB zipped. One row is one bus at
one timepoint stop on one trip, with its scheduled and actual time.

**What `src/data` does** (details in [`src/data/README.md`](src/data/README.md)):
1. Downloads the zip if it isn't on disk and records where and when it came from (`SOURCE.json`).
2. Keeps the routes in the `ROUTES` setting (the pipeline uses 30: 1, 8, 15, 19, 38, 39, 43, 44, 47, 57, 60, 64, 65, 66, 68, 69, 70, 71, 73, 74, 75, 77, 78, 83, 85, 86, 87, 91, 96 and 109), reading each month in chunks to keep memory low.
3. Converts times to Boston time and computes `delay_min` (actual − scheduled), `headway_min` (minutes since
   the previous bus at that stop), hour and day of week.
4. Applies the cleaning rules (listed with their counts in [`src/data/README.md`](src/data/README.md)).

Result: 1,903,095 rows in, 1,830,610 out (2025).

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

**Rolling window (for the monthly pipeline):** with `WINDOW_MONTHS=12` the data container reads the latest 12 months
MBTA has published across years (e.g. Nov 2025 - Oct 2026: snapshot `a0064dacec00`, 1.93 million rows), so each new
month gives a new snapshot ID.

**Clock fix (cleaning version 3):** the raw times are Boston wall-clock time with daylight saving, not the fixed
UTC−5 clock version 2 assumed, which had put every bus from March to early November an hour late in the hour-of-day
features (delays were unaffected). Checked against MBTA's archived timetable for July 2025 (route 1's first bus: 04:37
local, as on the raw clock). January 2026 is published in true UTC and is read as such; every month now has to pass a
first-bus check before it can enter a snapshot. Details: [`src/data/README.md`](src/data/README.md#cleaning-rules).

The container also makes sure the raw files are the right ones before hashing them. If they were downloaded
by the container (they have a `SOURCE.json`), it downloads the year again when:
- the MBTA re-published it since our download (the portal's "modified" time differs from `SOURCE.json`), or
- a finished year has fewer than 12 monthly CSVs (some were deleted).

A raw file edited on disk changes its hash, so it always gives a new snapshot. A snapshot only counts as
existing when both `manifest.json` and `stop_events.parquet` are there. If the portal can't be reached, the
files on disk are used and a warning is logged.

| Container | Data version used |
| --- | --- |
| `data` | the latest 12 months (Nov 2025 - Oct 2026), cleaning version 3, 30 routes: snapshot `42bf66d69fab` |
| `model` | pipeline run `1039674624444465152` (shown on `/health`), trained on snapshot `42bf66d69fab` |
| `rag` | 141 Cambridge construction PDFs (2022–2026), index version `96726ce3a6a9` (shown on `/health`), stored with DVC |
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

**The RAG index is versioned the same way.** Each index built by `src/rag/.../ingest.py` gets a version ID, a
hash of the reports' SHA-256s, the chunk settings, the embedding model and the ingest code, written to
`src/rag/data/chroma/index_manifest.json`. The rag service reports it on `GET /health` and `GET /version`, so
the live index is always identifiable. The reports and the index are stored with DVC in the same remote
(pointers `src/rag/data/raw.dvc` and `src/rag/data/chroma.dvc`); see
[Index versioning](src/rag/README.md#index-versioning).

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

**Experiment log.** [`research/model/logs/training_log.txt`](research/model/logs/training_log.txt) has the settings, the MLP's
loss and validation R² per epoch, and the results above.

**Experiment tracking.** Runs are logged to Weights & Biases (project `beyond-the-eta`). For Milestone 2,
`research/model/baseline.ipynb` logged settings, MLP loss and validation R² per epoch, the results tables and the saved
models. Now the [ML pipeline](#ml-pipeline-vertex-ai)'s training step (`src/model-training/src/train_live.py`) logs each
monthly run: every forest's scores, the live model's on the same days, and the go-live decision. Locally:
`export WANDB_API_KEY=<key>` then `docker compose run --build --rm --no-deps model-training`.

**Reading the results.** The models beat every simple baseline, but modestly: the random forest's MAE is 2.5%
lower than the historical mean's. Most bus delay is not explained by the stop and time alone. The ranges are
close to their target but slightly narrow (77% vs. 80%), possibly because fall delays run higher than the
summer months used to set the offsets. The MLP's validation R² (0.171) is higher than its test R² (0.121)
because its validation rows are a random sample of Jan–Sep, not later months.

### Next iteration: weather, live data, adaptive range (not served yet)

Two more notebooks, sharing their features through `src/model-training/src/features.py`. Both use the split the TA
suggested: 91 random days held out whole for testing (seed 0), so a test bus's own day is never in training.
Results: [`logs/improvements_log.txt`](research/model/logs/improvements_log.txt) and
[`logs/intervals_log.txt`](research/model/logs/intervals_log.txt).

**Split check** (random forest, 4 folds): holding out random days, weeks or months gives the same MAE (4.01, 4.02,
4.06), so random days don't leak through neighbouring days. Holding out Oct–Dec is worse (4.32) because fall runs
later than the rest of the year, not because of leakage.

**Leakage test on the served model** ([`research/model/leakage_test.ipynb`](research/model/leakage_test.ipynb), from
[`temporal_check.py`](research/model/temporal_check.py); full table in [`research/README.md`](research/README.md)):
the four served forests trained on 14 months two more ways. Holding out random whole weeks instead of random days
scores the same (within a few seconds), so nearby days don't leak. Training on 12 months and testing on the next 2,
then comparing on the same buses, the random-day model is only 3 to 8 seconds better: the next months were a little
harder (buses ran later), which is what monthly retraining is for.

**Weather and live data** ([`improvements.ipynb`](research/model/improvements.ipynb)), predicting 15 minutes
before the bus is due:

| Random forest features | MAE (min) | R² |
| --- | --- | --- |
| Base (as served) | 4.058 | 0.164 |
| + hourly weather (Open-Meteo) | 4.075 | 0.169 |
| + live data | 2.854 | 0.537 |
| + weather + live data | 2.856 | 0.537 |

Live data is what a rider's phone would know 15 minutes ahead: how late this bus was at the last stop it passed,
the previous bus at this stop, and the route over the last hour. Every value comes from arrivals before that
moment (checked in code). It cuts the error by 30%; weather adds nothing, because only heavy snow (0.2% of
arrivals) clearly makes buses later, and the temperature pattern is the season. The gain fades with the
horizon: MAE 2.18 at 5 minutes ahead, 3.59 at 30, 3.98 at 60, when few trips have started yet.

**Adaptive 80% range** ([`intervals.ipynb`](research/model/intervals.ipynb)). The served range adds the same
offsets to every prediction, so it covers 85% of buses whose trip has started and 74% of those whose trip
hasn't. A quantile regression forest (100 trees, leaf ≥ 10, 20% of rows per tree; base + live features) reads
the 10th, 50th and 90th percentile of the real delays in each bus's leaves, then a conformal shift set on 54
separate calibration days makes the 80% hold. On the test days:

| | MAE (min) | Covered | Width (min) | Started / not started covered |
| --- | --- | --- | --- | --- |
| Random forest + fixed offsets (served now) | 2.876 | 80.1% | 8.5 | 84.9% / 74.1% |
| MLP + error model | 2.796 | 79.4% | 8.2 | 77.8% / 81.3% |
| **Quantile forest** | **2.725** | **79.7%** | **8.6** | **80.3% / 78.8%** |

Every group stays within 78.8–80.7% (trip status, time of day, weekday/weekend, route), and narrow ranges really
are closer (narrowest fifth: 1.7 min error; widest: 4.6). Each design choice (leaf size, rows per tree, trees,
range level, features, horizon) is checked against the alternatives in the notebook. To serve it, the
model container needs `quantile-forest` and a live MBTA feed for the live features.

### Live model for serving
[`live_model.ipynb`](research/model/live_model.ipynb) builds what `src/model-deploy` serves. A rider can ask at
any time, so there is one quantile forest per horizon, each with the base features plus this trip's live data (how late
the bus is now, how old that reading is, how many timepoints it still has to pass). The previous-bus and route features
are left out because the service keeps no log of the day's arrivals; that costs nothing (MAE 2.722 vs 2.725 at 15 min).
**Live since Dec 14** (on Cloud Run at once; on GKE from its next deploy, which copies Cloud Run's model folder): the model from pipeline run `beyond-eta-training-20261215015308`, the first retrained because
the code changed; its scores are in its `metrics.json` under `gs://beyond-the-eta-ml/models/`. **Before it (30 routes, Dec 2):** retrained by the pipeline (run `1039674624444465152`, snapshot `42bf66d69fab`, Nov
2025 - Oct 2026) and scored on its random held-out test quarter of the days (2.1M arrivals, a 600k sample scored). Its
`metrics.json` is in `gs://beyond-the-eta-ml/models/42bf66d69fab/live_model/1039674624444465152/`:

| Forest | Served for | MAE (min) | Inside 80% range | Width (min) |
| --- | --- | --- | --- | --- |
| 5 min ahead | ≤ 5 min | 2.25 | 79.7% | 7.0 |
| 15 min ahead | 6–15 min | 2.92 | 79.6% | 9.1 |
| 30 min ahead | 16–30 min | 3.50 | 79.4% | 10.8 |
| No live data | > 30 min, another day, no reading | 3.71 | 79.2% | 11.4 |

Against the 4-route model below: about 11 to 12 seconds worse at 5 and 15 min (2.25 vs 2.07, 2.92 vs 2.72), about
the same at 30 min (3.50 vs 3.46) and better without live data (3.71 vs 3.88), with the 80% range still holding. The
test buses differ (26 more routes, many busier), so this is a rough comparison, not a like-for-like one.

**First live model (4 routes: 1, 66, 70, 86; Nov 12 to Dec 2).** Results on the same 91 test days
([`logs/live_model_log.txt`](research/model/logs/live_model_log.txt)):

| Forest | Served for | MAE (min) | Inside 80% range | Width (min) |
| --- | --- | --- | --- | --- |
| 5 min ahead | ≤ 5 min | 2.07 | 79.6% | 6.5 |
| 15 min ahead | 6–15 min | 2.72 | 79.0% | 8.5 |
| 30 min ahead | 16–30 min | 3.46 | 78.6% | 10.8 |
| 60 min ahead | not served | 3.88 | 78.8% | 12.1 |
| No live data | > 30 min, another day, no reading | 3.88 | 78.8% | 12.2 |
| Milestone 2 random forest (served until Nov 12) | | 4.06 | | |

- **Not served: the 60-min forest.** An hour ahead 1.8% of trips have started, so it is no better than no live data.
- **Not chosen: one forest with "minutes ahead" as an input.** Trained on random horizons, it was worse at every horizon
  (2.42 vs 2.07 at 5 min, 2.98 vs 2.72 at 15).
- **Times in between use the next forest up.** Each forest learned what a reading's age means at its own horizon; the
  forest below breaks coverage (5-min forest at 10 min ahead: 55% inside), the one above holds it (15-min forest: 79%).
- **Weather is returned to riders, not used by the model**, with a heavy-snow flag (above 0.5 cm/h buses ran twice as late).

**Model version served.** The live forests (`live_forest_{5,15,30,none}.joblib`), read from the bucket: now the ones from
pipeline run `1039674624444465152` (snapshot `42bf66d69fab`, 30 routes, since Dec 2); from Nov 28 the ones the pipeline trained on Nov 2025 - Oct 2026
(snapshot `a0064dacec00`, run `9009647386099712000`); Nov 12-28 the
first ones, from `live_model.ipynb` on snapshot `ff5237b7d195`. `/health` shows the version served. The Milestone 2 random forest and MLP are no longer served (they
are in git history and `data/models/ff5237b7d195/`); their scores are kept above for comparison.
The api calls `POST /predict` with a route, boarding stop, exit stop and scheduled time, and gets predicted departure and
arrival times with 80% ranges. See [`src/model-deploy/README.md`](src/model-deploy/README.md).

**Training and serving are separate containers**, following the course template: `src/model-training` runs
`train_live.py` (monthly in the pipeline, writing to the bucket; locally with `docker compose run --build --rm --no-deps
model-training`, kept out of `docker compose up` because training takes a while, writing to `data/models/<snapshot>/`),
and `src/model-deploy` serves the folder named by `LIVE_MODEL_DIR`. Both have tests (`uv run pytest`).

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

Deployed as its own Cloud Run service with the index built into the image ([`src/rag/README.md`](src/rag/README.md)).
Each index has a version ID (reports + chunk settings + embedding model + code), shown on `GET /version`, and the
reports and index are stored with DVC ([Data versioning](#data-versioning)).

## App

A single page, `src/frontend/index.html`, served by nginx, talks to the FastAPI backend:

1. The page sends the chat message to `POST /chat`.
2. Gemini reads the message into structured fields: origin, destination (one of 84 named places, or "other" with
   its best guess of the address), any stops on the way, leave time, route.
3. A place not in the list is found with an OpenStreetMap address search (Gemini's corrected "name, town" first,
   then the words as written; if neither is near our buses, the closest listed place, and the reply says so).
4. The api finds the buses that connect the two places (stops within walking distance; two buses with one change
   when no single bus does; `src/api/README.md`) and builds each option: the next scheduled buses from the MBTA V3
   API, the predicted arrival and its range from the model, walking legs, construction notices from RAG, and the
   MBTA's service alerts that touch a proposed bus or the stop where you get on or off.
5. The api combines the legs into a usual and a latest trip time, rates reliability High / Medium / Low, and
   ranks the options.
6. Gemini writes a two-to-three-sentence reply from those numbers only (and the alerts, only when there are any). Times and routes always come from
   the code, never from the LLM.

The page shows the reply, the ranked options on a shared timeline with the assistant's line for each, a map, the
weather (Open-Meteo, from the browser) and the MBTA alerts on the trip. The Coverage screen lists the areas served
and the buses in each.

## Known issues and limitations

- **Rating existing predictions.** The app shows only our own predictions. Next: log the MBTA's live
  predictions and score them against actual arrivals, the project's core goal.
- **Model.** The live model is deployed (since Nov 12; [Deploying the live model](#deploying-the-live-model)).
  It uses live data only for a bus due today within 30 minutes; the api asks about today's schedule, so trips
  leaving soon get it. The monthly pipeline grades it on real buses once the MBTA publishes each month's arrivals.
  Next: record arrivals ourselves from the MBTA's live vehicle positions, to grade it daily and add the previous-bus
  and route features.
- **RAG.** No date filtering, and streets aren't mapped to bus routes yet.
- **Scope.** 30 routes (every bus into Harvard Square and the main Harvard-area corridors), at most one change of
  bus, no subway; full trip options would come from existing planners. Adding routes means rerunning
  `src/api/make_stops_table.py` and the pipeline with the new list.
- **Data freezing.** The manifest detects a changed source, but doesn't keep the old files.
- **Kubernetes.** The chat limit is counted by each api copy, so with up to 6 copies the real limit is up to 6 times
  higher (a shared counter, e.g. Redis, would fix it). A model the pipeline promotes reaches Cloud Run at once and the
  GKE cluster at its next deploy. The cluster costs money while it runs; delete it after grading
  ([`k8s/README.md`](k8s/README.md#notes)).

## Milestone 3 (archive)

What MS3 delivered, kept as submitted on branch `milestone3`; the sections above describe the current system.


### Objectives (MS3)

| # | Requirement | Where | Evidence |
| --- | --- | --- | --- |
| 1a | Experiment tracking (W&B) | [Model](#model-methodology-and-experiments) → Experiment tracking; last cell of `research/model/baseline.ipynb` (moved there after MS3); setup in [`src/model-training/README.md`](src/model-training/README.md#run-locally) | [`docs/ms3/wandb_run.png`](docs/ms3/wandb_run.png) |
| 1b | Serverless training on Vertex AI, one logged and reproducible run | The `train` step of the [ML pipeline](#ml-pipeline-vertex-ai) is a serverless Vertex AI job (8 vCPU, 32 GB) that logs to W&B; the W&B key comes from Secret Manager | Run `beyond-eta-training-20261109200722`: [`docs/ms3/vertexpipeline.png`](docs/ms3/vertexpipeline.png) |
| 1c | Multi-GPU / distributed training (if applicable) | Not applicable: random forests and a small MLP on tabular data train on CPU | n/a |
| 2a | Serverless deployment (Cloud Run) | [Deploy to Google Cloud](#deploy-to-google-cloud-cloud-run): model (`model:v2`, the live model), rag, api and frontend, each a Cloud Run service | Live app: https://frontend-229039346162.us-east4.run.app/app |
| 2b | Publicly accessible | All four services are public (`--allow-unauthenticated`); addresses in [Deploy to Google Cloud](#deploy-to-google-cloud-cloud-run) | [`docs/ms3/api_curl.png`](docs/ms3/api_curl.png) |
| 2c | Deployment configuration and how to redeploy | [Deploy to Google Cloud](#deploy-to-google-cloud-cloud-run): settings table, build, deploy and redeploy commands; [Deploying the live model](#deploying-the-live-model) | These are the commands behind the live services; the model runs `model:v2`, with the rollback to the MS2 revision documented |
| 3 | Automated ML pipeline (preprocessing → training + evaluation) | [ML pipeline (Vertex AI)](#ml-pipeline-vertex-ai), [`src/pipeline/`](src/pipeline/README.md): `data` → `train` (trains, evaluates against the baselines, saves models and `metrics.json`) | [`docs/ms3/vertexpipeline.png`](docs/ms3/vertexpipeline.png) (2/2 steps) |
| 4 | Production monitoring: what is monitored and how to reach logs and dashboards | [Monitoring](#monitoring): Cloud Logging per service, Cloud Run metrics (requests, latency, errors), uptime check on `/health` with an email alert | No screenshot required. Live logs: `gcloud run services logs read api --region us-east4 --limit 50`; dashboards: Cloud Run → service → Metrics / Logs; uptime check `frontend health` in Cloud Monitoring |
| 5a | API exposing the model's predictions | api `POST /chat`, model `POST /predict`, rag `GET /search`: [Use the API directly](#use-the-api-directly) | [`docs/ms3/api_curl.png`](docs/ms3/api_curl.png) |
| 5b | API documentation: endpoints, input/output, example requests | [`src/api/README.md`](src/api/README.md), [`src/model-deploy/README.md`](src/model-deploy/README.md), [Use the API directly](#use-the-api-directly); interactive docs at https://api-229039346162.us-east4.run.app/docs | Live interactive docs (FastAPI, generated from `schemas.py`) at the `/docs` link |
| 5c | API tests (unit / integration) | `src/api/tests/` (63 tests: `/chat`, routes, scoring, Gemini and rag calls, the chat rate limit, with fake outside services), plus `src/model-deploy/tests/` and `src/data/tests/`. Run `uv run pytest` in each folder; model-deploy needs the live forests in `weights/` first ([Run locally](#run-locally-docker-compose)) | `uv run pytest`: api 63 passed, data 25 passed; model-deploy passes once the forests are in `weights/` |

### Deliverables and submission (MS3)

| Requirement | Where |
| --- | --- |
| Code for all components, organized and documented | `src/*`, one README per service ([Repository structure](#repository-structure)) |
| Changes since Milestone 2 highlighted | [Changes since Milestone 2](#changes-since-milestone-2) |
| README: reproduce training runs (experiment tracking + Vertex AI job configuration) | [Model](#model-methodology-and-experiments) → Experiment tracking; [ML pipeline](#ml-pipeline-vertex-ai); [`src/pipeline/README.md`](src/pipeline/README.md) |
| README: deploy the service (Cloud Run configuration + commands) | [Deploy to Google Cloud](#deploy-to-google-cloud-cloud-run) |
| README: run the ML pipeline | [ML pipeline (Vertex AI)](#ml-pipeline-vertex-ai) |
| README: access the API (endpoints + example calls) | [Use the API directly](#use-the-api-directly) |
| Screenshot: training run tracked in W&B | [`docs/ms3/wandb_run.png`](docs/ms3/wandb_run.png) |
| Screenshot: deployed service answering a request (`curl`) | [`docs/ms3/api_curl.png`](docs/ms3/api_curl.png) |
| Slides for the TF presentation | [`docs/ms3/AC215_MS3_slides.pdf`](docs/ms3/AC215_MS3_slides.pdf) |
| Submission | branch `milestone3`; full commit hash on Canvas |


### Changes since Milestone 2

- **Cloud Run:** model, rag, api and frontend each run as a public Cloud Run service, with build, deploy and
  redeploy commands. rag's image builds its search index at build time.
- **Monitoring:** an uptime check on `/health` with email alerts; per-service metrics and logs in Cloud Run.
- **Experiment tracking:** every training run logs to W&B (project `beyond-the-eta`).
- **Vertex AI pipeline:** `src/pipeline/` runs the data and model-training containers as serverless jobs, in order.
  The W&B key is read from Secret Manager at run time, so it never appears in the job definition.
- **Data versioning (from the Milestone 2 feedback):** a changed raw file, an MBTA re-publish, a missing month or a
  change to the cleaning code always gives a new snapshot (the ID now also hashes `clean.py`). The raw MBTA files and
  all snapshots are stored with DVC in `gs://beyond-the-eta-ml/dvc`, so `dvc pull` restores the exact data for any
  commit. The data image was rebuilt with these changes for the pipeline ([Data versioning](#data-versioning)).
- **API:** Gemini through Vertex AI (no API key); model and rag addresses come from settings (`MODEL_URL`,
  `RAG_URL`); late-night trips handled; tests for `/chat`, route building, scoring, Gemini and rag calls.
- **Frontend:** nginx serves the page and forwards `/chat`, so the browser uses one address.
- **Cost controls (from the Nov 12 meeting):** `/chat` is rate-limited (20 a minute and 500 a day per api copy,
  then `429` before any Gemini call), on top of `--max-instances 2` ([Cost controls](#cost-controls)).
- **Model (on Cloud Run since Nov 12; 30 routes since Dec 2):** random held-out test days (checked for leakage), weather and live features, and an adaptive 80% range.
  The live model is four quantile forests (5, 15 and 30 min ahead, and one without live data) that use how late the
  bus is right now (MBTA live API) and return the weather forecast. Average error on the 30 routes 2.25–3.71 min,
  with 79–80% of buses inside the 80% range (the first live model, on 4 routes: 2.07–3.88 vs 4.06 for the Milestone 2
  model). Training: `research/model/live_model.ipynb`, now retrained monthly by the [pipeline](src/pipeline/README.md); serving and tests: `src/model-deploy`; how to
  deploy: [Deploying the live model](#deploying-the-live-model).

## Milestone 2 (archive)

What MS2 delivered, kept short; the sections above describe the current system. Full MS2 README: branch `milestone2`.

| Deliverable | Where |
| --- | --- |
| Containers (Dockerfile, uv `pyproject.toml`, README each) + one-command pipeline | `src/*`; `docker compose up --build` ([Run locally](#run-locally-docker-compose)); `docs/ms2/running_containers.png` |
| End-to-end evidence: logs + sample input → output | Data: `samples/data/`, `samples/data/run_log.txt`. RAG: `research/rag-ms2/`. Model: `research/model/logs/training_log.txt`, `research/model/output/`. API: `samples/api/` |
| Data pipeline + versioning | [Data and preprocessing](#data-and-preprocessing), [Data versioning](#data-versioning) |
| RAG: chunking, vectorization, vector DB, retrieval example | [RAG](#rag-over-construction-reports); example below |
| Baseline model + experiment log | [Model](#model-methodology-and-experiments) |
| Wireframe + minimal working app | `docs/ms2/wireframe.png`; `src/frontend/index.html` |
| Slides | `docs/AC215_MS2_slides.pdf` on branch `milestone2` |

**What the exploration found** (`research/data/explore_month.py`):
- Routes 1 and 66 run almost entirely on headways ("a bus every N minutes"), so we judge them by the wait
  between buses, not the timetable. At Harvard Square on weekdays, the 66's gap is about 9–10 minutes
  typically but 22+ minutes in the worst 10%.
- On schedule-based trips, delay peaks at 5–6 PM (worst 10%: about 12 minutes late over the year).
- About 1.5% of trips have no recorded arrivals at all (about 2% on the 1 and 66).

**Time encoding.** The MBTA re-published the 2025 files on 2026-10-15 with times on a fixed UTC−5 clock (though
labelled "Z"); cleaning version 2 handles this. The first download's snapshot (`76fe45e51097`) can't be
reproduced, which is the case the snapshot hash is built to catch.

**RAG retrieval example** (full log in `research/rag-ms2/last_run.txt`):

| Query | Top results (of 2,870 chunks) |
| --- | --- |
| "Construction on Mount Auburn Street" | 2025, week of May 12, p. 7: ductbank excavation with a sidewalk closure and daily single-lane closure on Mt. Auburn St · 2025, week of July 21, p. 1: full street closure at 221 Mt Auburn St · 2025, week of July 28, p. 1: the same closure, repeated |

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
