from datetime import UTC, datetime
from uuid import UUID, uuid4


class RenderedVideoAsset:
    """Represents a rendered video file with full metadata."""

    def __init__(
        self,
        video_id: UUID,
        file_path: str,
        duration_seconds: float,
        width: int,
        height: int,
        codec_video: str,
        codec_audio: str,
        entity_id: UUID | None = None,
        created_at: datetime | None = None,
    ):
        if duration_seconds <= 0:
            raise ValueError("Duration must be positive")
        if width <= 0 or height <= 0:
            raise ValueError("Resolution must be positive")

        self.id = entity_id or uuid4()
        self.video_id = video_id
        self.file_path = file_path
        self.duration_seconds = duration_seconds
        self.width = width
        self.height = height
        self.codec_video = codec_video
        self.codec_audio = codec_audio
        self.created_at = created_at or datetime.now(UTC)

    def resolution_str(self) -> str:
        """Return resolution as 'WIDTHxHEIGHT' string."""
        return f"{self.width}x{self.height}"

    def is_4k(self) -> bool:
        """Check if video is 4K (≥3840x2160)."""
        return self.width >= 3840 and self.height >= 2160

    def __eq__(self, other) -> bool:
        if isinstance(other, RenderedVideoAsset):
            return self.id == other.id
        return False

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return (
            f"RenderedVideoAsset(id={self.id}, video_id={self.video_id}, "
            f"duration={self.duration_seconds:.2f}s, resolution={self.resolution_str()}, "
            f"codec={self.codec_video})"
        )
