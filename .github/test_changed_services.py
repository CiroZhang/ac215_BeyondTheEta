"""Tests for changed_services.py: which services CI tests and builds for a given set of changed files.
Run from the repo root: uvx pytest .github (CI runs it in the Lint job)."""
from changed_services import BUILT, TESTED, pick


def test_rag_documents_rebuild_only_rag():
    assert pick(["src/rag/data/raw/new-report.pdf", "src/rag/src/beyond_eta_rag/ingest.py"]) == (["rag"], ["rag"])


def test_model_service_change_leaves_the_others_alone():
    assert pick(["src/model-deploy/src/beyond_eta_model/predict.py"]) == (["model-deploy"], ["model-deploy"])


def test_frontend_change_builds_it_and_runs_the_api_browser_tests():
    assert pick(["src/frontend/index.html"]) == (["api"], ["frontend"])


def test_docs_only_change_tests_and_builds_nothing():
    assert pick(["README.md", "docs/ms4/diagrams/data_flow.png", ".github/ci.md"]) == ([], [])


def test_ci_change_or_unknown_base_runs_everything():
    everything = (list(TESTED), BUILT)
    assert pick([".github/workflows/ci.yml"]) == everything
    assert pick(["ruff.toml"]) == everything
    assert pick([], everything=True) == everything


def test_several_services_at_once():
    assert pick(["src/data/src/beyond_eta_data/clean.py", "src/api/src/beyond_eta_api/chat.py"]) == (
        ["api", "data"], ["data", "api"])
