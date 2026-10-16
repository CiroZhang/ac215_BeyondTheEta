"""Shared storage location for local and Docker runs."""

import os
from pathlib import Path

DATA = Path(os.environ.get("RAG_DATA_DIR", Path(__file__).resolve().parents[2] / "data"))
COLLECTION = "construction"
