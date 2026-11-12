# /// script
# requires-python = ">=3.12"
# dependencies = ["kfp>=2.14", "google-cloud-aiplatform>=1.110"]
# ///
"""Vertex AI pipeline: runs our data and model-training containers in order. Run: uv run src/pipeline/pipeline.py"""

import os
import tempfile

from google.cloud import aiplatform
from kfp import compiler, dsl

IMAGES = "us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta"
DATA_DIR = "/gcs/beyond-the-eta-ml/data"  # the bucket, which Vertex AI mounts like a local folder
WANDB_SECRET = "projects/beyond-the-eta/secrets/wandb-api-key/versions/latest"  # W&B key in Secret Manager


# 1. MBTA CSVs -> cleaned snapshot in the bucket (skipped if it already exists)
@dsl.container_component
def data():
    return dsl.ContainerSpec(image=f"{IMAGES}/data:v1", command=["uv", "run", "--no-dev", "beyond-eta-data"])


# 2. runs the training notebook (models, metrics, W&B run); the executed notebook is saved to the bucket
@dsl.container_component
def train():
    return dsl.ContainerSpec(image=f"{IMAGES}/model-training:v1", command=[
        "uv", "run", "--no-dev", "jupyter", "nbconvert", "--to", "notebook", "--execute",
        "--ExecutePreprocessor.timeout=-1", "--output-dir", f"{DATA_DIR}/models", "baseline.ipynb"])


@dsl.pipeline(name="beyond-eta-training")
def pipeline():
    snapshot = data().set_env_variable("DATA_DIR", DATA_DIR)
    (train().after(snapshot)
     .set_env_variable("DATA_DIR", DATA_DIR)
     .set_env_variable("WANDB_SECRET", WANDB_SECRET)  # only the secret's name: the job definition never holds the key
     .set_cpu_limit("8").set_memory_limit("32G"))


if __name__ == "__main__":
    spec = os.path.join(tempfile.gettempdir(), "beyond-eta-pipeline.json")  # compiled job definition (no secrets in it)
    compiler.Compiler().compile(pipeline, spec)
    aiplatform.init(project="beyond-the-eta", location="us-central1")
    aiplatform.PipelineJob(display_name="beyond-eta-training", template_path=spec,
                           pipeline_root="gs://beyond-the-eta-ml/pipeline-root",
                           enable_caching=False).submit()  # no caching: rerun the steps every time
