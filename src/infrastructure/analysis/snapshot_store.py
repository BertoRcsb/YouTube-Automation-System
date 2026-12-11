"""Unified JSONL snapshot sink/reader for per-video analytics history.

This is a drop-in sink that future integration work will point the two existing
snapshot writers at (`pipeline_commands.py`'s `_snapshot` helper, which writes
`{'ts','views','likes','comments','privacy_status'}`, and
`collect_analytics.py`'s `CollectMetricsUseCase._write_snapshot_jsonl`, which writes
`{'collected_at','video_id','period_start','period_end','views','impressions','ctr',
'avg_view_duration_s','avg_view_pct','watch_time_min','subs_gained','traffic_sources',
'retention_curve','extra'}`). This module does not modify either writer; it only
provides a correctly tested, standalone utility for appending/reading normalized rows.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import structlog

logger = structlog.get_logger(__name__)


def _snapshots_path(storage_root: str | Path, video_id: str) -> Path:
    return Path(storage_root) / "analytics" / video_id / "snapshots.jsonl"


def append_snapshot(
    storage_root: str | Path,
    video_id: str,
    snapshot: dict[str, Any],
    *,
    source: Literal["data_api", "analytics_api"],
) -> Path:
    """Append a normalized JSON line to storage_root/analytics/<video_id>/snapshots.jsonl.

    The written record is the input snapshot plus 'schema_version': 2 and 'source'.
    If the input snapshot does not already have a 'ts' key, one is generated from
    'collected_at' (if present) or the current UTC time, and set as a top-level 'ts'
    key without removing any original field.
    """
    path = _snapshots_path(storage_root, video_id)
    path.parent.mkdir(parents=True, exist_ok=True)

    record = dict(snapshot)
    if "ts" not in record:
        if "collected_at" in record:
            collected_at = record["collected_at"]
            record["ts"] = (
                collected_at.isoformat() if hasattr(collected_at, "isoformat") else collected_at
            )
        else:
            record["ts"] = datetime.now(UTC).isoformat()

    record["schema_version"] = 2
    record["source"] = source

    # Ensure JSON-serializable (datetimes etc.)
    serializable_record = json.loads(json.dumps(record, default=str))

    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(serializable_record) + "\n")

    return path


def read_snapshots(storage_root: str | Path, video_id: str) -> list[dict[str, Any]]:
    """Read and parse every JSON line from storage_root/analytics/<video_id>/snapshots.jsonl.

    Missing file -> []. Malformed individual lines are skipped (with a warning log).
    Rows missing 'schema_version' (pre-existing v1 rows from either legacy writer) are
    normalized in-memory only (not rewritten to disk): schema_version defaults to 1,
    'source' defaults to 'unknown' if absent, and 'collected_at' is copied to 'ts' if
    'ts' is absent but 'collected_at' is present.
    """
    path = _snapshots_path(storage_root, video_id)
    if not path.exists():
        return []

    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_num, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                logger.warning(
                    "snapshot_store_malformed_line",
                    video_id=video_id,
                    line_num=line_num,
                )
                continue

            if "schema_version" not in row:
                row = dict(row)
                row["schema_version"] = 1
                row.setdefault("source", "unknown")
                if "ts" not in row and "collected_at" in row:
                    row["ts"] = row["collected_at"]

            rows.append(row)

    return rows
