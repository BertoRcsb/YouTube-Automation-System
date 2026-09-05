from typing import Protocol

from src.domain.value_objects.content_identity import ContentIdentity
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


class ValueSignal:
    """Classification of content value at a specific timestamp."""

    # Positive value signals indicate engaging/valuable content
    POSITIVE_SIGNALS = {
        "ACTION": "Direct gameplay action or fast-paced movement",
        "SOCIAL_INTERACTION": "Player interaction, teamwork, or communication",
        "FUNNY": "Humorous moment or unexpected comedic content",
        "TACTICAL_DIALOGUE": "Callouts, planning, or strategic communication",
        "STORY_PROGRESS": "Narrative or objective progression",
        "TENSION": "Suspenseful or high-stakes moment",
        "SURPRISE": "Unexpected event or plot twist",
        "PAYOFF": "Culmination of built-up expectation",
        "INFORMATION": "Educational or explanatory content",
    }

    # Negative value signals indicate dead time or filler content
    NEGATIVE_SIGNALS = {
        "DEAD_TIME": "Low-activity or filler content",
        "LOADING": "Loading screen or transition",
        "MENU": "Menu navigation or UI interaction",
        "LONG_RESPAWN": "Extended respawn/cooldown period",
        "USELESS_TRAVEL": "Travel/traversal with no narrative or tactical value",
        "REPETITION": "Repeated gameplay or content",
        "SILENCE": "Silent or low-audio moments",
        "SILENCE_WITHOUT_CONTEXT": "Prolonged silence with no accompanying context or action",
        "NO_PROGRESS": "Extended period with no tactical or story progression",
    }

    ALL_SIGNALS = {**POSITIVE_SIGNALS, **NEGATIVE_SIGNALS}

    def __init__(
        self,
        timestamp: "Timestamp",
        signal_type: str,
        confidence: float = 0.0,
        description: str = "",
    ):
        if signal_type not in self.ALL_SIGNALS:
            raise ValueError(f"Unknown signal type: {signal_type}")
        self.timestamp = timestamp
        self.signal_type = signal_type
        self.confidence = confidence
        self.description = description

    @property
    def is_positive(self) -> bool:
        """Check if this is a positive value signal."""
        return self.signal_type in self.POSITIVE_SIGNALS

    @property
    def is_negative(self) -> bool:
        """Check if this is a negative value signal."""
        return self.signal_type in self.NEGATIVE_SIGNALS


class VideoAnalysisResult:
    def __init__(
        self,
        key_moments: list[KeyMoment],
        pacing_issues: list[PacingIssue],
        engagement_score: float,
        recommendations: list[str],
        capability: str = "AVAILABLE",
        scenes: list[dict] | None = None,
        value_signals: list[ValueSignal] | None = None,
        identity: ContentIdentity | None = None,
    ):
        self.key_moments = key_moments
        self.pacing_issues = pacing_issues
        self.engagement_score = engagement_score
        self.recommendations = recommendations
        self.capability = capability
        self.scenes = scenes or []
        self.value_signals = value_signals or []
        self.identity = identity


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
