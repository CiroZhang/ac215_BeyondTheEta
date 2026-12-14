# Milestone 5 documents

Copies of the documents Milestone 5 is graded on, taken from where they live in the repo (rerun
`python3 docs/make_ms5_docs.py` after changing them). The repo's [README](../../README.md) is the entry point.

| Document | Covers | Live version |
| --- | --- | --- |
| [ci.md](ci.md) | CI: every check, the test strategy, coverage (at least 70%) and what is not unit tested | [`.github/ci.md`](../../.github/ci.md) |
| [kubernetes.md](kubernetes.md) | Kubernetes: the GKE cluster, deploy on merge, the scaling demo and its results | [`k8s/README.md`](../../k8s/README.md) |
| [cd.md](cd.md) | CD: deploy on merge and retraining on code changes, and their setup | [`.github/cd.md`](../../.github/cd.md) |
| [testing.md](testing.md) | every test in the repo, by service and file, with its level | [`docs/testing.md`](../testing.md) |
| [integration_tests.md](integration_tests.md) | integration tests against the running API (every pull request) | [`tests/integration/README.md`](../../tests/integration/README.md) |
| [ml_pipeline.md](ml_pipeline.md) | ML workflow: preprocessing, training, evaluation, the go-live gate and its thresholds, triggers | [`src/pipeline/README.md`](../../src/pipeline/README.md) |
| [api.md](api.md) | API contract between the frontend, api, model and rag | [`docs/ms4/api/API.md`](../ms4/api/API.md) |
| [application_design_document.md](application_design_document.md) | design: UI, architecture, data flow | [`docs/application_design_document.md`](../application_design_document.md) |
