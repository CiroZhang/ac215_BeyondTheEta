# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# project info and src
COPY pyproject.toml uv.lock ./
COPY src ./src


# --no-dev: leave out test-only tools like pytest
RUN uv sync --locked --no-dev

CMD ["uv", "run", "--no-dev", "beyond-eta-data"]
