"""Tests for changed_services.py: which services CI tests and builds for a given set of changed files.
Run from the repo root: uvx pytest .github (CI runs it in the Lint job)."""
from changed_services import BUILT, TESTED, pick


# What it checks: Changes to RAG documents or code test and build only the rag service.
# Why it matters: New documents would otherwise rebuild every image and make CI slow for nothing.
def test_rag_documents_rebuild_only_rag():
    assert pick(["src/rag/data/raw/new-report.pdf", "src/rag/src/beyond_eta_rag/ingest.py"]) == (["rag"], ["rag"])


# What it checks: A change in model-deploy tests and builds only model-deploy.
# Why it matters: CI would waste time testing and building services that did not change.
def test_model_service_change_leaves_the_others_alone():
    assert pick(["src/model-deploy/src/beyond_eta_model/predict.py"]) == (["model-deploy"], ["model-deploy"])


# What it checks: A frontend change builds the frontend image and runs the api tests, which test the page in a browser.
# Why it matters: A broken page could merge untested, since the frontend has no Python tests of its own.
def test_frontend_change_builds_it_and_runs_the_api_browser_tests():
    assert pick(["src/frontend/index.html"]) == (["api"], ["frontend"])


# What it checks: Changes to docs only (README, diagrams, .github/ci.md) test and build no service.
# Why it matters: Doc edits would otherwise run the full CI and slow the team down.
def test_docs_only_change_tests_and_builds_nothing():
    assert pick(["README.md", "docs/ms4/diagrams/data_flow.png", ".github/ci.md"]) == ([], [])


# What it checks: A change to ci.yml or ruff.toml, or an unknown base (--all), tests and builds every service.
# Why it matters: A CI change could break a service's job without it being run, and a new branch would skip its checks.
def test_ci_change_or_unknown_base_runs_everything():
    everything = (list(TESTED), BUILT)
    assert pick([".github/workflows/ci.yml"]) == everything
    assert pick(["ruff.toml"]) == everything
    assert pick([], everything=True) == everything


# What it checks: Changes in data and api test and build both, in the order CI lists them.
# Why it matters: A push touching several services could leave one of them untested or unbuilt.
def test_several_services_at_once():
    assert pick(["src/data/src/beyond_eta_data/clean.py", "src/api/src/beyond_eta_api/chat.py"]) == (
        ["api", "data"], ["data", "api"])
