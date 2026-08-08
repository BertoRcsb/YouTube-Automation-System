from datetime import datetime
from uuid import UUID, uuid4


class Analytics:
    """Video analytics and performance metrics."""

    def __init__(
        self,
        video_id: UUID,
        views: int = 0,
        likes: int = 0,
        comments: int = 0,
        shares: int = 0,
        watch_time_hours: float = 0.0,
        avg_view_duration_seconds: float = 0.0,
        ctr: float = 0.0,
        id: UUID | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ):
        self.id = id or uuid4()
        self.video_id = video_id
        self.views = views
        self.likes = likes
        self.comments = comments
        self.shares = shares
        self.watch_time_hours = watch_time_hours
        self.avg_view_duration_seconds = avg_view_duration_seconds
        self.ctr = ctr
        self.created_at = created_at or datetime.utcnow()
        self.updated_at = updated_at or datetime.utcnow()

    def engagement_rate(self) -> float:
        """Calculate engagement rate (likes + comments) / views."""
        if self.views == 0:
            return 0.0
        return (self.likes + self.comments) / self.views * 100

    def update_metrics(
        self,
        views: int,
        likes: int,
        comments: int,
        shares: int,
        watch_time_hours: float,
        avg_view_duration_seconds: float,
        ctr: float,
    ) -> None:
        """Update analytics metrics."""
        self.views = views
        self.likes = likes
        self.comments = comments
        self.shares = shares
        self.watch_time_hours = watch_time_hours
        self.avg_view_duration_seconds = avg_view_duration_seconds
        self.ctr = ctr
        self.updated_at = datetime.utcnow()

    def __eq__(self, other) -> bool:
        if isinstance(other, Analytics):
            return self.id == other.id
        return False

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return (
            f"Analytics(id={self.id}, video_id={self.video_id}, "
            f"views={self.views}, engagement={self.engagement_rate():.2f}%)"
        )
