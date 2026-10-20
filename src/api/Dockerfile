# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first, so code edits don't reinstall them
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project

# then the code
COPY src ./src
RUN uv sync --locked

EXPOSE 8000

CMD ["uv", "run", "beyond-eta-api"]
