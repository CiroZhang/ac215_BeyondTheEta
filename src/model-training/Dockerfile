# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first (cached), then the pipeline's scripts
# --no-dev: leave out jupyter and pytest
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
# copied flat into /app, where the pipeline runs `python train_live.py` / `python evaluate_live.py`
COPY src/features.py src/lookups.py src/train_live.py src/evaluate_live.py ./

# The Vertex AI pipeline runs train_live.py and evaluate_live.py with its own arguments (bucket paths). By default
# (docker compose run model-training) it trains on the local data: reads /data/processed/<LATEST>, writes the new
# model folder to /data/models/<snapshot>/live_model/local/ and the decision to /data/pipeline-runs/local/.
CMD ["uv", "run", "--no-dev", "python", "train_live.py", "--data-dir", "/data", "--models-root", "/data/models", \
     "--run-dir", "/data/pipeline-runs/local", "--run-id", "local"]
