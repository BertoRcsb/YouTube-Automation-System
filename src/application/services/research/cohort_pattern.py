"""Cohort pattern classification for T03 — Evidence and factual research.

This module implements deterministic classification rules for video patterns
across competitor channels, ensuring no external pattern is labeled "repeated"
without at least 5 comparable videos from 3 independent channels. It also
rejects unavailable competitor metrics (CTR, retention, etc.) that cannot
be obtained from public sources.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, TypedDict, Unpack


@dataclass(frozen=True)
class CohortVideoSample:
    """A single video sample from a cohort research pass.

    Attributes:
        channel_id: YouTube channel ID.
        video_id: YouTube video ID.
        market: Market identifier (e.g., "BR", "global"). Never mixed with other markets.
        game: Game title or identifier (e.g., "Arma Reforger"). Never mixed with other games.
        mode: Game mode if applicable (e.g., "PvP", "PvE"), or None if not relevant.
        format: Content format (e.g., "short", "long", "live"). Never mixed with other formats.
        metric_name: Name of the metric being measured (e.g., "views_per_hour", "likes").
        metric_value: Observed metric value.
    """

    channel_id: str
    video_id: str
    market: str
    game: str
    mode: str | None
    format: str
    metric_name: str
    metric_value: float


@dataclass(frozen=True)
class PatternClassification:
    """Result of pattern repetition classification.

    Attributes:
        status: Either "REPEATED" (pattern confirmed) or "INSUFFICIENT_DATA" (below threshold).
        sample_size: Total number of videos in the filtered subset.
        distinct_channel_count: Number of distinct channels in the filtered subset.
        market: Market that was classified.
        game: Game that was classified.
        format: Format that was classified.
        supporting_video_ids: Tuple of distinct video IDs from the filtered subset (sorted).
    """

    status: Literal["REPEATED", "INSUFFICIENT_DATA"]
    sample_size: int
    distinct_channel_count: int
    market: str
    game: str
    format: str
    supporting_video_ids: tuple[str, ...]


class CompetitorMetricNotPublicError(ValueError):
    """Raised when a competitor metric that is not publicly available is attempted.

    Metrics such as CTR, average view duration, average view percentage, and
    retention are not public for competitor channels and should never be
    estimated or recorded.
    """

    pass


_UNAVAILABLE_COMPETITOR_METRICS = {
    "ctr",
    "average_view_duration",
    "average_view_percentage",
    "retention",
}


def reject_unavailable_competitor_metric(metric_name: str) -> None:
    """Reject metrics that are not publicly available for competitor channels.

    Must be called before recording any CohortVideoSample from a competitor channel
    (i.e., a channel other than the user's own channel). This ensures no attempt
    is made to estimate or use unavailable data.

    Args:
        metric_name: Name of the metric to validate (case-insensitive).

    Raises:
        CompetitorMetricNotPublicError: If the metric is in the unavailable set.
    """
    if metric_name.lower() in _UNAVAILABLE_COMPETITOR_METRICS:
        raise CompetitorMetricNotPublicError(
            f"Metric '{metric_name}' is not publicly available for competitor channels. "
            f"Never estimate CTR, retention or view duration for external channels."
        )


class _FormatFilter(TypedDict):
    format: str


def _required_format(filters: _FormatFilter) -> str:
    if set(filters) != {"format"}:
        raise TypeError("expected exactly the keyword 'format'")
    return filters["format"]


def classify_pattern_repetition(
    samples: Sequence[CohortVideoSample],
    *,
    market: str,
    game: str,
    **filters: Unpack[_FormatFilter],
) -> PatternClassification:
    """Classify whether a pattern is repeated based on sample data.

    A pattern is considered "REPEATED" only when there are at least 5 distinct
    videos from at least 3 independent channels, all matching the specified
    market, game, and format. Otherwise, the classification is "INSUFFICIENT_DATA".

    Never mixes market, game, mode or format variants — each filter is exact.

    Args:
        samples: Sequence of video samples to analyze.
        market: Market filter (e.g., "BR", "global"). Only samples matching this market are counted.
        game: Game filter (e.g., "Arma Reforger"). Only samples matching this game are counted.
        format: Format filter (e.g., "short", "long", "live"). Only samples matching this format are counted.

    Returns:
        PatternClassification with status, sample_size, distinct_channel_count,
        market, game, format, and supporting_video_ids.
    """
    video_format = _required_format(filters)
    # Filter samples by exact market, game, and format
    filtered = [
        s for s in samples if s.market == market and s.game == game and s.format == video_format
    ]

    # Count distinct videos and channels
    distinct_videos = {s.video_id for s in filtered}
    distinct_channels = {s.channel_id for s in filtered}

    # Determine status
    video_count = len(distinct_videos)
    channel_count = len(distinct_channels)

    status: Literal["REPEATED", "INSUFFICIENT_DATA"] = (
        "REPEATED" if video_count >= 5 and channel_count >= 3 else "INSUFFICIENT_DATA"
    )

    # Sort video IDs for deterministic output
    supporting_video_ids = tuple(sorted(distinct_videos))

    return PatternClassification(
        status=status,
        sample_size=video_count,
        distinct_channel_count=channel_count,
        market=market,
        game=game,
        format=video_format,
        supporting_video_ids=supporting_video_ids,
    )


def build_own_cohort(
    samples: Sequence[CohortVideoSample],
    *,
    market: str,
    game: str,
    mode: str | None = None,
    **filters: Unpack[_FormatFilter],
) -> tuple[CohortVideoSample, ...]:
    """Return an equivalent-format cohort from the channel's own history.

    ``mode=None`` intentionally means both PvE and PvP; callers may request a
    specific mode when comparing like with like, but the default never silently
    discards either mode.
    """
    video_format = _required_format(filters)
    return tuple(
        s
        for s in samples
        if s.market == market
        and s.game == game
        and s.format == video_format
        and (mode is None or s.mode == mode)
    )
