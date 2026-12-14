> Milestone 5 snapshot of [`k8s/README.md`](../../k8s/README.md) (made by `docs/make_ms5_docs.py`).

# Kubernetes (GKE)

The app runs on a GKE Autopilot cluster, `beyond-eta` in `us-east4`, namespace `beyond-eta`, with the same four
containers as on Cloud Run. Every merge into `main` deploys automatically once CI passes, and each service scales with
its load.

**Live on GKE:** http://136.90.109.82/app (first deployed Dec 14, 2026)

| Service | Reached at | Copies (autoscaled on CPU) | Google account (Workload Identity) |
|---|---|---|---|
| `frontend` | public IP (LoadBalancer), `/app` | 1–3 | none |
| `api` | `http://api:8000` (in the cluster) | 2–6, at 50% CPU | `api-sa` (Gemini on Vertex AI) |
| `model` | `http://model:8001` | 1–3, at 60% CPU | `model-sa` (bucket: models, prediction logs) |
| `rag` | `http://rag:8001` | 1–2 | none (index in the image) |

Only the frontend has a public address. The model folder is mounted from the bucket with Cloud Storage FUSE, as on
Cloud Run, and `LIVE_MODEL_DIR` comes from `live-model.env`.

## Files

- `kustomization.yaml`: the list below, the image names, and the `live-model` ConfigMap. `kubectl apply -k k8s/` deploys everything.
- `namespace.yaml`, `serviceaccounts.yaml`: the namespace, and one Kubernetes account per service.
- `frontend.yaml`, `api.yaml`, `model.yaml`, `rag.yaml`: for each service, a Deployment (image, settings, CPU and memory, health checks), a Service (its address) and a HorizontalPodAutoscaler (scaling).
- `setup.sh`: one-time setup of the cluster and the deploy login. It is already done.
- `load_test.sh`: the scaling demo.

## Deploy on merge (`.github/workflows/deploy.yml`)

1. When the **CI** workflow passes on `main` (a merged pull request), **Deploy** starts. You can also start it by hand
   from the Actions tab, or with `gh workflow run Deploy`.
2. **Images**: there is one job per service. An image's tag is the last commit that changed `src/<service>/`. If that
   tag is already in Artifact Registry, the service didn't change and nothing is built. Otherwise the job builds and
   pushes it.
3. **Deploy to GKE**: the job writes the four tags into `kustomization.yaml` and copies the model folder Cloud Run
   serves (the pipeline's latest promotion) into `live-model.env`. Then it runs `kubectl apply -k k8s/`. Unchanged
   services keep the same image, so Kubernetes leaves them alone. Changed ones get new pods, and the old pods keep
   serving until the new ones pass `/health`.
4. If a service isn't healthy within 10 minutes, the job runs `kubectl rollout undo` on it and fails. Then it checks
   `/health` and `/app` through the public IP. The address, the tags and the scaling state go to the run's summary page.

GitHub logs in to Google with Workload Identity Federation. Only runs of this repository can act as
`github-deployer`, and no key is stored in GitHub. That account can only change objects in the cluster, push images
and read the Cloud Run `model` service.

## Scaling demo

```bash
gcloud components install gke-gcloud-auth-plugin   # once; kubectl needs it to log in to GKE
gcloud container clusters get-credentials beyond-eta --region us-east4
k8s/load_test.sh            # 4 minutes of requests to the api's /health from inside the cluster
kubectl -n beyond-eta get hpa,pods   # in another terminal, or watch with -w
```

The api starts with 2 copies. Under load its CPU passes 50% and the autoscaler adds copies, up to 6. About 5 minutes
after the load stops it goes back to 2. The test calls `/health`, so it never calls Gemini and writes no prediction
logs.

First run (Dec 14, 2026, 40 loops for 240 s):

| Time into the test | api CPU (of requested) | api copies |
|---|---|---|
| 0–15 s | 1% | 2 |
| 30 s | 108% | 2 → 4 |
| 45 s | 181% | 6 |
| 1–4 min | 55–66% | 6 (the maximum) |
| after | 5% | 6, back to 2 about 5 min later |

## Notes

- **Chat limit:** the limit (20/min, 500/day) is counted in memory by each api copy. With 6 copies the real limit is up
  to 6 times higher. A shared counter, for example in Redis, would fix that.
- **Model changes:** the monthly pipeline switches the model on Cloud Run. Kubernetes picks up the same model folder at
  its next deploy, or when you start Deploy by hand.
- **MBTA key:** the api and the model read `MBTA_API_KEY` from the Kubernetes secret `mbta-api-key` (created Dec 14, 2026). It isn't in git; deploys leave it alone. Without the
  secret it works with the MBTA's free limit. Someone with access to the key creates the secret:
  `kubectl -n beyond-eta create secret generic mbta-api-key --from-literal=key=<key>`.
- **Cost:** Autopilot bills for what pods request. With the minimum copies that's about 2 vCPU and 6 GiB, plus the
  load balancer. Delete the cluster after the showcase with
  `gcloud container clusters delete beyond-eta --region us-east4`.
