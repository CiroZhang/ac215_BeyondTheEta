# /// script
# requires-python = ">=3.12"
# dependencies = ["kfp>=2.14", "google-cloud-aiplatform>=1.110"]
# ///
"""Vertex AI pipeline: new MBTA data -> train -> grade the live model -> go live if better.

Steps (each a serverless job on Vertex AI; they share files through the bucket, mounted at /gcs/beyond-the-eta-ml):
1. live_model_dir: asks Cloud Run which model folder the model service is using now (its LIVE_MODEL_DIR).
2. data: the latest 12 months of MBTA arrivals -> a cleaned snapshot (skipped if that snapshot exists).
3. train_live: trains the four forests on it, scores them and the live model on the same test days, and decides
   whether the new one may go live (pipeline-runs/<run>/decision.json).
4. evaluate_live: grades the live model's logged predictions against the actual arrivals in the new snapshot.
5. promote: if the decision says so, points the model service at the new folder (a new Cloud Run revision), checks
   it answers with the new version, and puts the old folder back if it doesn't.

Run once:            uv run src/pipeline/pipeline.py
Monthly schedule:    uv run src/pipeline/pipeline.py --schedule   (8th of each month, 6 AM Boston time)
"""

import argparse
import os
import tempfile

from google.cloud import aiplatform
from kfp import compiler, dsl

PROJECT, REGION = "beyond-the-eta", "us-central1"
IMAGES = "us-east4-docker.pkg.dev/beyond-the-eta/beyond-the-eta"
# The images the data and training steps run. CI (.github/workflows/retrain.yml) sets DATA_IMAGE and TRAINING_IMAGE to
# the images it just built from main, so a change to the data or training code is retrained on at once.
DATA_IMAGE = os.environ.get("DATA_IMAGE", f"{IMAGES}/data:v4")
TRAINING_IMAGE = os.environ.get("TRAINING_IMAGE", f"{IMAGES}/model-training:v4")
GCS = "/gcs/beyond-the-eta-ml"  # the bucket, which Vertex AI mounts like a local folder
DATA_DIR = f"{GCS}/data"
MODELS = f"{GCS}/models"              # model folders: models/<snapshot>/live_model/<run>/
LOGS = f"{GCS}/prediction-logs"       # what the model service logged (it mounts this folder)
RUNS = f"{GCS}/pipeline-runs"         # each run's decision, evaluation and promotion record
SERVICE = "projects/beyond-the-eta/locations/us-east4/services/model"
# The account every step runs as: it may run pipelines, read and write the bucket, pull our images, update the model
# service (deploying it as model-sa) and read the W&B key, and nothing else (not the project's default Editor account).
SERVICE_ACCOUNT = "pipeline-sa@beyond-the-eta.iam.gserviceaccount.com"
SERVICE_MODELS = "/models"            # where the model service sees gs://beyond-the-eta-ml/models
WANDB_SECRET = "projects/beyond-the-eta/secrets/wandb-api-key/versions/latest"  # W&B key in Secret Manager
# The 30 bus routes the model covers (since Dec 2026; it was 1, 66, 70 and 86): every route into Harvard Square, and
# the ones serving Allston, Brighton, Longwood, the Fenway, Back Bay, Central Square, MIT, Somerville and the Arboretum.
ROUTES = "1,8,15,19,38,39,43,44,47,57,60,64,65,66,68,69,70,71,73,74,75,77,78,83,85,86,87,91,96,109"
SCHEDULE = "TZ=America/New_York 0 6 8 * *"  # MBTA publishes the previous month early in the month


# What it does: Asks Cloud Run for the model service's current settings, reads its LIVE_MODEL_DIR (e.g.
#   /models/<snapshot>/live_model/<run>) and turns it into the same folder's path in the bucket mount; returns "" if
#   none is set.
# In the project: Step 1. train_live and evaluate_live need to know which model is live now: the new model is compared
#   against it, and its logged predictions are graded.
@dsl.component(base_image="python:3.12-slim", packages_to_install=["google-cloud-run>=0.10"])
def live_model_dir(service: str, service_models: str, bucket_models: str) -> str:
    from google.cloud import run_v2
    svc = run_v2.ServicesClient().get_service(name=service)
    env = {e.name: e.value for e in svc.template.containers[0].env}
    path = env.get("LIVE_MODEL_DIR", "")
    print(f"live model: {path or '(none set)'}")
    return bucket_models + path[len(service_models):] if path.startswith(service_models) else ""


# What it does: Runs the data image (src/data): downloads any MBTA yearly arrival files it doesn't have, cleans them,
#   and writes a snapshot of the latest 12 months, skipped if that exact snapshot already exists.
# In the project: Step 2. Its snapshot in the bucket is the training data for train_live and the record of what really
#   happened for evaluate_live.
@dsl.container_component
def data():
    return dsl.ContainerSpec(image=DATA_IMAGE, command=["uv", "run", "--no-dev", "beyond-eta-data"])


# What it does: Runs train_live.py in the model-training image (8 CPUs, 32 GB) with the data folder, where to save the
#   model, the live model's folder and this run's ID.
# In the project: Step 3. Writes the new model folder and decision.json, which promote reads. The W&B key is passed
#   only as the secret's name, never the key itself.
@dsl.container_component
def train_live(current_dir: str, run_id: str, run_dir: str):
    return dsl.ContainerSpec(image=TRAINING_IMAGE, command=["uv", "run", "--no-dev", "python", "train_live.py"],
                             args=["--data-dir", DATA_DIR, "--models-root", MODELS, "--current-dir", current_dir,
                                   "--run-id", run_id, "--run-dir", run_dir])


# What it does: Runs evaluate_live.py in the model-training image: grades the prediction logs against the new snapshot
#   and writes live_eval.json into this run's folder.
# In the project: Step 4, alongside training. It doesn't block promotion; it is the record of how the served model did
#   on real buses.
@dsl.container_component
def evaluate_live(current_dir: str, out: str):
    return dsl.ContainerSpec(image=TRAINING_IMAGE, command=["uv", "run", "--no-dev", "python", "evaluate_live.py"],
                             args=["--data-dir", DATA_DIR, "--log-dir", LOGS, "--current-dir", current_dir,
                                   "--out", out])


# What it does: Reads decision.json; if it says keep, records "kept" and stops. Otherwise points the model service's
#   LIVE_MODEL_DIR at the new folder (Cloud Run makes a new revision), checks that /health shows the new version and
#   /predict answers, and on any failure points it back at the old folder and fails the run.
# In the project: Step 5, the only step that changes what riders see. Every outcome is written to promotion.json and
#   serving-history.jsonl.
@dsl.component(base_image="python:3.12-slim", packages_to_install=["google-cloud-run>=0.10"])
def promote(run_dir: str, service: str, service_models: str, bucket_models: str) -> str:
    import json
    import time
    import urllib.request
    from datetime import date, datetime, timedelta, timezone
    from pathlib import Path

    from google.cloud import run_v2

    decision = json.loads(Path(run_dir, "decision.json").read_text())
    record = {"run_id": decision["run_id"], "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "candidate_dir": decision["candidate_dir"], "previous_dir": decision["live_model_dir"]}

    # What it does: Adds the outcome (promoted, kept or rolled_back) to the run's record and writes it to this run's
    #   promotion.json and to the shared serving-history.jsonl.
    # In the project: Every path through promote ends here, so each run leaves a record of what it did to the live
    #   app.
    def finish(status: str, **extra) -> str:
        record.update(status=status, **extra)
        Path(run_dir, "promotion.json").write_text(json.dumps(record, indent=2))
        with open(Path(bucket_models).parent / "serving-history.jsonl", "a") as f:
            f.write(json.dumps(record) + "\n")
        print(json.dumps(record, indent=2))
        return status

    if not decision["promote"]:
        return finish("kept", reasons=[c for c in decision["checks"] if not c["ok"]])

    client = run_v2.ServicesClient()

    # What it does: Fetches the service's settings, sets LIVE_MODEL_DIR to the given folder, and waits (up to 15 min)
    #   until Cloud Run's new revision is ready.
    # In the project: Used both to switch to the new model and to roll back to the old one. Changing this one setting
    #   is how the app gets a new model without rebuilding its image.
    def point_at(folder: str) -> run_v2.Service:
        svc = client.get_service(name=service)
        env = svc.template.containers[0].env
        for e in env:
            if e.name == "LIVE_MODEL_DIR":
                e.value = folder
                break
        else:
            env.append(run_v2.EnvVar(name="LIVE_MODEL_DIR", value=folder))
        return client.update_service(service=svc).result(timeout=900)  # waits until the new revision is ready

    # What it does: Calls /health up to 3 times (a copy still starting may answer first) until it reports the new run
    #   ID, then sends a real /predict for a route 1 bus next Monday and checks it returns a range from the new
    #   version. Returns None if all is well, otherwise what went wrong.
    # In the project: The last guard before riders get the new model: anything but None makes promote roll back.
    def check(svc: run_v2.Service) -> str | None:
        """None if the new revision serves the new version and predicts; otherwise what went wrong."""
        try:
            for _ in range(3):  # the first request may land on a copy still starting
                with urllib.request.urlopen(f"{svc.uri}/health", timeout=120) as r:
                    version = json.load(r).get("model_version")
                if version == decision["run_id"]:
                    break
                time.sleep(20)
            else:
                return f"/health reports version {version}, not {decision['run_id']}"
            monday = date.today() + timedelta(days=(7 - date.today().weekday()) % 7 or 7)
            trip = {"route": "1", "start_id": "110", "stop_id": "187", "scheduled": f"{monday}T08:15"}
            req = urllib.request.Request(f"{svc.uri}/predict", data=json.dumps(trip).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                answer = json.load(r)[0]
            if not answer["arrival"]["range"] or answer.get("model_version") != decision["run_id"]:
                return f"unexpected /predict answer: {answer}"
            return None
        except Exception as e:  # noqa: BLE001
            return f"{type(e).__name__}: {e}"

    new_dir = service_models + decision["candidate_dir"][len(bucket_models):]
    try:
        svc = point_at(new_dir)
        problem = check(svc)
    except Exception as e:  # noqa: BLE001 - e.g. the new revision never became ready (bad model folder)
        svc, problem = None, f"new revision failed: {type(e).__name__}: {e}"[:500]
    if problem is None:
        return finish("promoted", revision=svc.latest_ready_revision, live_model_dir=new_dir)
    # Put the old folder back, so the service's settings match what it serves. A revision that never started got no
    # traffic, so riders kept the old model the whole time; one that started but failed the check served briefly.
    old_dir = service_models + (decision["live_model_dir"] or "")[len(bucket_models):]
    if decision["live_model_dir"]:
        svc = point_at(old_dir)
    finish("rolled_back", problem=problem, revision=svc.latest_ready_revision if svc else None, live_model_dir=old_dir)
    raise RuntimeError(f"new model not served, old one restored: {problem}")  # the run shows as failed in Vertex AI


# What it does: Wires the five steps together: live_model_dir and data first, train_live and evaluate_live after data,
#   promote after training. Sets each step's CPU, memory and settings, and names this run's folder after the job.
# In the project: This is the graph Vertex AI runs each month and shows in its console; its compiled version is what
#   the monthly schedule submits.
@dsl.pipeline(name="beyond-eta-training")
def pipeline():
    run_id = dsl.PIPELINE_JOB_NAME_PLACEHOLDER
    run_dir = f"{RUNS}/{dsl.PIPELINE_JOB_NAME_PLACEHOLDER}"
    # No step is ever taken from Vertex's cache (set here, so the compiled job has it however it is submitted): a cached
    # data step would reuse last month's snapshot, and a cached live_model_dir an old answer about the live model.
    current = live_model_dir(service=SERVICE, service_models=SERVICE_MODELS, bucket_models=MODELS).set_caching_options(False)
    snapshot = (data().set_caching_options(False).set_env_variable("DATA_DIR", DATA_DIR).set_env_variable("WINDOW_MONTHS", "12")
                .set_env_variable("ROUTES", ROUTES).set_cpu_limit("8").set_memory_limit("32G"))
    trained = (train_live(current_dir=current.output, run_id=run_id, run_dir=run_dir).after(snapshot).set_caching_options(False)
               .set_env_variable("WANDB_SECRET", WANDB_SECRET)  # only the secret's name: the job never holds the key
               .set_cpu_limit("16").set_memory_limit("64G"))  # 30 routes: ~8x the rows of the first 4
    (evaluate_live(current_dir=current.output, out=f"{run_dir}/live_eval.json").after(snapshot).set_caching_options(False)
     .set_env_variable("WANDB_SECRET", WANDB_SECRET).set_cpu_limit("8").set_memory_limit("32G"))
    (promote(run_dir=run_dir, service=SERVICE, service_models=SERVICE_MODELS, bucket_models=MODELS).after(trained)
     .set_caching_options(False))


# What it does: Compiles the pipeline to a job file, then either only checks it (--compile-only), submits one run now,
#   or creates the monthly schedule (--schedule).
# In the project: How a person starts the pipeline from their laptop; after that, every step runs on Vertex AI.
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Submit the training pipeline once, or schedule it monthly.")
    parser.add_argument("--schedule", action="store_true", help=f"create the monthly schedule ({SCHEDULE})")
    parser.add_argument("--compile-only", action="store_true", help="only check that the pipeline compiles")
    args = parser.parse_args()

    spec = os.path.join(tempfile.gettempdir(), "beyond-eta-pipeline.json")  # compiled job definition (no secrets in it)
    compiler.Compiler().compile(pipeline, spec)
    if args.compile_only:
        print(f"compiled: {spec}")
        raise SystemExit
    aiplatform.init(project=PROJECT, location=REGION)
    job = aiplatform.PipelineJob(display_name="beyond-eta-training", template_path=spec,
                                 pipeline_root="gs://beyond-the-eta-ml/pipeline-root",
                                 enable_caching=False)  # no caching: rerun the steps every time
    if args.schedule:
        schedule = job.create_schedule(cron=SCHEDULE, display_name="beyond-eta-monthly", max_concurrent_run_count=1,
                                       service_account=SERVICE_ACCOUNT)
        print(f"scheduled: {schedule.resource_name} ({SCHEDULE})")
    else:
        job.submit(service_account=SERVICE_ACCOUNT)
        print(f"submitted: {job.resource_name} (data {DATA_IMAGE}, training {TRAINING_IMAGE})")
