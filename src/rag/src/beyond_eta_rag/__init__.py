"""Run construction download, ingestion, and a sample retrieval."""

import argparse
import subprocess
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-download", action="store_true", help="Use previously downloaded PDFs.")
    parser.add_argument("--question", default="Construction on Mount Auburn Street")
    args = parser.parse_args()
    steps = [] if args.skip_download else [("download", [])]
    steps.extend([("ingest", []), ("query", [args.question])])
    for module, arguments in steps:
        print(f"RAG: {module}", flush=True)
        result = subprocess.run([sys.executable, "-m", f"beyond_eta_rag.{module}", *arguments])
        if result.returncode:
            raise SystemExit(result.returncode)
