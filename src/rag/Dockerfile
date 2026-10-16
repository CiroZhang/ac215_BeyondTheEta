FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

ENV RAG_DATA_DIR=/app/data
ENV PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
COPY src ./src

RUN uv sync --locked

CMD ["uv", "run", "--locked", "beyond-eta-rag"]
