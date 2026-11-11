"""Unit tests for snapshot.py: the data-versioning guarantees."""
import hashlib
import json

import pandas as pd

from beyond_eta_data.snapshot import (file_sha256, make_snapshot_id, mark_latest, snapshot_exists,
                                      write_snapshot)

SOURCES = [{"file": "a.csv", "sha256": "aaa"}, {"file": "b.csv", "sha256": "bbb"}]
SETTINGS = {"routes": ["1", "66"], "year": "2025"}


def test_file_sha256_matches_hashlib(tmp_path):
    p = tmp_path / "f.csv"
    p.write_bytes(b"hello")
    assert file_sha256(p) == hashlib.sha256(b"hello").hexdigest()


def test_same_inputs_give_same_id_in_any_file_order():
    assert (make_snapshot_id(SOURCES, SETTINGS, 1, "code")
            == make_snapshot_id(SOURCES[::-1], SETTINGS, 1, "code"))


def test_any_changed_input_gives_a_new_id():
    base = make_snapshot_id(SOURCES, SETTINGS, 1, "code")
    changed_file = [{"file": "a.csv", "sha256": "zzz"}, SOURCES[1]]
    assert make_snapshot_id(changed_file, SETTINGS, 1, "code") != base
    assert make_snapshot_id(SOURCES, {"routes": ["1"], "year": "2025"}, 1, "code") != base
    assert make_snapshot_id(SOURCES, SETTINGS, 2, "code") != base  # cleaning rules changed
    assert make_snapshot_id(SOURCES, SETTINGS, 1, "edited") != base  # clean.py edited, same version


def test_snapshot_without_manifest_counts_as_missing(tmp_path):
    (tmp_path / "abc123").mkdir()  # e.g. a run that crashed before writing the manifest
    assert not snapshot_exists(tmp_path, "abc123")


def test_snapshot_without_data_file_counts_as_missing(tmp_path):
    out = write_snapshot(pd.DataFrame({"route": ["66"]}), tmp_path, {"snapshot_id": "abc123"})
    (out / "stop_events.parquet").unlink()  # e.g. deleted by hand
    assert not snapshot_exists(tmp_path, "abc123")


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
