# Pipeline (MS3)

A Vertex AI pipeline that runs two of our existing containers as serverless jobs, in order:

1. **data**: downloads and cleans the MBTA files into a snapshot (skipped if it already exists).
2. **model-training**: runs `baseline.ipynb`: trains, evaluates against the baselines, saves the models and logs the
   run to W&B.

The steps share files through the bucket `gs://beyond-the-eta-ml`, which Vertex AI mounts at `/gcs/beyond-the-eta-ml/`.
There is no pipeline container: `pipeline.py` runs on your laptop and submits the job.

## One-time setup
```bash
gcloud services enable aiplatform.googleapis.com
gcloud storage buckets create gs://beyond-the-eta-ml --location=us-central1
```

## Run (from the repo root)
Rebuild an image whenever its code changes:
```bash
gcloud builds submit src/data --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/data:v1
gcloud builds submit src/model-training --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/model-training:v1
```
Then submit:
```bash
gcloud auth application-default login   # once
export WANDB_API_KEY=<key>              # optional; without it the run isn't tracked
uv run src/pipeline/pipeline.py         # prints a link to the run
```

**Results:** the run graph and step logs are in Vertex AI → Pipelines. The snapshot, models, `metrics.json` and the
executed notebook are in `gs://beyond-the-eta-ml/data/`. The training run is in the W&B project `beyond-the-eta`.
The first run downloads the MBTA data, so it takes longer.
