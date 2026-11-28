FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

ENV RAG_DATA_DIR=/app/data
ENV PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
COPY src ./src

RUN uv sync --locked

# Build the index into the image so Cloud Run starts ready (also caches the embedding model).
# Locally, docker compose mounts ./src/rag/data over /app/data, so local runs keep using your own data.
# CI builds with BUILD_INDEX=0 to check the image without downloading every report.
ARG BUILD_INDEX=1
RUN if [ "$BUILD_INDEX" = "1" ]; then \
      uv run --locked python -m beyond_eta_rag.download \
   && uv run --locked python -m beyond_eta_rag.ingest; \
    fi

CMD ["uv", "run", "--locked", "beyond-eta-rag"]
