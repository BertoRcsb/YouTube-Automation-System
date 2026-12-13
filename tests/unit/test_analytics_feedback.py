"""
Unit tests for analytics_feedback module.

Tests cover metric snapshot validation, feedback completeness, and window filtering.
"""
import pytest
from datetime import datetime, timezone

from src.application.services.learning.analytics_feedback import (
    MetricSnapshot,
    PublicationFeedback,
    windows_collected,
    is_feedback_complete,
    snapshots_for_window,
)
from src.domain.value_objects.observed_value import ObservedValue, unavailable


class TestMetricSnapshot:
    """Tests for MetricSnapshot dataclass."""

    def test_metric_snapshot_valid(self):
        """Test creating a valid MetricSnapshot."""
        now = datetime.now(tz=timezone.utc)
        value = ObservedValue(status="MEASURED", value=100)
        snapshot = MetricSnapshot(
            metric_name="views",
            window="24h",
            value=value,
            collected_at=now,
        )
        assert snapshot.metric_name == "views"
        assert snapshot.window == "24h"
        assert snapshot.value.value == 100
        assert snapshot.collected_at == now

    def test_metric_snapshot_empty_name_raises(self):
        """Test that empty metric_name raises ValueError."""
        now = datetime.now(tz=timezone.utc)
        value = ObservedValue(status="MEASURED", value=100)
        with pytest.raises(ValueError, match="metric_name must not be empty"):
            MetricSnapshot(
                metric_name="",
                window="24h",
                value=value,
                collected_at=now,
            )

    def test_metric_snapshot_whitespace_name_raises(self):
        """Test that whitespace-only metric_name raises ValueError."""
        now = datetime.now(tz=timezone.utc)
        value = ObservedValue(status="MEASURED", value=100)
        with pytest.raises(ValueError, match="metric_name must not be empty"):
            MetricSnapshot(
                metric_name="   ",
                window="24h",
                value=value,
                collected_at=now,
            )

    def test_metric_snapshot_naive_datetime_raises(self):
        """Test that naive collected_at raises ValueError."""
        naive_now = datetime.now()  # no tzinfo
        value = ObservedValue(status="MEASURED", value=100)
        with pytest.raises(ValueError, match="collected_at must be timezone-aware"):
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=value,
                collected_at=naive_now,
            )

    def test_metric_snapshot_immutable(self):
        """Test that MetricSnapshot is frozen."""
        now = datetime.now(tz=timezone.utc)
        value = ObservedValue(status="MEASURED", value=100)
        snapshot = MetricSnapshot(
            metric_name="views",
            window="24h",
            value=value,
            collected_at=now,
        )
        with pytest.raises(AttributeError):
            snapshot.metric_name = "new_name"  # type: ignore


class TestPublicationFeedback:
    """Tests for PublicationFeedback dataclass."""

    def test_publication_feedback_valid_empty(self):
        """Test creating a valid PublicationFeedback with no snapshots."""
        feedback = PublicationFeedback(video_id="test_video_123")
        assert feedback.video_id == "test_video_123"
        assert feedback.snapshots == ()

    def test_publication_feedback_with_snapshots(self):
        """Test creating PublicationFeedback with snapshots."""
        now = datetime.now(tz=timezone.utc)
        snapshot1 = MetricSnapshot(
            metric_name="views",
            window="24h",
            value=ObservedValue(status="MEASURED", value=100),
            collected_at=now,
        )
        snapshot2 = MetricSnapshot(
            metric_name="ctr",
            window="7d",
            value=ObservedValue(status="MEASURED", value=0.05),
            collected_at=now,
        )
        feedback = PublicationFeedback(
            video_id="vid_456",
            snapshots=(snapshot1, snapshot2),
        )
        assert len(feedback.snapshots) == 2
        assert feedback.snapshots[0].metric_name == "views"
        assert feedback.snapshots[1].metric_name == "ctr"

    def test_publication_feedback_empty_video_id_raises(self):
        """Test that empty video_id raises ValueError."""
        with pytest.raises(ValueError, match="video_id must not be empty"):
            PublicationFeedback(video_id="")

    def test_publication_feedback_whitespace_video_id_raises(self):
        """Test that whitespace-only video_id raises ValueError."""
        with pytest.raises(ValueError, match="video_id must not be empty"):
            PublicationFeedback(video_id="   ")

    def test_publication_feedback_immutable(self):
        """Test that PublicationFeedback is frozen."""
        feedback = PublicationFeedback(video_id="vid_789")
        with pytest.raises(AttributeError):
            feedback.video_id = "new_vid"  # type: ignore


class TestWindowsCollected:
    """Tests for windows_collected function."""

    def test_windows_collected_all_available(self):
        """Test windows_collected with all windows having available metrics."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=ObservedValue(status="MEASURED", value=100),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="7d",
                value=ObservedValue(status="MEASURED", value=500),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="28d",
                value=ObservedValue(status="MEASURED", value=2000),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_all", snapshots=snapshots)
        result = windows_collected(feedback)
        assert result == {"24h", "7d", "28d"}

    def test_windows_collected_ignores_unavailable(self):
        """Test that windows_collected ignores UNAVAILABLE snapshots."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=ObservedValue(status="MEASURED", value=100),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="7d",
                value=unavailable(),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="28d",
                value=ObservedValue(status="MEASURED", value=2000),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_partial", snapshots=snapshots)
        result = windows_collected(feedback)
        # 7d should not be included because its value is UNAVAILABLE
        assert result == {"24h", "28d"}

    def test_windows_collected_empty_feedback(self):
        """Test windows_collected with empty snapshots."""
        feedback = PublicationFeedback(video_id="vid_empty")
        result = windows_collected(feedback)
        assert result == frozenset()

    def test_windows_collected_only_unavailable(self):
        """Test windows_collected when all snapshots are UNAVAILABLE."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=unavailable(),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="7d",
                value=unavailable(),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_unavail", snapshots=snapshots)
        result = windows_collected(feedback)
        assert result == frozenset()

    def test_windows_collected_derived_status(self):
        """Test that windows_collected includes DERIVED values."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="avg_view_duration",
                window="24h",
                value=ObservedValue(status="DERIVED", value=45.5),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_derived", snapshots=snapshots)
        result = windows_collected(feedback)
        assert "24h" in result


class TestIsFeedbackComplete:
    """Tests for is_feedback_complete function."""

    def test_is_feedback_complete_all_three_windows(self):
        """Test is_feedback_complete returns True with all three windows."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=ObservedValue(status="MEASURED", value=100),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="7d",
                value=ObservedValue(status="MEASURED", value=500),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="28d",
                value=ObservedValue(status="MEASURED", value=2000),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_complete", snapshots=snapshots)
        assert is_feedback_complete(feedback) is True

    def test_is_feedback_complete_missing_one_window(self):
        """Test is_feedback_complete returns False when one window is missing."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=ObservedValue(status="MEASURED", value=100),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="7d",
                value=ObservedValue(status="MEASURED", value=500),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_incomplete", snapshots=snapshots)
        assert is_feedback_complete(feedback) is False

    def test_is_feedback_complete_only_one_window(self):
        """Test is_feedback_complete returns False with only one window."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=ObservedValue(status="MEASURED", value=100),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_one", snapshots=snapshots)
        assert is_feedback_complete(feedback) is False

    def test_is_feedback_complete_empty_snapshots(self):
        """Test is_feedback_complete returns False with no snapshots."""
        feedback = PublicationFeedback(video_id="vid_empty")
        assert is_feedback_complete(feedback) is False

    def test_is_feedback_complete_unavailable_not_counted(self):
        """Test is_feedback_complete doesn't count UNAVAILABLE windows."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=ObservedValue(status="MEASURED", value=100),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="7d",
                value=unavailable(),
                collected_at=now,
            ),
            MetricSnapshot(
                metric_name="views",
                window="28d",
                value=ObservedValue(status="MEASURED", value=2000),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_unavail", snapshots=snapshots)
        # 7d is unavailable, so only 24h and 28d count
        assert is_feedback_complete(feedback) is False


class TestSnapshotsForWindow:
    """Tests for snapshots_for_window function."""

    def test_snapshots_for_window_24h(self):
        """Test filtering snapshots for 24h window."""
        now = datetime.now(tz=timezone.utc)
        snap_24h_1 = MetricSnapshot(
            metric_name="views",
            window="24h",
            value=ObservedValue(status="MEASURED", value=100),
            collected_at=now,
        )
        snap_24h_2 = MetricSnapshot(
            metric_name="ctr",
            window="24h",
            value=ObservedValue(status="MEASURED", value=0.05),
            collected_at=now,
        )
        snap_7d = MetricSnapshot(
            metric_name="views",
            window="7d",
            value=ObservedValue(status="MEASURED", value=500),
            collected_at=now,
        )
        snapshots = (snap_24h_1, snap_24h_2, snap_7d)
        feedback = PublicationFeedback(video_id="vid_filter", snapshots=snapshots)

        result = snapshots_for_window(feedback, "24h")
        assert len(result) == 2
        assert all(s.window == "24h" for s in result)
        assert snap_24h_1 in result
        assert snap_24h_2 in result
        assert snap_7d not in result

    def test_snapshots_for_window_7d(self):
        """Test filtering snapshots for 7d window."""
        now = datetime.now(tz=timezone.utc)
        snap_24h = MetricSnapshot(
            metric_name="views",
            window="24h",
            value=ObservedValue(status="MEASURED", value=100),
            collected_at=now,
        )
        snap_7d = MetricSnapshot(
            metric_name="views",
            window="7d",
            value=ObservedValue(status="MEASURED", value=500),
            collected_at=now,
        )
        snapshots = (snap_24h, snap_7d)
        feedback = PublicationFeedback(video_id="vid_7d", snapshots=snapshots)

        result = snapshots_for_window(feedback, "7d")
        assert len(result) == 1
        assert result[0].window == "7d"
        assert result[0].value.value == 500

    def test_snapshots_for_window_28d(self):
        """Test filtering snapshots for 28d window."""
        now = datetime.now(tz=timezone.utc)
        snap_28d = MetricSnapshot(
            metric_name="views",
            window="28d",
            value=ObservedValue(status="MEASURED", value=2000),
            collected_at=now,
        )
        snapshots = (snap_28d,)
        feedback = PublicationFeedback(video_id="vid_28d", snapshots=snapshots)

        result = snapshots_for_window(feedback, "28d")
        assert len(result) == 1
        assert result[0].window == "28d"
        assert result[0].value.value == 2000

    def test_snapshots_for_window_no_matches(self):
        """Test filtering when no snapshots match the window."""
        now = datetime.now(tz=timezone.utc)
        snapshots = (
            MetricSnapshot(
                metric_name="views",
                window="24h",
                value=ObservedValue(status="MEASURED", value=100),
                collected_at=now,
            ),
        )
        feedback = PublicationFeedback(video_id="vid_no_match", snapshots=snapshots)

        result = snapshots_for_window(feedback, "7d")
        assert result == ()

    def test_snapshots_for_window_empty_feedback(self):
        """Test filtering on empty feedback."""
        feedback = PublicationFeedback(video_id="vid_empty_filter")
        result = snapshots_for_window(feedback, "24h")
        assert result == ()
