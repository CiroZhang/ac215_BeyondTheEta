"""Versioned snapshots: a Parquet file plus a manifest describing exactly what made it.

A snapshot ID is a hash of the raw files, the settings and the cleaning version, so the
same inputs always give the same ID and any change gives a new one.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def file_sha256(path: Path) -> str:
    """Fingerprint a file, reading it in 1 MB blocks so large CSVs fit in memory."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def make_snapshot_id(sources: list[dict], settings: dict, cleaning_version: int) -> str:
    key = json.dumps({"sources": sorted(s["sha256"] for s in sources),
                      "settings": settings,
                      "cleaning_version": cleaning_version}, sort_keys=True)
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def snapshot_exists(processed_dir: Path, snapshot_id: str) -> bool:
    # the manifest is written last, so its presence means the snapshot is complete
    return (processed_dir / snapshot_id / "manifest.json").exists()


def write_snapshot(df: pd.DataFrame, processed_dir: Path, manifest: dict) -> Path:
    out = processed_dir / manifest["snapshot_id"]
    out.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out / "stop_events.parquet", index=False)
    manifest["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    manifest["columns"] = list(df.columns)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return out


def mark_latest(processed_dir: Path, snapshot_id: str) -> None:
    """Point downstream containers at this snapshot."""
    (processed_dir / "LATEST").write_text(snapshot_id + "\n")
