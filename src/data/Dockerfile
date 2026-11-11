# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first (cached), then the code, so a code change doesn't reinstall them
# --no-dev: leave out test-only tools like pytest
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev

CMD ["uv", "run", "--no-dev", "beyond-eta-data"]
