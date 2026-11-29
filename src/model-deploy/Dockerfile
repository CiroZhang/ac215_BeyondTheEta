# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first (cached), then the code and the small files in weights/ (stop details, ride times, Milestone 2
# models); the live model is not in the image: it is read from LIVE_MODEL_DIR (the bucket on Cloud Run)
# --no-dev: leave out test-only tools like pytest
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
COPY weights ./weights
RUN uv sync --locked --no-dev

# model API: POST /predict, GET /health
EXPOSE 8001
CMD ["uv", "run", "--no-dev", "beyond-eta-model"]
