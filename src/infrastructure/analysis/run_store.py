from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)

STATUSES = {"QUEUED", "RUNNING", "BLOCKED", "COMPLETED", "FAILED"}
TERMINAL_STATUSES = {"BLOCKED", "COMPLETED", "FAILED"}

BLOCKERS = {
    "VIDIQ_AUTH_REQUIRED",
    "VIDIQ_CREDIT_APPROVAL_REQUIRED",
    "VIDIQ_CREDITS_INSUFFICIENT",
    "PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE",
    "VIDIQ_RUNTIME_INTEGRATION_REQUIRED",
    "VIDIQ_PAID_JOB_RETRY_REQUIRED",
    "NO_CONTENT_ANALYSIS_AVAILABLE",
}


@dataclass(slots=True)
class AnalysisRun:
    youtube_video_id: str
    internal_video_id: str
    source: str
    run_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "QUEUED"
    blocker: str | None = None
    error: str | None = None
    sections: dict = field(default_factory=dict)
    evidence_path: str | None = None
    artifacts: dict = field(default_factory=dict)
    credits_used: float = 0.0
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES


class AnalysisRunStore:
    """Minimal persistent AnalysisRun mechanism on the shared storage volume."""

    def __init__(self, storage_path: str | None = None):
        base: str = storage_path or os.getenv("STORAGE_PATH") or "./storage"
        self._dir = Path(base) / "analysis_runs"

    def create(self, youtube_video_id: str, internal_video_id: str, source: str) -> AnalysisRun:
        run = AnalysisRun(
            youtube_video_id=youtube_video_id,
            internal_video_id=internal_video_id,
            source=source,
        )
        self.save(run)
        return run

    def save(self, run: AnalysisRun) -> None:
        if run.status not in STATUSES:
            raise ValueError(f"Invalid AnalysisRun status: {run.status}")
        if run.blocker is not None and run.blocker not in BLOCKERS:
            raise ValueError(f"Invalid AnalysisRun blocker: {run.blocker}")
        run.updated_at = datetime.now(UTC).isoformat()
        run_dir = self._dir / run.youtube_video_id
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / f"{run.run_id}.json"
        path.write_text(json.dumps(asdict(run), indent=2, default=str))
        (run_dir / "latest.json").write_text(json.dumps({"run_id": run.run_id}))

    def get(self, youtube_video_id: str, run_id: str) -> AnalysisRun | None:
        path = self._dir / youtube_video_id / f"{run_id}.json"
        if not path.exists():
            return None
        try:
            return AnalysisRun(**json.loads(path.read_text()))
        except (json.JSONDecodeError, TypeError):
            logger.warning("analysis_run_corrupt", path=str(path))
            return None

    def latest(self, youtube_video_id: str) -> AnalysisRun | None:
        pointer = self._dir / youtube_video_id / "latest.json"
        if not pointer.exists():
            return None
        try:
            run_id = json.loads(pointer.read_text())["run_id"]
        except (json.JSONDecodeError, KeyError):
            return None
        return self.get(youtube_video_id, run_id)

    def mark_running(self, run: AnalysisRun) -> None:
        run.status = "RUNNING"
        run.blocker = None
        self.save(run)

    def mark_blocked(self, run: AnalysisRun, blocker: str, error: str | None = None) -> None:
        run.status = "BLOCKED"
        run.blocker = blocker
        run.error = error
        self.save(run)

    def mark_completed(self, run: AnalysisRun) -> None:
        run.status = "COMPLETED"
        run.blocker = None
        self.save(run)

    def mark_failed(self, run: AnalysisRun, error: str) -> None:
        run.status = "FAILED"
        run.error = error
        self.save(run)

    def run_dir(self, run: AnalysisRun) -> Path:
        return self._dir / run.youtube_video_id / run.run_id
