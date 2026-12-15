# Milestone 5 evidence

Screenshots and logs for each MS5 requirement (in `screenshots/`).

| # | Requirement | Evidence |
| --- | --- | --- |
| 1 | CI: unit tests in every container, integration tests on the exposed API on every pull request | [PR checks](screenshots/01_pr_checks.png): every check green, including `Integration (running API) (pull_request)` |
| 2 | Integration tests against the running API | [Integration job](screenshots/02_integration_tests.png): 14 tests passing against the running frontend, api, model and rag containers |
| 3 | At least 70% coverage for the API and backend | Coverage tables from the CI run on `main`: [api](screenshots/03a_coverage_api.png) 99%, [data and model-deploy](screenshots/03b_coverage_data_model-deploy.png) 95% and 95%, [model-training and rag](screenshots/03c_coverage_model-training_rag.png) 70% and 94% (78% for model-training now that the one-off `sample_model.py` is left out; [ci.md](ci.md#what-is-not-unit-tested-and-why)) |
| 4 | Every container built in CI | Docker builds: [data and model-training](screenshots/04a_ci_builds_data_model-training.png), [model-deploy and rag](screenshots/04b_ci_builds_model-deploy_rag.png), [api and frontend](screenshots/04c_ci_builds_api_frontend.png) |
| 5 | Deploy to the Kubernetes cluster on merge into `main` | Deploy run after the merge: [images](screenshots/05a_deploy_images.png) (only changed services rebuilt) and [Deploy to GKE](screenshots/05b_deploy_to_gke.png) (image tags, model folder, live address, deployments and autoscalers) |
| 6 | Retraining triggered by a code change | [Retrain run](screenshots/06_retrain_run.png): triggered by the merge, built the data and training images from that commit and submitted Vertex AI pipeline job `beyond-eta-training-20261215005413`; the [pipeline run](screenshots/07_vertex_pipeline_run.png) in Vertex AI |
| 7 | Kubernetes scaling up and down | [Scaled up](screenshots/08_scaling_up.png): under load the api's CPU went to 113% of its target and the autoscaler went from 2 to 6 copies in about 30 s; the [load test's own output](screenshots/08b_load_test_output.png) (CPU and copies every 15 s); [back down](screenshots/09_scaling_down.png) to 2 copies at 20:20, about 5 minutes after the load ended; full log every 10 s: [`scaling_log.txt`](scaling_log.txt); commands: [kubernetes.md](kubernetes.md#scaling-demo) |
| 8 | App running on Kubernetes | The app served from the cluster: [a trip's routes](screenshots/10a_gke_app_routes.png) and [its map, weather and MBTA alerts](screenshots/10b_gke_app_map_weather.png); the live address is on the [Deploy run](screenshots/05b_deploy_to_gke.png) |
