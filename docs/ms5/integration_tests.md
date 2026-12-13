> Milestone 5 snapshot of [`tests/integration/README.md`](../../tests/integration/README.md) (made by `docs/make_ms5_docs.py`).

# Integration tests

Tests against the **running** services over HTTP: the real frontend (nginx), api, model and rag images, started
together with Docker Compose, with the outside services faked. CI runs them on every pull request and every push to
`main` (the `Integration (running API)` job in [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)).

| Piece | What runs | Why |
| --- | --- | --- |
| frontend, api, model, rag | the images built from `src/*` | the code that is deployed |
| model's folder | stand-in forests from [`make_model.py`](../../tests/integration/make_model.py) (the same builder as model-deploy's own tests) | the real model (~360 MB) is in Cloud Storage, which CI can't reach |
| rag's index | one report from [`make_reports.py`](../../tests/integration/make_reports.py), indexed by the real `ingest.py` and embedding model | downloading every real report takes too long |
| Gemini, MBTA, walking router, address search | [`fakes.py`](../../tests/integration/fakes.py), one small server | no Google Cloud credentials in CI; the same answers every run |

The api reaches the fakes through settings only (`MBTA_URL`, `GEMINI_BASE_URL`, `WALK_ROUTER_URL`, `GEOCODER_URL`);
unset, as in production, it calls the real services.

## What is checked ([`test_exposed_api.py`](../../tests/integration/test_exposed_api.py))

- **frontend:** serves the page; forwards `/health`, `/warm` and `/chat` to the api.
- **api:** publishes its contract (`/openapi.json`); a trip question goes through every service (Gemini reads it, the
  MBTA timetable, the model's predicted range and rating, rag's construction notice, MBTA alerts, Gemini writes the
  reply); small talk gets a reply and no trip; bad requests get `422`.
- **model:** `/health` names the model served; `/predict` gives an arrival inside its range; an unknown stop gets `400`.
- **rag:** `/search` finds the report; `/version` names the index; an empty question gets `422`.

## Run locally

From the repo root (Docker running):

```bash
(cd src/model-deploy && uv run --locked --no-dev python ../../tests/integration/make_model.py ../../tests/integration/model)
docker compose -f tests/integration/docker-compose.yml up --build --detach --wait
uvx pytest@9.1.1 tests/integration -v
docker compose -f tests/integration/docker-compose.yml down
```

The first `up` takes a few minutes (image builds, and rag downloads its ~80 MB embedding model). If a test fails,
`docker compose -f tests/integration/docker-compose.yml logs api` (or `model`, `rag`, `fakes`) shows what happened.
