> Milestone 5 snapshot of [`.github/cd.md`](../../.github/cd.md) (made by `docs/make_ms5_docs.py`).

# Continuous deployment and retraining

Two workflows run after [CI](ci.md) passes on `main`, that is, after a pull request is merged:

```
pull request ──> CI: lint, unit tests (≥70% coverage), builds, integration tests on the running API
                  │ merged, and CI green on main
                  ├──> Deploy  (deploy.yml):  build the changed images ─> push to Artifact Registry ─> roll out on GKE
                  └──> Retrain (retrain.yml): data / training / pipeline code changed ─> build their images ─> Vertex AI run
```

## Deploy ([`workflows/deploy.yml`](../../.github/workflows/deploy.yml))

| Job | What it does |
| --- | --- |
| `Plan` | Picks the services the merge changed (`git diff HEAD^1 HEAD` through [`changed_services.py`](../../.github/changed_services.py), the same rules as CI), keeping the four that run on the cluster: `frontend`, `api`, `model-deploy` (the `model` Deployment) and `rag`. Also notes whether `k8s/` changed. |
| `Build and push (<service>)` | Builds the image for `linux/amd64` and pushes `us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/<image>:<commit>` and `:latest`. rag is built with its search index inside (`BUILD_INDEX=1`), as served. |
| `Roll out on GKE` | Applies `k8s/` if it changed, then for each service `kubectl set image deployment/<name> <name>=<image>:<commit>` and `kubectl rollout status` (the readiness probes on `/health` decide when a pod is ready). A rollout that isn't healthy within 10 minutes is undone (`kubectl rollout undo`) and the job fails, so riders keep the old version. Then a smoke test of `APP_URL/health` and `APP_URL/app`. |

Every image is tagged with its commit, so `kubectl -n beyond-eta rollout history deployment/api` shows which commit
each revision came from, and any of them can be restored with `kubectl rollout undo --to-revision=<n>`.

**Deploy by hand** (e.g. the first time, or to redeploy one service): Actions → Deploy → Run workflow, with `all` or a
list such as `api,frontend`.

**What the manifests must look like** (they live in `k8s/`): Deployments named `frontend`, `api`, `model` and `rag` in
namespace `beyond-eta` (or `K8S_NAMESPACE`), each with one container of the same name, using the `:latest` image above
and a readiness probe on `/health`.

## Retrain ([`workflows/retrain.yml`](../../.github/workflows/retrain.yml))

When a merge changes `src/data/`, `src/model-training/` or `src/pipeline/`, it builds the data and model-training
images from that commit (`data:<commit>`, `model-training:<commit>`) and submits one run of the Vertex AI pipeline
with them (`DATA_IMAGE` and `TRAINING_IMAGE` in [`src/pipeline/pipeline.py`](../../src/pipeline/pipeline.py)). The run
trains on the latest data, grades the live model, and goes live only through the pipeline's gate (every forest's 80%
range holds 77-83% of test buses and none is more than 0.05 min worse; [`src/pipeline/README.md`](ml_pipeline.md)).
New data is covered by the pipeline's monthly schedule (8th of each month).

## One-time setup

Until `GKE_CLUSTER` (deploy) or `GCP_WORKLOAD_IDENTITY_PROVIDER` (retrain) is set, the workflows skip themselves.

**1. A deploy service account that GitHub signs in as, without a key** (Workload Identity Federation; run once by the
project Owner):

```bash
PROJECT=beyond-the-eta; NUMBER=229039346162; REPO=CiroZhang/ac215_BeyondTheEta
SA=github-deploy@$PROJECT.iam.gserviceaccount.com
gcloud iam service-accounts create github-deploy --display-name "GitHub Actions: deploy and retrain"
# push images, deploy to GKE, submit pipeline runs (as pipeline-sa) that write to the bucket
for role in roles/artifactregistry.writer roles/container.developer roles/aiplatform.user; do
  gcloud projects add-iam-policy-binding $PROJECT --member serviceAccount:$SA --role $role
done
gcloud iam service-accounts add-iam-policy-binding pipeline-sa@$PROJECT.iam.gserviceaccount.com \
  --member serviceAccount:$SA --role roles/iam.serviceAccountUser
gcloud storage buckets add-iam-policy-binding gs://beyond-the-eta-ml --member serviceAccount:$SA --role roles/storage.objectUser

# only this repository may sign in as it
gcloud iam workload-identity-pools create github --location global
gcloud iam workload-identity-pools providers create-oidc github --location global --workload-identity-pool github \
  --issuer-uri https://token.actions.githubusercontent.com \
  --attribute-mapping google.subject=assertion.sub,attribute.repository=assertion.repository \
  --attribute-condition "assertion.repository=='$REPO'"
gcloud iam service-accounts add-iam-policy-binding $SA --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/github/attribute.repository/$REPO"
```

**2. Repository variables** (Settings → Secrets and variables → Actions → Variables, or `gh variable set`). None of
them is secret:

| Variable | Value |
| --- | --- |
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | `projects/229039346162/locations/global/workloadIdentityPools/github/providers/github` |
| `GCP_DEPLOY_SERVICE_ACCOUNT` | `github-deploy@beyond-the-eta.iam.gserviceaccount.com` |
| `GKE_CLUSTER` | the cluster's name, e.g. `beyond-eta` |
| `GKE_LOCATION` | the cluster's region (default `us-east4`) |
| `K8S_NAMESPACE` | default `beyond-eta` |
| `APP_URL` | the public address of the frontend on the cluster, e.g. `http://<static IP>` (for the smoke test) |

```bash
gh variable set GKE_CLUSTER --body beyond-eta   # and so on for each row
```

**3. Protect `main`** (Settings → Branches → Add rule for `main`): require a pull request, and require the checks
`Lint`, `Integration (running API)` and the `Test (...)` checks to pass, so every change reaches `main`, and so the
cluster, only after the integration tests passed.

## Not done by these workflows yet

The pipeline's `live_model_dir` and `promote` steps still read and switch the model on the Cloud Run `model` service.
Once the model is served from GKE, they should read and set `LIVE_MODEL_DIR` on the `model` Deployment instead
(`kubectl -n beyond-eta set env deployment/model LIVE_MODEL_DIR=...`, then wait for the rollout), with
`pipeline-sa` given `roles/container.developer`.
