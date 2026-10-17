# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first (cached), then the API code and saved weights
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY predict.py serve.py ./
COPY weights ./weights

# model API: POST /predict, GET /health
EXPOSE 8001
CMD ["uv", "run", "--no-dev", "uvicorn", "serve:app", "--host", "0.0.0.0", "--port", "8001"]
