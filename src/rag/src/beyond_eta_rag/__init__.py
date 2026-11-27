"""Run construction download, ingestion, and a sample retrieval."""

import argparse
import subprocess
import sys
from datetime import datetime, timezone

from .config import DATA


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-download", action="store_true", help="Use previously downloaded PDFs.")
    parser.add_argument("--question", default="Construction on Mount Auburn Street")
    parser.add_argument("--serve", action="store_true", help="Keep running as a search service afterwards.")
    args = parser.parse_args()
    steps = [] if args.skip_download else [("download", [])]
    steps.extend([("ingest", []), ("query", [args.question])])
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "last_run.txt").open("w", encoding="utf-8", buffering=1) as log:
        def emit(message):
            print(message, flush=True)
            log.write(message + "\n")

        emit(f"RAG started: {datetime.now(timezone.utc).isoformat()}")
        emit(f"Question: {args.question}")
        for module, arguments in steps:
            emit(f"RAG: {module}")
            with subprocess.Popen(
                [sys.executable, "-u", "-m", f"beyond_eta_rag.{module}", *arguments],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
            ) as process:
                for line in process.stdout:
                    emit(line.rstrip("\n"))
            emit(f"RAG: {module} exited with code {process.returncode}")
            if process.returncode:
                raise SystemExit(process.returncode)
        emit(f"RAG completed: {datetime.now(timezone.utc).isoformat()}")
    if args.serve:
        from .serve import main as serve
        serve()
