# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# project info and src
COPY pyproject.toml uv.lock ./
COPY src ./src


RUN uv sync --locked

CMD ["uv", "run", "beyond-eta-model"]
