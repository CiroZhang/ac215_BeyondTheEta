> Milestone 5 snapshot of [`.github/cd.md`](../../.github/cd.md) (made by `docs/make_ms5_docs.py`).

# Continuous deployment and retraining

Two workflows run after [CI](ci.md) passes on `main`, that is, after a pull request is merged:

```
pull request ──> CI: lint, unit tests (≥70% coverage), builds, integration tests on the running API
                  │ merged, and CI green on main
                  ├──> Deploy  (deploy.yml):  build the changed images ─> push to Artifact Registry ─> kubectl apply on GKE
                  └──> Retrain (retrain.yml): data / training / pipeline code changed ─> build their images ─> Vertex AI run
```

## Deploy ([`workflows/deploy.yml`](../../.github/workflows/deploy.yml))

Deploys to the GKE cluster `beyond-eta`: builds only the services whose code changed, applies `k8s/`, waits for every
service to pass `/health` and rolls back one that doesn't. How it works, the cluster and the scaling demo:
[`k8s/README.md`](kubernetes.md); one-time setup: [`k8s/setup.sh`](../../k8s/setup.sh) (already done).

## Retrain ([`workflows/retrain.yml`](../../.github/workflows/retrain.yml))

When a merge changes `src/data/`, `src/model-training/` or `src/pipeline/`, it builds the data and model-training
images from that commit (`data:<commit>`, `model-training:<commit>`) and submits one run of the Vertex AI pipeline
with them (`DATA_IMAGE` and `TRAINING_IMAGE` in [`src/pipeline/pipeline.py`](../../src/pipeline/pipeline.py)). The run
trains on the latest data, grades the live model, and goes live only through the pipeline's gate (every forest's 80%
range holds 77-83% of test buses and none is more than 0.05 min worse; [`src/pipeline/README.md`](ml_pipeline.md)).
New data is covered by the pipeline's monthly schedule (8th of each month). Start it by hand: Actions → Retrain → Run
workflow.

It signs in as the same account as Deploy (`github-deployer`, from `k8s/setup.sh`), which also needs to submit pipeline
runs as `pipeline-sa` and write the pipeline's files to the bucket. Once, by the project Owner:

```bash
SA=github-deployer@beyond-the-eta.iam.gserviceaccount.com
gcloud projects add-iam-policy-binding beyond-the-eta --member serviceAccount:$SA --role roles/aiplatform.user --condition None
gcloud iam service-accounts add-iam-policy-binding pipeline-sa@beyond-the-eta.iam.gserviceaccount.com \
  --member serviceAccount:$SA --role roles/iam.serviceAccountUser
gcloud storage buckets add-iam-policy-binding gs://beyond-the-eta-ml --member serviceAccount:$SA --role roles/storage.objectUser
```

Until `GCP_WORKLOAD_IDENTITY_PROVIDER` is set (by `k8s/setup.sh github`), Retrain skips itself.
