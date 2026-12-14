"""Unit tests for snapshot.py: the data-versioning guarantees."""
import hashlib
import json

import pandas as pd

from beyond_eta_data.snapshot import file_sha256, make_snapshot_id, mark_latest, snapshot_exists, write_snapshot

SOURCES = [{"file": "a.csv", "sha256": "aaa"}, {"file": "b.csv", "sha256": "bbb"}]
SETTINGS = {"routes": ["1", "66"], "year": "2025"}


# What it checks: file_sha256 gives the same hash as hashlib's sha256 for the file's bytes.
# Why it matters: a wrong hash would break snapshot ids, so changed raw data might not make a new snapshot.
def test_file_sha256_matches_hashlib(tmp_path):
    p = tmp_path / "f.csv"
    p.write_bytes(b"hello")
    assert file_sha256(p) == hashlib.sha256(b"hello").hexdigest()


# What it checks: the same sources, settings and code give the same snapshot id, in any file order.
# Why it matters: otherwise identical data would get a new id and the pipeline would redo work and retrain for nothing.
def test_same_inputs_give_same_id_in_any_file_order():
    assert (make_snapshot_id(SOURCES, SETTINGS, 1, "code")
            == make_snapshot_id(SOURCES[::-1], SETTINGS, 1, "code"))


# What it checks: changing a file hash, the settings, the cleaning version or clean.py itself gives a new snapshot id.
# Why it matters: otherwise changed data or rules would reuse an old snapshot and the model would train on stale data.
def test_any_changed_input_gives_a_new_id():
    base = make_snapshot_id(SOURCES, SETTINGS, 1, "code")
    changed_file = [{"file": "a.csv", "sha256": "zzz"}, SOURCES[1]]
    assert make_snapshot_id(changed_file, SETTINGS, 1, "code") != base
    assert make_snapshot_id(SOURCES, {"routes": ["1"], "year": "2025"}, 1, "code") != base
    assert make_snapshot_id(SOURCES, SETTINGS, 2, "code") != base  # cleaning rules changed
    assert make_snapshot_id(SOURCES, SETTINGS, 1, "edited") != base  # clean.py edited, same version


# What it checks: a snapshot folder with no manifest (e.g. a crashed run) doesn't count as existing.
# Why it matters: a half-written snapshot would be skipped as done and the model would read incomplete data.
def test_snapshot_without_manifest_counts_as_missing(tmp_path):
    (tmp_path / "abc123").mkdir()  # e.g. a run that crashed before writing the manifest
    assert not snapshot_exists(tmp_path, "abc123")


# What it checks: a snapshot whose stop_events.parquet was deleted doesn't count as existing.
# Why it matters: the pipeline would skip rebuilding it and training would fail on a missing file.
def test_snapshot_without_data_file_counts_as_missing(tmp_path):
    out = write_snapshot(pd.DataFrame({"route": ["66"]}), tmp_path, {"snapshot_id": "abc123"})
    (out / "stop_events.parquet").unlink()  # e.g. deleted by hand
    assert not snapshot_exists(tmp_path, "abc123")


# What it checks: write_snapshot saves the data and a manifest, and mark_latest points LATEST at it.
# Why it matters: the model step reads LATEST to find its data; a bad pointer would train on the wrong snapshot.
def test_write_snapshot_then_exists_and_latest(tmp_path):
    df = pd.DataFrame({"route": ["66"], "delay_min": [2.5]})
    out = write_snapshot(df, tmp_path, {"snapshot_id": "abc123"})
    mark_latest(tmp_path, "abc123")

    assert snapshot_exists(tmp_path, "abc123")
    assert (tmp_path / "LATEST").read_text().strip() == "abc123"
    assert pd.read_parquet(out / "stop_events.parquet").equals(df)
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["columns"] == ["route", "delay_min"]
    assert "created_at" in manifest
