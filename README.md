# AC215 Project

## Beyond the ETA

## Repository structure
```
src/
├── data/    # data ingestion & preprocessing
├── model/   # model training
├── rag/     # RAG skeleton
└── api/     # backend service
docker-compose.yml   # runs the full pipeline
```
Each service has its own `Dockerfile`, `pyproject.toml`, and `uv.lock`.

## Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (includes Docker Compose)
- [uv](https://docs.astral.sh/uv/) (only needed for local development)

## Build & run
From the repo root, build all images and run the pipeline (`data` → `model` + `rag` → `api`):
```bash
docker compose up --build
```
After data exits successfully, model and RAG run independently. The API starts
after both exit successfully. RAG currently prints a placeholder message only.

Stop and remove containers:
```bash
docker compose down
```

To build/run a single service, see its README.

## Local development
Dependencies are managed per service with uv:
```bash
cd src/<service>
uv sync
uv run beyond-eta-<service>
```
