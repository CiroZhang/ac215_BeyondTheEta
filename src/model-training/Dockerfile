# base image
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# dependencies first (cached), then the notebook
# --no-dev: leave out jupyter lab, which is only for editing the notebook
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY baseline.ipynb ./

# runs the notebook top to bottom: reads /data/processed/<LATEST>, writes /data/models/<snapshot>/
# the executed copy (with outputs) also goes to /data/models
CMD ["uv", "run", "--no-dev", "jupyter", "nbconvert", "--to", "notebook", "--execute", \
     "--ExecutePreprocessor.timeout=-1", "--output-dir", "/data/models", "baseline.ipynb"]
