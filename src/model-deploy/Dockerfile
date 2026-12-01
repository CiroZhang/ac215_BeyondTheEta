# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first (cached), then the code. No model files: the forests and their lookup tables are read from
# LIVE_MODEL_DIR (the bucket on Cloud Run), so a new model never needs a rebuild
# --no-dev: leave out test-only tools like pytest
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev

# model API: POST /predict, GET /health
EXPOSE 8001
CMD ["uv", "run", "--no-dev", "beyond-eta-model"]
