# AC215 Project

## Beyond the ETA

## Repository structure
```
src/
├── data/    # data ingestion & preprocessing
├── model/     # model training + prediction API (POST /predict, port 8001)
├── rag/       # construction-report search (GET /search, port 8001)
├── api/       # backend service (FastAPI): /health, /chat
└── frontend/  # web app (nginx): index.html, which talks to the api
docker-compose.yml   # runs the full pipeline
```
Each Python service has its own `Dockerfile`, `pyproject.toml`, and `uv.lock`. The frontend is static HTML served by nginx.

## Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (includes Docker Compose)
- [uv](https://docs.astral.sh/uv/) (only needed for local development)

## Build & run
From the repo root, build all images and run the pipeline (`data` → `model` + `rag` → `api`):
```bash
docker compose up --build
```


Stop and remove containers:
```bash
docker compose down
```

To build/run a single service, see its README.

## Run the app
For Gemini replies, first copy `.env.example` to `.env` and paste a free Gemini key into it (see `src/api/README.md`). Without it the chat says it can't reach Gemini.

To try the app without running the data pipeline first (the model ships with its trained weights):
```bash
docker compose up --build --no-deps model rag api frontend
```
The first run of `rag` downloads and indexes the construction reports, which takes a few minutes.
Then open http://localhost:8080 and ask about a trip. The page sends your message to the api (`POST http://localhost:8000/chat`) and draws the reply, arrival timeline, and map from the response. The api's interactive docs are at http://localhost:8000/docs.

## Local development
Dependencies are managed per service with uv (data, rag and api; see `src/model/README.md` for the model):
```bash
cd src/<service>
uv sync
uv run beyond-eta-<service>
```
