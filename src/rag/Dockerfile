FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

ENV RAG_DATA_DIR=/app/data
ENV PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
COPY src ./src

RUN uv sync --locked

# Build the index into the image so Cloud Run starts ready (also caches the embedding model).
# Locally, docker compose mounts ./src/rag/data over /app/data, so local runs keep using your own data.
RUN uv run --locked python -m beyond_eta_rag.download \
 && uv run --locked python -m beyond_eta_rag.ingest

CMD ["uv", "run", "--locked", "beyond-eta-rag"]
