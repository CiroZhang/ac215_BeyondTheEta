# Checks the container's entry point (beyond-eta-rag): it runs the steps in order, logs to last_run.txt,
# and stops with the failing step's exit code.
import pytest

import beyond_eta_rag


def test_failed_step_stops_the_run_and_is_logged(data_dir, monkeypatch):
    monkeypatch.setattr("sys.argv", ["beyond-eta-rag", "--skip-download"])  # nothing to ingest: that step fails
    with pytest.raises(SystemExit) as exit_:
        beyond_eta_rag.main()
    assert exit_.value.code == 1
    log = (data_dir / "last_run.txt").read_text()
    assert "RAG: ingest" in log and "No PDFs found" in log and "RAG: ingest exited with code 1" in log
    assert "RAG: query" not in log  # later steps do not run
