from typing import Protocol

from src.domain.value_objects.timestamp import Timestamp


class KeyMoment:
    def __init__(
        self,
        timestamp: Timestamp,
        moment_type: str,
        description: str,
        confidence: float = 0.0,
    ):
        self.timestamp = timestamp
        self.moment_type = moment_type
        self.description = description
        self.confidence = confidence


class PacingIssue:
    def __init__(
        self,
        start: Timestamp,
        end: Timestamp,
        issue_type: str,
        severity: float = 0.0,
    ):
        self.start = start
        self.end = end
        self.issue_type = issue_type
        self.severity = severity


class VideoAnalysisResult:
    def __init__(
        self,
        key_moments: list[KeyMoment],
        pacing_issues: list[PacingIssue],
        engagement_score: float,
        recommendations: list[str],
        capability: str = "AVAILABLE",
        scenes: list[dict] | None = None,
    ):
        self.key_moments = key_moments
        self.pacing_issues = pacing_issues
        self.engagement_score = engagement_score
        self.recommendations = recommendations
        self.capability = capability
        self.scenes = scenes or []


class AiProvider(Protocol):
    """Interface for AI-based video analysis."""

    async def analyze_video(
        self,
        transcript: str,
        metadata: dict,
        frames_analysis: dict | None = None,
    ) -> VideoAnalysisResult:
        """
        Analyze video content using AI.

        Args:
            transcript: Video transcript text
            metadata: Video metadata (title, description, game, etc)
            frames_analysis: Optional analysis of extracted frames

        Returns:
            VideoAnalysisResult with identified moments, issues, and recommendations
        """
        ...
