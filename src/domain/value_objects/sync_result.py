from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass
class SyncResult:
    """Result of YouTube channel sync operation."""

    channel_id: UUID
    channel_title: str
    videos_found: int
    created: int
    updated: int
    unchanged: int
    failed: int
    pages_fetched: int
    started_at: datetime
    finished_at: datetime
    error_message: str | None = None
    errors: list[dict] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """Whether sync completed without errors."""
        return self.error_message is None and self.failed == 0

    @property
    def processed(self) -> int:
        """Total videos processed (created + updated + unchanged)."""
        return self.created + self.updated + self.unchanged

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "channel_id": str(self.channel_id),
            "channel_title": self.channel_title,
            "videos_found": self.videos_found,
            "created": self.created,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "failed": self.failed,
            "pages_fetched": self.pages_fetched,
            "processed": self.processed,
            "success": self.success,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "duration_seconds": (
                self.finished_at - self.started_at
            ).total_seconds(),
        }
