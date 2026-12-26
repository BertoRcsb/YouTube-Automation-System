"""Tests for the unified JSONL snapshot store (Phase 7)."""

from __future__ import annotations

import json

import pytest

from src.infrastructure.analysis.snapshot_store import append_snapshot, read_snapshots

pytestmark = pytest.mark.unit


def test_append_snapshot_writes_valid_jsonl_with_schema_version(tmp_path):
    path = append_snapshot(tmp_path, "vid1", {"views": 10}, source="analytics_api")

    assert path.exists()
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["schema_version"] == 2
    assert row["source"] == "analytics_api"
    assert "ts" in row
    assert row["views"] == 10


def test_append_snapshot_preserves_existing_ts():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        path = append_snapshot(
            tmp_path, "vid1", {"ts": "2024-01-01T00:00:00+00:00", "views": 1}, source="data_api"
        )
        row = json.loads(path.read_text(encoding="utf-8").strip())
        assert row["ts"] == "2024-01-01T00:00:00+00:00"


def test_append_snapshot_derives_ts_from_collected_at(tmp_path):
    path = append_snapshot(
        tmp_path,
        "vid1",
        {"collected_at": "2024-02-02T00:00:00+00:00", "views": 5},
        source="analytics_api",
    )
    row = json.loads(path.read_text(encoding="utf-8").strip())
    assert row["ts"] == "2024-02-02T00:00:00+00:00"
    assert row["collected_at"] == "2024-02-02T00:00:00+00:00"


def test_read_snapshots_missing_file_returns_empty_list(tmp_path):
    assert read_snapshots(tmp_path, "nonexistent") == []


def test_read_snapshots_mixed_v1_v2_and_does_not_mutate_file(tmp_path):
    out_dir = tmp_path / "analytics" / "vid1"
    out_dir.mkdir(parents=True)
    snapshots_file = out_dir / "snapshots.jsonl"

    v1_row = {"collected_at": "2024-01-01T00:00:00+00:00", "views": 1}
    v2_row = {
        "ts": "2024-01-02T00:00:00+00:00",
        "views": 2,
        "schema_version": 2,
        "source": "analytics_api",
    }

    content = json.dumps(v1_row) + "\n" + json.dumps(v2_row) + "\n"
    snapshots_file.write_text(content, encoding="utf-8")
    original_bytes = snapshots_file.read_bytes()

    rows = read_snapshots(tmp_path, "vid1")

    assert len(rows) == 2
    assert rows[0]["schema_version"] == 1
    assert rows[0]["source"] == "unknown"
    assert rows[0]["ts"] == "2024-01-01T00:00:00+00:00"
    assert rows[1]["schema_version"] == 2
    assert rows[1]["ts"] == "2024-01-02T00:00:00+00:00"

    # File must not be rewritten by read_snapshots
    assert snapshots_file.read_bytes() == original_bytes


def test_read_snapshots_skips_malformed_lines(tmp_path):
    out_dir = tmp_path / "analytics" / "vid1"
    out_dir.mkdir(parents=True)
    snapshots_file = out_dir / "snapshots.jsonl"

    valid_row_1 = {
        "ts": "2024-01-01T00:00:00+00:00",
        "views": 1,
        "schema_version": 2,
        "source": "data_api",
    }
    valid_row_2 = {
        "ts": "2024-01-03T00:00:00+00:00",
        "views": 3,
        "schema_version": 2,
        "source": "data_api",
    }

    content = (
        json.dumps(valid_row_1) + "\n" + "{not valid json!!\n" + json.dumps(valid_row_2) + "\n"
    )
    snapshots_file.write_text(content, encoding="utf-8")

    rows = read_snapshots(tmp_path, "vid1")

    assert len(rows) == 2
    assert rows[0]["views"] == 1
    assert rows[1]["views"] == 3
