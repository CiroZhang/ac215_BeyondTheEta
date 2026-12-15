> Milestone 5 snapshot of [`src/pipeline/README.md`](../../src/pipeline/README.md) (made by `docs/make_ms5_docs.py`).

# Pipeline

A Vertex AI pipeline that keeps the live model up to date on its own: once a month it takes the newest MBTA data,
retrains the live model, grades the model that is live on real buses, and switches the model service to the new
model only if it does at least as well. `pipeline.py` runs on your laptop for a few seconds to submit it (or to create
the monthly schedule); every step then runs on Vertex AI as a serverless job.

**What starts a run:**

| Trigger | How |
| --- | --- |
| New data | the monthly schedule `beyond-eta-monthly` (8th of each month, 6 AM Boston time, once the MBTA has published the previous month) |
| A code change | when a merge to `main` changes `src/data/`, `src/model-training/` or `src/pipeline/` and CI passes, [`.github/workflows/retrain.yml`](../../.github/workflows/retrain.yml) builds the data and training images from that commit and submits one run with them (`DATA_IMAGE`, `TRAINING_IMAGE`; [`.github/cd.md`](cd.md#retrain-workflowsretrainyml)) |
| By hand | `uv run src/pipeline/pipeline.py`, or Actions → Retrain → Run workflow |

Whatever starts it, the new model goes live only if it passes the gate below.

```
live_model_dir ──┐
data ────────────┼──> train_live ──> promote
                 └──> evaluate_live
```

| Step | Image | Reads | Writes |
|---|---|---|---|
| **live_model_dir** | python (google-cloud-run) | the Cloud Run `model` service's `LIVE_MODEL_DIR` | the folder of the model that is live now |
| **data** | `data:v4` | MBTA's yearly zips (downloads the years it needs) | `data/processed/<snapshot>/`: the latest **12 months** (e.g. Nov 2025 - Oct 2026), skipped if that snapshot exists |
| **train_live** (16 vCPU, 64 GB) | `model-training:v4`, `train_live.py` | the snapshot; the live model | `models/<snapshot>/live_model/<run>/` (4 forests, `live_forest.json`, `stop_lookup.json`, `ride_times.json`, `metrics.json`); `pipeline-runs/<run>/decision.json`; W&B |
| **evaluate_live** | `model-training:v4`, `evaluate_live.py` | `prediction-logs/` (what the service predicted) + the snapshot (what the buses did) | `pipeline-runs/<run>/live_eval.json`: MAE and coverage on real buses, per forest; W&B |
| **promote** | python (google-cloud-run) | `decision.json` | a new Cloud Run revision pointing at the new folder; `pipeline-runs/<run>/promotion.json`; `serving-history.jsonl` |

All paths are in the bucket `gs://beyond-the-eta-ml`, which Vertex AI mounts at `/gcs/beyond-the-eta-ml/`.

**When a new model goes live** (`train_live.py`, the "gate"): every forest's 80% range must hold 77-83% of the test
buses, no forest may be more than 0.05 min worse (MAE) than the live one on the same test days (days after the live
model's own training data), and the data must be newer than the live model's. `promote` then sets `LIVE_MODEL_DIR` on
the `model` service (Cloud Run makes a new revision), checks that `/health` reports the new version and `/predict`
answers, and if not, sets the old folder back. Every outcome (`promoted`, `kept`, `rolled_back`) is recorded.

**Why monthly, on the 8th:** MBTA publishes each month's arrivals early the next month ("up to the most recent
completed month"; the 2026 file was last updated Nov 5). Each run therefore has one new month to learn from and one
more month of logged predictions to grade.

## Guards: what stops a bad model from going live
The pipeline changes what riders see with no one watching, so every step can only stop it, never force it:

| Guard | Where | What it stops |
|---|---|---|
| **Clock check** | `data` (`clean.check_clock`) | A month whose times are off by an hour (MBTA's raw clock changed format in Jan 2026): the first weekday bus must leave 03:30-06:30 Boston time, or the step fails and nothing after it runs |
| **Same data, no switch** | `train_live` | MBTA published nothing new: the snapshot is the live model's own, so it is kept |
| **Coverage 77-83%** | `train_live` gate | A forest whose 80% range is not honest on test days |
| **MAE at most live + 0.05 min** | `train_live` gate | A forest worse than the live one, compared on the same test days and only days after the live model's `trained_through` (so it isn't graded on its own training data) |
| **Version + prediction check** | `promote` | The new revision must report the new `model_version` in `/health` and answer a real `/predict` with a range; otherwise the old folder goes back |
| **Revision fails to start** | `promote` + Cloud Run | Cloud Run never sends traffic to a revision that doesn't start, so riders keep the old model; `promote` restores the old setting and fails the run |
| **One run at a time, no caching** | schedule | Two runs can't switch the service at once; every run really retrains |

Every outcome is written down: `decision.json` (each check and why), `promotion.json` and a line in
`serving-history.jsonl` (`promoted`, `kept` or `rolled_back`, with the revision). A rolled-back run shows as
**failed** in Vertex AI, so it is noticed; a `kept` run succeeds (keeping the live model is a normal outcome).

## Knowing when predictions get worse
Every prediction the service makes is logged (`prediction-logs/`, one record per stop: the predicted time and range,
which forest, the live reading, the model version). Each month `evaluate_live` matches them with the arrivals MBTA has
since published and writes `pipeline-runs/<run>/live_eval.json`: MAE, how many real buses fell inside the 80% range,
and the mean error, overall and per forest, next to what the model scored on its own test days. It raises an alert when:

| Rule | Limit | Means |
|---|---|---|
| Coverage | under 70% of real buses inside the 80% range (a forest with at least 200 graded stops) | the ranges are too narrow now |
| MAE | more than 1 min worse than the model's own test-day MAE | the model has drifted |
| Bias | predictions on average more than 2 min early or late (all forests) | something systematic changed (or broke) |

Each alert is in `live_eval.json` (`alerts`) and logged as an ERROR line with `"event": "live_model_alert"`. A
log-based alert policy in Cloud Monitoring, **"live model getting worse"** (filter `resource.type="ml_job" AND
"live_model_alert"`), emails the team's alert address (the same one as the uptime check) at most once an hour.

**Why monthly and not weekly:** grading needs the actual arrival times, and the MBTA publishes those only as monthly
files; its live API has no history of past arrivals. Problems with the live inputs show at once instead (the model's
`/health` and the api's `model_failed` / `mbta_failed` logs). Grading sooner would mean recording arrivals ourselves from
the MBTA's live vehicle positions: a next step.
The weekday bug of Nov 28 (the model saw every weekday as unknown) is the kind of failure these rules catch on the
first monthly run; the tests in `src/model-training/tests/test_live_pipeline.py` check each rule.

## Failure cases
Every failure ends with the live model still serving. A failed run is emailed: the Cloud Monitoring alert policy
**"training pipeline run failed"** matches the ERROR entry Vertex AI writes when a `beyond-eta-training` job fails
(`resource.type="aiplatform.googleapis.com/PipelineJob"`, `PipelineJobLogEntry`) and emails the team's alert address.
Rerun by hand once fixed: `cd src/pipeline && uv run pipeline.py`.

| What fails | What happens | Riders |
|---|---|---|
| The MBTA download fails (network blip, portal busy) | Tried 4 times, waiting 1, 2 and 4 minutes (`RETRY_WAITS_S` in `src/data/src/beyond_eta_data/ingest.py`); a cut-off download is started over. The new files are moved in only once complete, so the old copy is never damaged | - |
| The download still fails after 4 tries (a permanent error such as 404 isn't retried) | If that year's files from last time are on disk, they are used: the snapshot is the same as before, so training keeps the live model. With nothing on disk, `data` fails, the run fails and is emailed; training and promote don't run | Live model unchanged |
| The newest year isn't published at all (early in a year) | Only a year the MBTA hasn't published is left out of the window; a year that failed to download is never dropped (that would train on older data than the live model) | - |
| MBTA's portal is down for the re-publish check | Years already in the bucket are used as they are (the re-publish check is skipped); a year never downloaded makes `data` fail | Live model unchanged |
| The data downloads but is wrong (format change, wrong clock) | `data`'s checks stop it (e.g. the first weekday bus outside 03:30-06:30); the run fails and is emailed | Live model unchanged |
| The data passes the checks but trains a worse model | The gate keeps the live model (see Guards) | Live model unchanged |
| The newest year isn't published yet (early January) | `data` skips it and uses the 12 months it has | - |
| A step crashes (out of memory, bug) | The run fails; later steps don't run | Live model unchanged |
| W&B key missing, unreadable or refused, or W&B down | Training and grading still run; they just don't log to W&B (a note in the log) | - |
| No prediction logs yet (first month) | `evaluate_live` reports 0 graded stops; it doesn't block training | - |
| The model service has no `LIVE_MODEL_DIR` | The new model is compared with nothing: only the coverage check applies | - |

## The model service reads the model from the bucket
The live forests are not in the `model` image any more. The service mounts the bucket's `models/` folder read-only at
`/models` and loads the folder named by `LIVE_MODEL_DIR`; it mounts `prediction-logs/` read-write and writes one file
per request there. A new model is just a new `LIVE_MODEL_DIR`, with no rebuild. One-time deploy, from the repo root:
```bash
gcloud builds submit src/model-deploy --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/model:v5
gcloud run deploy model --image us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/model:v5 --region us-east4 \
  --port 8001 --memory 4Gi --cpu-boost --max-instances 2 --allow-unauthenticated --execution-environment gen2 \
  --service-account model-sa@beyond-the-eta.iam.gserviceaccount.com \
  --add-volume 'name=models,type=cloud-storage,bucket=beyond-the-eta-ml,readonly=true,mount-options=only-dir=models;implicit-dirs' \
  --add-volume-mount volume=models,mount-path=/models \
  --add-volume 'name=predlogs,type=cloud-storage,bucket=beyond-the-eta-ml,mount-options=only-dir=prediction-logs;implicit-dirs' \
  --add-volume-mount volume=predlogs,mount-path=/prediction-logs \
  --set-env-vars LIVE_MODEL_DIR=/models/ff5237b7d195/live_model,PREDICTION_LOG_DIR=/prediction-logs
```
`/models/ff5237b7d195/live_model` is the model trained in `live_model.ipynb` (the one live since Nov 12); its
`live_forest.json` in the bucket needs `"trained_through": "2025-12-31"` so the first comparison only uses 2026 days.

## One-time setup (already done for the bucket and W&B secret)
```bash
gcloud services enable aiplatform.googleapis.com secretmanager.googleapis.com
gcloud storage buckets create gs://beyond-the-eta-ml --location=us-central1
# W&B key in Secret Manager, readable only by the account pipeline runs use (pipeline-sa)
printf '%s' "<W&B key>" | gcloud secrets create wandb-api-key --data-file=-
gcloud secrets add-iam-policy-binding wandb-api-key --role=roles/secretmanager.secretAccessor \
  --member=serviceAccount:pipeline-sa@beyond-the-eta.iam.gserviceaccount.com
# promote waits for Cloud Run to finish switching models, which reads a project-level operation: a custom role
# with only that one permission
gcloud iam roles create runOperationsGet --project beyond-the-eta \
  --title "Cloud Run: read operation status" --permissions run.operations.get --stage GA
gcloud projects add-iam-policy-binding beyond-the-eta --condition=None \
  --role projects/beyond-the-eta/roles/runOperationsGet \
  --member serviceAccount:pipeline-sa@beyond-the-eta.iam.gserviceaccount.com
```
The pipeline passes only the secret's name; the scripts read the key at run time, so it never appears in the job
definition. Without the secret, training still runs and just doesn't log to W&B.

**Permissions:** every pipeline step, and the monthly schedule, runs as `pipeline-sa` (`SERVICE_ACCOUNT` in
`pipeline.py`), not the project's default Editor account. It may run pipelines, read and write the bucket, pull our
images, update the `model` service (deploying it as `model-sa`) and read the W&B key, and nothing else. The model
service runs as `model-sa`, which may only read and write the bucket. See "Service accounts" in the main README.

## Run (from the repo root)
Rebuild an image whenever its code changes:
```bash
gcloud builds submit src/data --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/data:v4
gcloud builds submit src/model-training --region=us-east4 --tag us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta/model-training:v4
```
Then:
```bash
gcloud auth application-default login       # once
uv run src/pipeline/pipeline.py --compile-only   # check it compiles, submits nothing
uv run src/pipeline/pipeline.py             # one run now; prints a link
uv run src/pipeline/pipeline.py --schedule  # the monthly schedule (8th, 6 AM Boston time)
```
**Status (Nov 28, 2026):** the model service reads from the bucket (`model:v5`); the first run
(`9009647386099712000`) promoted the Nov 2025 - Oct 2026 model; the schedule `beyond-eta-monthly` is active, first run
Dec 8. Without `gcloud auth application-default login`, the same job can be submitted through the Vertex AI REST API
with `gcloud auth print-access-token` and the compiled JSON (set every task's `cachingOptions.enableCache` to false;
the SDK's `enable_caching=False` does that for you).

The schedule is listed in Vertex AI → Pipelines → Schedules, where it can be paused or deleted
(`gcloud ai schedules list --region us-central1`). It runs at most one pipeline at a time.

**Results:** the run graph and each step's log in Vertex AI → Pipelines; `decision.json`, `live_eval.json` and
`promotion.json` in `gs://beyond-the-eta-ml/pipeline-runs/<run>/`; each switch in `serving-history.jsonl`;
the runs in the W&B project `beyond-the-eta`.

**Undo a switch by hand:** point the service back at the previous folder (listed in `serving-history.jsonl`):
`gcloud run services update model --region us-east4 --update-env-vars LIVE_MODEL_DIR=/models/<snapshot>/live_model/<run>`.

**Cost:** about an hour of jobs a month (train_live is the largest: 8 vCPU for ~10 min), plus storage for one model
folder per month (~360 MB; old folders can be deleted once they are not in the recent history).

## Locally
The same scripts run without Vertex AI, from `src/model-training` (see its README): `train_live.py` and
`evaluate_live.py`, on the local `data/` folder.

## What changed from Milestone 3
The Milestone 3 pipeline ran `data` (2025 only) then `baseline.ipynb`, and nothing used its models. `baseline.ipynb` is
no longer a step: its chronological split (train before 2025-10-01) doesn't fit a rolling 12-month window, and its
models aren't served. It still runs locally and by default in the `model-training` image.
