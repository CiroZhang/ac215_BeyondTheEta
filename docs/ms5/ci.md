> Milestone 5 snapshot of [`.github/ci.md`](../../.github/ci.md) (made by `docs/make_ms5_docs.py`).

# Continuous integration

The workflow is [`workflows/ci.yml`](../../.github/workflows/ci.yml). It runs on GitHub's servers (GitHub Actions) for every push
to any branch and every pull request. A newer push to the same branch cancels the run still in progress.

Results: the repo's **Actions** tab, and the checks shown next to each commit and at the bottom of each pull request.

## Jobs and checks

First `Changes` works out which services the push or pull request touched ([`changed_services.py`](../../.github/changed_services.py)):
a file under `src/<service>/` tests and builds only that service, so for example new RAG documents rebuild and test rag
and leave the model service alone. A frontend change also runs the api tests (they include browser tests of the page).
A change to the workflow, `changed_services.py` or `ruff.toml` runs everything; a docs-only change runs lint only; a
new branch (no base to compare with) runs everything. Then lint, and the tests and builds it picked, all in parallel; a
failure in one check does not stop the others.

| Check | Runs | Fails when |
| --- | --- | --- |
| `Changes` | `git diff --name-only <base> <head> \| python3 .github/changed_services.py` | never on its own; it only picks the services |
| `Lint` | `uvx ruff check .` (settings in [`ruff.toml`](../../ruff.toml)); `npm run lint` in `src/frontend` (ESLint on the script in `index.html` and its tests, settings in `eslint.config.mjs`); `npm test` in `src/frontend` (the page's JavaScript unit tests); `docker compose config --quiet`; the tests of `changed_services.py` | any lint error, a frontend unit test fails, `docker-compose.yml` is invalid, or the service picking is wrong |
| `Test (api)`, `Test (data)`, `Test (model-deploy)`, `Test (model-training)`, `Test (rag)` | `uv sync --locked`, then `pytest --cov=<package> --cov-fail-under=70` in `src/<service>` | a test fails, coverage is under 70%, or `uv.lock` is out of date |
| `Integration (running API)` | on every pull request and every push to `main`: builds the frontend, api, model and rag images, starts them with [`tests/integration/docker-compose.yml`](../../tests/integration/docker-compose.yml) (Gemini, MBTA, walking router and address search faked), then `pytest tests/integration` calls them over HTTP | a service doesn't start or answers wrong ([details](integration_tests.md)) |
| `Build (data)`, `Build (model-training)`, `Build (model-deploy)`, `Build (rag)`, `Build (api)`, `Build (frontend)` | `docker build` of `src/<service>`; nothing is pushed | the image does not build |

Each test check's summary page shows the number of tests passed and a coverage table per file. The JUnit results
(`junit.xml`) and coverage report (`coverage.xml`) are attached to the run as artifacts.

## Test strategy

Three levels, each run by `pytest` in its service's folder (and by CI). A list of every test, by service and file, is in
[`docs/testing.md`](testing.md).

| Level | What it checks | Examples |
| --- | --- | --- |
| Unit | one function on small hand-made inputs | the go-live gate and the alert rules (`model-training`), cleaning rules (`data`), the live features and forest choice (`model-deploy`), route scoring (`api`), the page's clock, escaping and route lines (`frontend`, Node's test runner), which services CI runs (`.github`) |
| Integration | a service end to end through its real code, with outside services faked | `/chat` through FastAPI with fake Gemini, MBTA, model and rag (`api`); `/predict` and `/health` with a stand-in model folder (`model-deploy`); a whole `train_live.py` run on a made-up snapshot (`model-training`); the data step from CSV to snapshot (`data`) |
| System | the real page in a real browser (Chrome) talking to the real api, outside services faked | `api/tests/test_system.py`: a question, its routes, map, details, errors, New chat, places |
| Integration, running services | the real containers started together and called over HTTP, the way the browser and the api reach them | [`tests/integration/`](integration_tests.md): a trip question through nginx → api → Gemini (fake), MBTA (fake), model, rag; each service's contract and its errors (`422`, `400`) |

Fakes instead of outside services (Gemini, the MBTA, Open-Meteo, Cloud Storage) keep the tests offline, fast and the
same every run; each service's `tests/conftest.py` sets them up.

### Levels by test file

A level is set per test file, not per suite: every service mixes unit and integration tests, and only the api has a
system test. Every test, with what it checks, is listed in [`docs/testing.md`](testing.md).

| Suite | Unit | Integration | System |
| --- | --- | --- | --- |
| [api](testing.md#srcapitests) | `test_alerts`, `test_chat`, `test_places`, `test_rag`, `test_ratelimit`, `test_reliability` | `test_api` | `test_system` |
| [data](testing.md#srcdatatests) | `test_clean`, `test_ingest`, `test_snapshot` | `test_pipeline` | — |
| [model-deploy](testing.md#srcmodel-deploytests) | `test_predict`, `test_predlog`, `test_live`\* | `test_serve`, `test_live`\* | — |
| [model-training](testing.md#srcmodel-trainingtests) | `test_live_pipeline`\* | `test_live_pipeline`\* | — |
| [rag](testing.md#srcragtests) | `test_download`, `test_ingest` | `test_pipeline`, `test_search` | — |
| [frontend](testing.md#srcfrontendtests) | `page.test.mjs` (Node) | — | the api's `test_system` drives the page in Chrome |
| [integration](testing.md#testsintegration) | — | `test_exposed_api` (running containers) | — |
| `.github` | `test_changed_services` | — | — |

\* The file has tests at both levels.

## Test suites

All tests run offline: outside services are replaced by fakes, so CI needs no Google Cloud access or secrets.

| Service | Package | Tests | Fakes |
| --- | --- | --- | --- |
| api | `beyond_eta_api` | 163 | Gemini, MBTA, the model, rag and the walking router (`tests/conftest.py`); 16 of them drive the page in Chrome, with the weather and MBTA alerts faked too |
| data | `beyond_eta_data` | 38 | the MBTA download, using small sample CSVs |
| model-deploy | `beyond_eta_model` | 37 | MBTA live data and weather (including failures and the pause after repeated failures); a stand-in model folder (`tests/fixtures/model/` + small forests) when a real one (~360 MB, in Cloud Storage) isn't in `weights/` |
| model-training | `src` (the pipeline's scripts) | 12 | a small made-up snapshot, for the gate, calibration, grading, the alert rules, lookups, the weekday encoding and a full `train_live.py` run |
| rag | `beyond_eta_rag` | 28 | the city website; a small offline embedding in place of Chroma's ~80 MB model; PDFs generated in the test |
| frontend | the script in `index.html` | 11 | the browser objects the script touches at start-up (DOM, storage, timers, Leaflet), by a do-nothing stand-in (`tests/load_page.mjs`) |

Tools: [pytest](https://docs.pytest.org/) and [pytest-cov](https://pytest-cov.readthedocs.io/) (dev dependencies in
each service's `pyproject.toml`), [ruff](https://docs.astral.sh/ruff/), [ESLint](https://eslint.org/).

## Coverage (at least 70%)

Every test check fails under 70% line coverage of its service's package (`--cov-fail-under=70`), and its summary page
shows the coverage per file. Measured on Linux as in CI (Dec 13):

| Service | Coverage | Lowest file |
| --- | --- | --- |
| api | 99% | `__init__.py` (the `main()` entry point) |
| data | 93% | `ingest.py` 87% |
| model-deploy | 93% | `live.py` 85% |
| model-training | 78% | `evaluate_live.py` 58% |
| rag | 94% | `query.py` 90% |

### What is not unit tested, and why

| Code | Not covered | Why, and what checks it instead |
| --- | --- | --- |
| `src/pipeline/pipeline.py` | the whole file (no tests, not in the test matrix) | It defines and submits the Vertex AI pipeline; each step only runs on Vertex AI with the bucket mounted. The code each step runs (`data`, `train_live`, `evaluate_live`) is tested in its own service; `promote`'s checks are documented in [`src/pipeline/README.md`](ml_pipeline.md) and every run's outcome is recorded in `pipeline-runs/<run>/`. |
| `src/frontend` (the page's JavaScript) | no coverage measured (it is one inline script with no build step); unit tests cover its logic, not its drawing | 11 unit tests (`src/frontend/tests/page.test.mjs`, `npm test`) run the page's real script in Node: clock times, Boston time with daylight saving, HTML escaping, route signs and lines, the weather line, the moving dots. Drawing the results, the map, clicks and errors are covered by the api's 16 Playwright browser tests (`src/api/tests/test_system.py`), which drive the real page in Chrome against the real api; ESLint checks the whole script; the integration tests load it through nginx. |
| `research/` notebooks | not tested | exploratory; what they found is built into `src/model-training` and tested there. |
| each service's `main()` / `__main__` (`beyond_eta_api`, `beyond_eta_model`, `beyond_eta_rag.serve`) | the lines that start the server | they only start uvicorn; the integration tests start every container and call it over HTTP ([`tests/integration/`](../../tests/integration)). |
| `model-training`: `evaluate_live.main()`, `train_live.main()` (the W&B upload, lines 153-158 and 230-237), `features.add_weather()`, `features.today_so_far()` | wiring for a Vertex AI run: reading the bucket, W&B, the weather file | the functions they call (matching, grading, the alert rules, the gate, calibration) are tested; each monthly run's `decision.json` and `live_eval.json` are its record. |
| `model-deploy`: `live.find_trip()`, `live.trip_state()`, `live.weather_at()` (parts) | live MBTA and Open-Meteo answers | the failure paths and the pause after repeated failures are tested with fakes; a live answer can't be made the same every run. `GET /health` shows each source's status in production. |
| `data`: `ingest.retrying()`, `ingest._download()` | the real MBTA portal download and its retries | the download decision (`_redownload_reason`) and cleaning are tested with sample CSVs. |
| `rag`: `download.main()`, `query.main()`, `serve.main()` | command-line entry points | the functions behind them are tested; the integration tests run the real rag container. |

## Run the checks locally

```bash
# lint, from the repo root
uvx ruff check .               # add --fix to sort imports and fix other safe issues
cd src/frontend && npm ci && npm run lint && npm test   # ESLint, then the page's unit tests

# tests, in one service folder
cd src/<service>
uv sync
uv run pytest --cov=<package> --cov-report=term-missing --cov-fail-under=70

# build one image
docker build src/<service>     # rag: docker build --build-arg BUILD_INDEX=0 src/rag
```

## Common failures

| Message | Fix |
| --- | --- |
| ruff `I001 Import block is un-sorted` | `uvx ruff check --fix .` |
| `The lockfile at uv.lock needs to be updated` | run `uv lock` in that service folder and commit `uv.lock` |
| `npm ci` says `package-lock.json` is out of sync | run `npm install` in `src/frontend` and commit `package-lock.json` |
| `Coverage failure: total of N is less than fail-under=70` | add tests for the new code |

## Adding a service

Add a line to the `test` matrix in `ci.yml` (`service` folder and Python `package` name) once the service has a
`tests/` folder and `pytest-cov` in its dev dependencies, and add the folder to the `build` matrix.
