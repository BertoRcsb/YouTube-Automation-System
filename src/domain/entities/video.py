from datetime import UTC, datetime
from uuid import UUID, uuid4

from src.domain.enums.video_status import VideoStatus
from src.domain.value_objects.title import Title
from src.domain.value_objects.video_id import VideoId


class Video:
    def __init__(
        self,
        channel_id: UUID,
        youtube_video_id: str,
        title: Title,
        source: str = "youtube",
        game: str | None = None,
        entity_id: UUID | None = None,
        description: str | None = None,
        duration_seconds: float | None = None,
        status: VideoStatus = VideoStatus.IMPORTED,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ):
        self.id = VideoId(entity_id or uuid4())
        self.channel_id = channel_id
        self.youtube_video_id = youtube_video_id
        self.title = title
        self.source = source
        self.game = game
        self.description = description
        self.duration_seconds = duration_seconds
        self.status = status
        self.created_at = created_at or datetime.now(UTC)
        self.updated_at = updated_at or datetime.now(UTC)

    def mark_as_analyzing(self) -> None:
        if self.status == VideoStatus.IMPORTED:
            self.status = VideoStatus.ANALYZING
            self.updated_at = datetime.now(UTC)

    def mark_as_analyzed(self) -> None:
        if self.status == VideoStatus.ANALYZING:
            self.status = VideoStatus.ANALYZED
            self.updated_at = datetime.now(UTC)

    def mark_as_ready(self) -> None:
        if self.status == VideoStatus.ANALYZED:
            self.status = VideoStatus.READY
            self.updated_at = datetime.now(UTC)

    def __eq__(self, other) -> bool:
        if isinstance(other, Video):
            return self.id == other.id
        return False

    def __hash__(self) -> int:
        return hash(self.id.value)

    def __repr__(self) -> str:
        return f"Video(id={self.id}, youtube_video_id={self.youtube_video_id}, title={self.title})"
