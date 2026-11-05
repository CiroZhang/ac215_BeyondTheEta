# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first, so code edits don't reinstall them
# --no-dev: leave out test-only tools like pytest
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# then the code
COPY src ./src
RUN uv sync --locked --no-dev

EXPOSE 8000

CMD ["uv", "run", "--no-dev", "beyond-eta-api"]
