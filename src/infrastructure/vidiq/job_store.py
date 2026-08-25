from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)

TERMINAL_STATUSES = {"COMPLETED", "FAILED", "EXPIRED"}


@dataclass(slots=True)
class VidIQJobRecord:
    """Persistent record of a paid asynchronous vidIQ job.

    Guarantees paid-submit idempotency: a retry or poll timeout must
    reuse the recorded provider_job_id, never resubmit.
    """

    youtube_video_id: str
    tool: str
    provider_job_id: str | None = None
    status: str = "SUBMITTED"
    submitted_at: str | None = None
    completed_at: str | None = None
    credits: float | None = None
    result: dict | None = None
    refunded: bool = False

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES


class VidIQJobStore:
    """File-based job persistence under the shared storage volume."""

    def __init__(self, storage_path: str | None = None):
        base: str = storage_path or os.getenv("STORAGE_PATH") or "./storage"
        self._dir = Path(base) / "vidiq_jobs"

    def find(self, youtube_video_id: str, tool: str) -> VidIQJobRecord | None:
        path = self._path(youtube_video_id, tool)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
            return VidIQJobRecord(**data)
        except (json.JSONDecodeError, TypeError):
            logger.warning("vidiq_job_record_corrupt", path=str(path))
            return None

    def find_reusable(self, youtube_video_id: str, tool: str) -> VidIQJobRecord | None:
        """Return an existing job unless it terminally failed/expired."""
        record = self.find(youtube_video_id, tool)
        if record is None:
            return None
        if record.status in {"FAILED", "EXPIRED"}:
            return None
        return record

    def record_submission(
        self,
        youtube_video_id: str,
        tool: str,
        provider_job_id: str | None,
        credit_cost: float | None = None,
    ) -> VidIQJobRecord:
        record = VidIQJobRecord(
            youtube_video_id=youtube_video_id,
            tool=tool,
            provider_job_id=provider_job_id,
            status="SUBMITTED",
            submitted_at=datetime.now(UTC).isoformat(),
            credits=credit_cost,
        )
        self.save(record)
        return record

    def save(self, record: VidIQJobRecord) -> None:
        path = self._path(record.youtube_video_id, record.tool)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(record), indent=2, default=str))

    def mark_completed(
        self,
        record: VidIQJobRecord,
        result: dict | None,
        credit_cost: float | None,
    ) -> None:
        record.status = "COMPLETED"
        record.completed_at = datetime.now(UTC).isoformat()
        record.result = result
        record.credits = credit_cost
        self.save(record)

    def mark_failed(
        self,
        record: VidIQJobRecord,
        status: str = "FAILED",
        *,
        result: dict | None = None,
        refunded: bool = False,
    ) -> None:
        record.status = status
        record.completed_at = datetime.now(UTC).isoformat()
        record.result = result
        record.refunded = refunded
        self.save(record)

    def archive_failed(self, youtube_video_id: str, tool: str) -> Path | None:
        """Archive, rather than delete, a failed paid job before explicit retry."""
        record = self.find(youtube_video_id, tool)
        if record is None or record.status not in {"FAILED", "EXPIRED"}:
            return None
        source = self._path(youtube_video_id, tool)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        target = source.with_name(f"{source.stem}.failed.{stamp}{source.suffix}")
        source.replace(target)
        return target

    def _path(self, youtube_video_id: str, tool: str) -> Path:
        safe_tool = tool.replace("/", "_")
        return self._dir / youtube_video_id / f"{safe_tool}.json"
