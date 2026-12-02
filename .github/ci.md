# Continuous integration

The workflow is [`workflows/ci.yml`](workflows/ci.yml). It runs on GitHub's servers (GitHub Actions) for every push
to any branch and every pull request. A newer push to the same branch cancels the run still in progress.

Results: the repo's **Actions** tab, and the checks shown next to each commit and at the bottom of each pull request.

## Jobs and checks

Three jobs, 11 checks, all in parallel. A failure in one check does not stop the others.

| Check | Runs | Fails when |
| --- | --- | --- |
| `Lint` | `uvx ruff check .` (settings in [`ruff.toml`](../ruff.toml)); `npm run lint` in `src/frontend` (ESLint on the script in `index.html`, settings in `eslint.config.mjs`); `docker compose config --quiet` | any lint error, or `docker-compose.yml` is invalid |
| `Test (api)`, `Test (data)`, `Test (model-deploy)`, `Test (model-training)`, `Test (rag)` | `uv sync --locked`, then `pytest --cov=<package> --cov-fail-under=50` in `src/<service>` | a test fails, coverage is under 50%, or `uv.lock` is out of date |
| `Build (data)`, `Build (model-training)`, `Build (model-deploy)`, `Build (rag)`, `Build (api)`, `Build (frontend)` | `docker build` of `src/<service>`; nothing is pushed | the image does not build |

Each test check's summary page shows the number of tests passed and a coverage table per file. The JUnit results
(`junit.xml`) and coverage report (`coverage.xml`) are attached to the run as artifacts.

## Test suites

All tests run offline: outside services are replaced by fakes, so CI needs no Google Cloud access or secrets.

| Service | Package | Tests | Fakes |
| --- | --- | --- | --- |
| api | `beyond_eta_api` | 148 | Gemini, MBTA, the model, rag and the walking router (`tests/conftest.py`); 16 of them drive the page in Chrome, with the weather and MBTA alerts faked too |
| data | `beyond_eta_data` | 32 | the MBTA download, using small sample CSVs |
| model-deploy | `beyond_eta_model` | 37 | MBTA live data and weather (including failures and the pause after repeated failures); a stand-in model folder (`tests/fixtures/model/` + small forests) when a real one (~360 MB, in Cloud Storage) isn't in `weights/` |
| model-training | `src` (the pipeline's scripts) | 6 | a small made-up snapshot, for the gate, calibration, grading, lookups and a full `train_live.py` run |
| rag | `beyond_eta_rag` | 18 | the city website; a small offline embedding in place of Chroma's ~80 MB model; PDFs generated in the test |

Tools: [pytest](https://docs.pytest.org/) and [pytest-cov](https://pytest-cov.readthedocs.io/) (dev dependencies in
each service's `pyproject.toml`), [ruff](https://docs.astral.sh/ruff/), [ESLint](https://eslint.org/).

## Run the checks locally

```bash
# lint, from the repo root
uvx ruff check .               # add --fix to sort imports and fix other safe issues
cd src/frontend && npm ci && npm run lint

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

## Adding a service

Add a line to the `test` matrix in `ci.yml` (`service` folder and Python `package` name) once the service has a
`tests/` folder and `pytest-cov` in its dev dependencies, and add the folder to the `build` matrix.
