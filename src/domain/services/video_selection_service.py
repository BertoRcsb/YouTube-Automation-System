from src.domain.entities.video import Video
from src.domain.enums.video_status import VideoStatus


class VideoSelectionService:
    """Business logic for selecting videos for processing."""

    @staticmethod
    def can_be_analyzed(video: Video) -> bool:
        """Check if video can be analyzed."""
        return video.status == VideoStatus.IMPORTED

    @staticmethod
    def filter_by_status(videos: list[Video], status: VideoStatus) -> list[Video]:
        """Filter videos by status."""
        return [v for v in videos if v.status == status]

    @staticmethod
    def filter_by_game(videos: list[Video], game: str) -> list[Video]:
        """Filter videos by game."""
        return [v for v in videos if v.game == game]

    @staticmethod
    def filter_analyzable(videos: list[Video]) -> list[Video]:
        """Filter videos that are ready for analysis."""
        return [v for v in videos if VideoSelectionService.can_be_analyzed(v)]
