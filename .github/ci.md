# Continuous integration

The workflow is [`workflows/ci.yml`](workflows/ci.yml). It runs on GitHub's servers (GitHub Actions) for every push
to any branch and every pull request. A newer push to the same branch cancels the run still in progress.

Results: the repo's **Actions** tab, and the checks shown next to each commit and at the bottom of each pull request.

## CI in one minute (what to say when asked)

1. **When:** every push and every pull request, on GitHub's servers.
2. **Changes** looks at which files changed and picks the services to check, so a change to rag doesn't rebuild the
   model. A change to the workflow itself checks everything.
3. **Lint** always runs: ruff on the Python, ESLint and the unit tests (`npm test`) on the page's JavaScript, and a
   check that `docker-compose.yml` is valid.
4. **Test (service)**: pytest for each changed service, unit, integration and system (Chrome) tests, with outside
   services faked so it needs no secrets. It fails under 50% coverage.
5. **Build (service)**: `docker build` of each changed image, to catch a broken Dockerfile before it is merged.
6. **Deploy** ([`workflows/deploy.yml`](workflows/deploy.yml)): only after CI passes on `main`. It pushes the changed
   images and runs `kubectl apply` on the GKE cluster, rolling a service back if it doesn't come up healthy
   ([Deploy on merge](#deploy-on-merge)).

## Jobs and checks

First `Changes` works out which services the push or pull request touched ([`changed_services.py`](changed_services.py)):
a file under `src/<service>/` tests and builds only that service, so for example new RAG documents rebuild and test rag
and leave the model service alone. A frontend change also runs the api tests (they include browser tests of the page).
A change to the workflow, `changed_services.py` or `ruff.toml` runs everything; a docs-only change runs lint only; a
new branch (no base to compare with) runs everything. Then lint, and the tests and builds it picked, all in parallel; a
failure in one check does not stop the others.

| Check | Runs | Fails when |
| --- | --- | --- |
| `Changes` | `git diff --name-only <base> <head> \| python3 .github/changed_services.py` | never on its own; it only picks the services |
| `Lint` | `uvx ruff check .` (settings in [`ruff.toml`](../ruff.toml)); `npm run lint` and `npm test` in `src/frontend` (ESLint on `index.html`, `helpers.js` and the tests, settings in `eslint.config.mjs`; the page's helper functions tested with Node's test runner); `docker compose config --quiet`; the tests of `changed_services.py` | any lint error, a frontend test fails, `docker-compose.yml` is invalid, or the service picking is wrong |
| `Test (api)`, `Test (data)`, `Test (model-deploy)`, `Test (model-training)`, `Test (rag)` | `uv sync --locked`, then `pytest --cov=<package> --cov-fail-under=50` in `src/<service>` | a test fails, coverage is under 50%, or `uv.lock` is out of date |
| `Build (data)`, `Build (model-training)`, `Build (model-deploy)`, `Build (rag)`, `Build (api)`, `Build (frontend)` | `docker build` of `src/<service>`; nothing is pushed | the image does not build |

Each test check's summary page shows the number of tests passed and a coverage table per file. The JUnit results
(`junit.xml`) and coverage report (`coverage.xml`) are attached to the run as artifacts.

## Test strategy

Three levels, each run by `pytest` in its service's folder (and by CI). A list of every test, by service and file, is in
[`docs/testing.md`](../docs/testing.md).

| Level | What it checks | Examples |
| --- | --- | --- |
| Unit | one function on small hand-made inputs | the go-live gate and the alert rules (`model-training`), cleaning rules (`data`), the live features and forest choice (`model-deploy`), route scoring (`api`), which services CI runs (`.github`) |
| Integration | a service end to end through its real code, with outside services faked | `/chat` through FastAPI with fake Gemini, MBTA, model and rag (`api`); `/predict` and `/health` with a stand-in model folder (`model-deploy`); a whole `train_live.py` run on a made-up snapshot (`model-training`); the data step from CSV to snapshot (`data`) |
| System | the real page in a real browser (Chrome) talking to the real api, outside services faked | `api/tests/test_system.py`: a question, its routes, map, details, errors, New chat, places |

Fakes instead of outside services (Gemini, the MBTA, Open-Meteo, Cloud Storage) keep the tests offline, fast and the
same every run; each service's `tests/conftest.py` sets them up.

## Test suites

All tests run offline: outside services are replaced by fakes, so CI needs no Google Cloud access or secrets.

| Service | Package | Tests | Fakes |
| --- | --- | --- | --- |
| api | `beyond_eta_api` | 168 | Gemini, MBTA, the model, rag and the walking router (`tests/conftest.py`); 16 of them drive the page in Chrome, with the weather and MBTA alerts faked too |
| data | `beyond_eta_data` | 38 | the MBTA download, using small sample CSVs |
| model-deploy | `beyond_eta_model` | 38 | MBTA live data and weather (including failures and the pause after repeated failures); a stand-in model folder (`tests/fixtures/model/` + small forests) when a real one (~360 MB, in Cloud Storage) isn't in `weights/` |
| model-training | `src` (the pipeline's scripts) | 12 | a small made-up snapshot, for the gate, calibration, grading, the alert rules, lookups, the weekday encoding and a full `train_live.py` run |
| rag | `beyond_eta_rag` | 28 | the city website; a small offline embedding in place of Chroma's ~80 MB model; PDFs generated in the test |
| frontend (JavaScript) | `helpers.js` | 10 | nothing: the page's pure helpers (times, text escaping, Boston time, route sentences, where a dot is on the map) |

Tools: [pytest](https://docs.pytest.org/) and [pytest-cov](https://pytest-cov.readthedocs.io/) (dev dependencies in
each service's `pyproject.toml`), [ruff](https://docs.astral.sh/ruff/), [ESLint](https://eslint.org/), Node's built-in test runner (`node --test`) for the JavaScript.

The rest of the page's script (drawing the map, the chat, buttons) is covered by the api's system tests, which drive
the real page in Chrome (`src/api/tests/test_system.py`).

## Run the checks locally

```bash
# lint, from the repo root
uvx ruff check .               # add --fix to sort imports and fix other safe issues
cd src/frontend && npm ci && npm run lint && npm test

# tests, in one service folder
cd src/<service>
uv sync
uv run pytest --cov=<package> --cov-report=term-missing --cov-fail-under=50

# build one image
docker build src/<service>     # rag: docker build --build-arg BUILD_INDEX=0 src/rag
```

## Common failures

| Message | Fix |
| --- | --- |
| ruff `I001 Import block is un-sorted` | `uvx ruff check --fix .` |
| `The lockfile at uv.lock needs to be updated` | run `uv lock` in that service folder and commit `uv.lock` |
| `npm ci` says `package-lock.json` is out of sync | run `npm install` in `src/frontend` and commit `package-lock.json` |
| `Coverage failure: total of N is less than fail-under=50` | add tests for the new code |

## Deploy on merge

[`workflows/deploy.yml`](workflows/deploy.yml) starts when CI passes on `main` (or by hand: `gh workflow run Deploy`).
It logs in to Google with Workload Identity Federation (no key stored in GitHub), builds and pushes only the images
whose `src/<service>/` changed (an image's tag is the last commit that changed its folder), runs `kubectl apply -k k8s/`
and waits for every service to be healthy, rolling one back with `kubectl rollout undo` if it isn't. Details and the
scaling demo: [`k8s/README.md`](../k8s/README.md).

## Adding a service

Add a line to the `test` matrix in `ci.yml` (`service` folder and Python `package` name) once the service has a
`tests/` folder and `pytest-cov` in its dev dependencies, and add the folder to the `build` matrix.
