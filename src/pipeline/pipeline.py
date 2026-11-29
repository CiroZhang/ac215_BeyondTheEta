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
DATA_IMAGE, TRAINING_IMAGE = f"{IMAGES}/data:v2", f"{IMAGES}/model-training:v2"
GCS = "/gcs/beyond-the-eta-ml"  # the bucket, which Vertex AI mounts like a local folder
DATA_DIR = f"{GCS}/data"
MODELS = f"{GCS}/models"              # model folders: models/<snapshot>/live_model/<run>/
LOGS = f"{GCS}/prediction-logs"       # what the model service logged (it mounts this folder)
RUNS = f"{GCS}/pipeline-runs"         # each run's decision, evaluation and promotion record
SERVICE = "projects/beyond-the-eta/locations/us-east4/services/model"
SERVICE_MODELS = "/models"            # where the model service sees gs://beyond-the-eta-ml/models
WANDB_SECRET = "projects/beyond-the-eta/secrets/wandb-api-key/versions/latest"  # W&B key in Secret Manager
SCHEDULE = "TZ=America/New_York 0 6 8 * *"  # MBTA publishes the previous month early in the month


# 1. The model folder the service uses now, as a path in the bucket mount ("" if it has none set).
@dsl.component(base_image="python:3.12-slim", packages_to_install=["google-cloud-run>=0.10"])
def live_model_dir(service: str, service_models: str, bucket_models: str) -> str:
    from google.cloud import run_v2
    svc = run_v2.ServicesClient().get_service(name=service)
    env = {e.name: e.value for e in svc.template.containers[0].env}
    path = env.get("LIVE_MODEL_DIR", "")
    print(f"live model: {path or '(none set)'}")
    return bucket_models + path[len(service_models):] if path.startswith(service_models) else ""


# 2. MBTA CSVs -> cleaned snapshot of the latest 12 months
@dsl.container_component
def data():
    return dsl.ContainerSpec(image=DATA_IMAGE, command=["uv", "run", "--no-dev", "beyond-eta-data"])


# 3. Trains the new model and decides whether it may go live
@dsl.container_component
def train_live(current_dir: str, run_id: str, run_dir: str):
    return dsl.ContainerSpec(image=TRAINING_IMAGE, command=["uv", "run", "--no-dev", "python", "train_live.py"],
                             args=["--data-dir", DATA_DIR, "--models-root", MODELS, "--current-dir", current_dir,
                                   "--run-id", run_id, "--run-dir", run_dir])


# 4. Grades the live model's logged predictions on the buses MBTA has now published
@dsl.container_component
def evaluate_live(current_dir: str, out: str):
    return dsl.ContainerSpec(image=TRAINING_IMAGE, command=["uv", "run", "--no-dev", "python", "evaluate_live.py"],
                             args=["--data-dir", DATA_DIR, "--log-dir", LOGS, "--current-dir", current_dir,
                                   "--out", out])


# 5. Goes live if decision.json says so: new Cloud Run revision, check it, put the old model back on failure.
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


@dsl.pipeline(name="beyond-eta-training")
def pipeline():
    run_id = dsl.PIPELINE_JOB_NAME_PLACEHOLDER
    run_dir = f"{RUNS}/{dsl.PIPELINE_JOB_NAME_PLACEHOLDER}"
    current = live_model_dir(service=SERVICE, service_models=SERVICE_MODELS, bucket_models=MODELS)
    snapshot = (data().set_env_variable("DATA_DIR", DATA_DIR).set_env_variable("WINDOW_MONTHS", "12")
                .set_cpu_limit("4").set_memory_limit("16G"))
    trained = (train_live(current_dir=current.output, run_id=run_id, run_dir=run_dir).after(snapshot)
               .set_env_variable("WANDB_SECRET", WANDB_SECRET)  # only the secret's name: the job never holds the key
               .set_cpu_limit("8").set_memory_limit("32G"))
    (evaluate_live(current_dir=current.output, out=f"{run_dir}/live_eval.json").after(snapshot)
     .set_env_variable("WANDB_SECRET", WANDB_SECRET).set_cpu_limit("4").set_memory_limit("16G"))
    promote(run_dir=run_dir, service=SERVICE, service_models=SERVICE_MODELS, bucket_models=MODELS).after(trained)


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
        schedule = job.create_schedule(cron=SCHEDULE, display_name="beyond-eta-monthly", max_concurrent_run_count=1)
        print(f"scheduled: {schedule.resource_name} ({SCHEDULE})")
    else:
        job.submit()
