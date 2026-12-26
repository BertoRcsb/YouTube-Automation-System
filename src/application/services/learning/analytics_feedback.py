"""
Analytics feedback module for tracking post-publication metrics across fixed time windows.

Collects metrics in 24h, 7d, and 28d windows as per T04 master plan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from src.domain.value_objects.observed_value import ObservedValue

MetricWindow = Literal["24h", "7d", "28d"]


@dataclass(frozen=True)
class MetricSnapshot:
    """
    Immutable snapshot of a metric value within a specific time window.

    Invariants:
    - metric_name must not be empty
    - window must be one of: "24h", "7d", "28d"
    - value is an ObservedValue with complete provenance
    - collected_at must be timezone-aware
    """

    metric_name: str
    window: MetricWindow
    value: ObservedValue
    collected_at: datetime

    def __post_init__(self) -> None:
        """Validate all fields after initialization."""
        if not self.metric_name or not self.metric_name.strip():
            raise ValueError("metric_name must not be empty")

        if self.collected_at.tzinfo is None:
            raise ValueError("collected_at must be timezone-aware")


@dataclass(frozen=True)
class PublicationFeedback:
    """
    Immutable collection of metric snapshots for a published video.

    Tracks metrics across predefined time windows (24h, 7d, 28d) to enable
    pattern learning and schedule optimization.

    Invariants:
    - video_id must not be empty
    - snapshots is an immutable tuple of MetricSnapshot objects
    """

    video_id: str
    snapshots: tuple[MetricSnapshot, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        """Validate all fields after initialization."""
        if not self.video_id or not self.video_id.strip():
            raise ValueError("video_id must not be empty")


def windows_collected(feedback: PublicationFeedback) -> frozenset[MetricWindow]:
    """
    Return the set of metric windows for which at least one non-UNAVAILABLE snapshot exists.

    Args:
        feedback: PublicationFeedback instance to analyze

    Returns:
        frozenset of MetricWindow values that have available metrics
    """
    windows: set[MetricWindow] = set()

    for snapshot in feedback.snapshots:
        if snapshot.value.status != "UNAVAILABLE":
            windows.add(snapshot.window)

    return frozenset(windows)


def is_feedback_complete(feedback: PublicationFeedback) -> bool:
    """
    Check if all three metric windows (24h, 7d, 28d) have at least one non-UNAVAILABLE snapshot.

    Args:
        feedback: PublicationFeedback instance to check

    Returns:
        True if all three windows are present in windows_collected, False otherwise
    """
    required_windows: set[MetricWindow] = {"24h", "7d", "28d"}
    return required_windows.issubset(windows_collected(feedback))


def snapshots_for_window(
    feedback: PublicationFeedback,
    window: MetricWindow,
) -> tuple[MetricSnapshot, ...]:
    """
    Filter snapshots for a specific metric window.

    Args:
        feedback: PublicationFeedback instance to filter
        window: The MetricWindow to filter by

    Returns:
        tuple of MetricSnapshot objects matching the specified window
    """
    return tuple(snapshot for snapshot in feedback.snapshots if snapshot.window == window)
