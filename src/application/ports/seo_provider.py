from dataclasses import dataclass
from typing import Protocol


@dataclass
class SeoGenerationResult:
    """Result of SEO analysis and generation."""

    title_candidates: list[str]
    description: str
    tags: list[str]
    hashtags: list[str]
    keywords: list[str]
    search_intent: str
    seo_score: float | None  # None if VIDEO_WATCH data not available
    competition_info: dict
    recommendations: list[str]


class SeoProvider(Protocol):
    """Interface for SEO analysis and generation."""

    async def generate_seo(
        self,
        title: str,
        transcript: str,
        metadata: dict,
        analysis: dict | None = None,
    ) -> SeoGenerationResult:
        """
        Generate SEO metadata for a video.

        Args:
            title: Original video title
            transcript: Video transcript or content description
            metadata: Video metadata (duration, game, channel, etc)
            analysis: Optional analysis results (key moments, pacing, etc)

        Returns:
            SeoGenerationResult with optimized metadata
        """
        ...

    async def analyze_competition(
        self,
        keywords: list[str],
        game: str | None = None,
    ) -> dict:
        """
        Analyze competitive landscape for keywords.

        Args:
            keywords: Keywords to analyze
            game: Game genre for context

        Returns:
            Competition analysis data
        """
        ...
