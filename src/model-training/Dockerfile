# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first (cached), then the notebook and the pipeline's scripts
# --no-dev: leave out jupyter lab, which is only for editing the notebook
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY baseline.ipynb features.py train_live.py evaluate_live.py ./

# The Vertex AI pipeline runs train_live.py and evaluate_live.py (its own commands); by default the image runs
# the baseline notebook top to bottom: reads /data/processed/<LATEST>, writes /data/models/<snapshot>/
# the executed copy (with outputs) also goes to /data/models
CMD ["uv", "run", "--no-dev", "jupyter", "nbconvert", "--to", "notebook", "--execute", \
     "--ExecutePreprocessor.timeout=-1", "--output-dir", "/data/models", "baseline.ipynb"]
