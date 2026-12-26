"""Tests for cohort pattern classification (T03)."""

import pytest

from src.application.services.research.cohort_pattern import (
    CohortVideoSample,
    CompetitorMetricNotPublicError,
    classify_pattern_repetition,
    reject_unavailable_competitor_metric,
)


class TestCohortVideoSample:
    """Tests for CohortVideoSample dataclass."""

    def test_create_sample_with_mode(self):
        """Create a sample with mode specified."""
        sample = CohortVideoSample(
            channel_id="ch1",
            video_id="vid1",
            market="BR",
            game="Arma Reforger",
            mode="PvP",
            format="short",
            metric_name="views_per_hour",
            metric_value=100.5,
        )
        assert sample.channel_id == "ch1"
        assert sample.video_id == "vid1"
        assert sample.market == "BR"
        assert sample.mode == "PvP"

    def test_create_sample_without_mode(self):
        """Create a sample with mode as None."""
        sample = CohortVideoSample(
            channel_id="ch1",
            video_id="vid1",
            market="BR",
            game="Arma Reforger",
            mode=None,
            format="short",
            metric_name="views",
            metric_value=50.0,
        )
        assert sample.mode is None

    def test_sample_is_frozen(self):
        """Verify that CohortVideoSample is frozen (immutable)."""
        sample = CohortVideoSample(
            channel_id="ch1",
            video_id="vid1",
            market="BR",
            game="Arma Reforger",
            mode="PvP",
            format="short",
            metric_name="views",
            metric_value=100.0,
        )
        with pytest.raises(AttributeError):
            sample.channel_id = "ch2"


class TestClassifyPatternRepetition:
    """Tests for classify_pattern_repetition function."""

    def test_pattern_repeated_five_videos_three_channels(self):
        """Pattern is REPEATED with exactly 5 videos from 3 channels."""
        samples = [
            CohortVideoSample("ch1", "v1", "BR", "Arma Reforger", "PvP", "short", "views", 100),
            CohortVideoSample("ch1", "v2", "BR", "Arma Reforger", "PvP", "short", "views", 110),
            CohortVideoSample("ch2", "v3", "BR", "Arma Reforger", "PvP", "short", "views", 120),
            CohortVideoSample("ch2", "v4", "BR", "Arma Reforger", "PvP", "short", "views", 130),
            CohortVideoSample("ch3", "v5", "BR", "Arma Reforger", "PvP", "short", "views", 140),
        ]
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        assert result.status == "REPEATED"
        assert result.sample_size == 5
        assert result.distinct_channel_count == 3
        assert len(result.supporting_video_ids) == 5

    def test_pattern_repeated_more_than_minimum(self):
        """Pattern is REPEATED with more than minimum (6+ videos, 4+ channels)."""
        samples = [
            CohortVideoSample("ch1", "v1", "BR", "Arma Reforger", "PvP", "short", "views", 100),
            CohortVideoSample("ch1", "v2", "BR", "Arma Reforger", "PvP", "short", "views", 110),
            CohortVideoSample("ch2", "v3", "BR", "Arma Reforger", "PvP", "short", "views", 120),
            CohortVideoSample("ch2", "v4", "BR", "Arma Reforger", "PvP", "short", "views", 130),
            CohortVideoSample("ch3", "v5", "BR", "Arma Reforger", "PvP", "short", "views", 140),
            CohortVideoSample("ch4", "v6", "BR", "Arma Reforger", "PvP", "short", "views", 150),
        ]
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        assert result.status == "REPEATED"
        assert result.sample_size == 6
        assert result.distinct_channel_count == 4

    def test_insufficient_data_four_videos_three_channels(self):
        """Pattern is INSUFFICIENT_DATA with only 4 videos (below 5 threshold)."""
        samples = [
            CohortVideoSample("ch1", "v1", "BR", "Arma Reforger", "PvP", "short", "views", 100),
            CohortVideoSample("ch1", "v2", "BR", "Arma Reforger", "PvP", "short", "views", 110),
            CohortVideoSample("ch2", "v3", "BR", "Arma Reforger", "PvP", "short", "views", 120),
            CohortVideoSample("ch3", "v4", "BR", "Arma Reforger", "PvP", "short", "views", 130),
        ]
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        assert result.status == "INSUFFICIENT_DATA"
        assert result.sample_size == 4
        assert result.distinct_channel_count == 3

    def test_insufficient_data_five_videos_two_channels(self):
        """Pattern is INSUFFICIENT_DATA with 5 videos but only 2 channels (below 3 threshold)."""
        samples = [
            CohortVideoSample("ch1", "v1", "BR", "Arma Reforger", "PvP", "short", "views", 100),
            CohortVideoSample("ch1", "v2", "BR", "Arma Reforger", "PvP", "short", "views", 110),
            CohortVideoSample("ch1", "v3", "BR", "Arma Reforger", "PvP", "short", "views", 120),
            CohortVideoSample("ch2", "v4", "BR", "Arma Reforger", "PvP", "short", "views", 130),
            CohortVideoSample("ch2", "v5", "BR", "Arma Reforger", "PvP", "short", "views", 140),
        ]
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        assert result.status == "INSUFFICIENT_DATA"
        assert result.sample_size == 5
        assert result.distinct_channel_count == 2

    def test_insufficient_data_empty_sample(self):
        """Pattern is INSUFFICIENT_DATA with empty samples."""
        result = classify_pattern_repetition([], market="BR", game="Arma Reforger", format="short")
        assert result.status == "INSUFFICIENT_DATA"
        assert result.sample_size == 0
        assert result.distinct_channel_count == 0
        assert result.supporting_video_ids == ()

    def test_market_filter_excludes_other_markets(self):
        """Samples with different market are excluded from count."""
        samples = [
            CohortVideoSample("ch1", "v1", "BR", "Arma Reforger", "PvP", "short", "views", 100),
            CohortVideoSample("ch1", "v2", "BR", "Arma Reforger", "PvP", "short", "views", 110),
            CohortVideoSample("ch2", "v3", "BR", "Arma Reforger", "PvP", "short", "views", 120),
            CohortVideoSample("ch2", "v4", "BR", "Arma Reforger", "PvP", "short", "views", 130),
            CohortVideoSample("ch3", "v5", "BR", "Arma Reforger", "PvP", "short", "views", 140),
            # These should be excluded (different market)
            CohortVideoSample("ch4", "v6", "global", "Arma Reforger", "PvP", "short", "views", 150),
            CohortVideoSample("ch5", "v7", "global", "Arma Reforger", "PvP", "short", "views", 160),
        ]
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        assert result.status == "REPEATED"
        assert result.sample_size == 5  # Only BR samples counted
        assert result.distinct_channel_count == 3
        assert result.market == "BR"

    def test_game_filter_excludes_other_games(self):
        """Samples with different game are excluded from count."""
        samples = [
            CohortVideoSample("ch1", "v1", "BR", "Arma Reforger", "PvP", "short", "views", 100),
            CohortVideoSample("ch1", "v2", "BR", "Arma Reforger", "PvP", "short", "views", 110),
            CohortVideoSample("ch2", "v3", "BR", "Arma Reforger", "PvP", "short", "views", 120),
            CohortVideoSample("ch2", "v4", "BR", "Arma Reforger", "PvP", "short", "views", 130),
            CohortVideoSample("ch3", "v5", "BR", "Arma Reforger", "PvP", "short", "views", 140),
            # These should be excluded (different game)
            CohortVideoSample("ch4", "v6", "BR", "Gran Turismo 7", "PvP", "short", "views", 150),
            CohortVideoSample("ch5", "v7", "BR", "Gran Turismo 7", "PvP", "short", "views", 160),
        ]
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        assert result.status == "REPEATED"
        assert result.sample_size == 5
        assert result.distinct_channel_count == 3
        assert result.game == "Arma Reforger"

    def test_format_filter_excludes_other_formats(self):
        """Samples with different format are excluded from count."""
        samples = [
            CohortVideoSample("ch1", "v1", "BR", "Arma Reforger", "PvP", "short", "views", 100),
            CohortVideoSample("ch1", "v2", "BR", "Arma Reforger", "PvP", "short", "views", 110),
            CohortVideoSample("ch2", "v3", "BR", "Arma Reforger", "PvP", "short", "views", 120),
            CohortVideoSample("ch2", "v4", "BR", "Arma Reforger", "PvP", "short", "views", 130),
            CohortVideoSample("ch3", "v5", "BR", "Arma Reforger", "PvP", "short", "views", 140),
            # These should be excluded (different format)
            CohortVideoSample("ch4", "v6", "BR", "Arma Reforger", "PvP", "long", "views", 150),
            CohortVideoSample("ch5", "v7", "BR", "Arma Reforger", "PvP", "long", "views", 160),
        ]
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        assert result.status == "REPEATED"
        assert result.sample_size == 5
        assert result.distinct_channel_count == 3
        assert result.format == "short"

    def test_supporting_video_ids_sorted_deterministic(self):
        """supporting_video_ids are sorted for determinism."""
        samples = [
            CohortVideoSample("ch1", "v3", "BR", "Arma Reforger", "PvP", "short", "views", 100),
            CohortVideoSample("ch1", "v1", "BR", "Arma Reforger", "PvP", "short", "views", 110),
            CohortVideoSample("ch2", "v5", "BR", "Arma Reforger", "PvP", "short", "views", 120),
            CohortVideoSample("ch2", "v2", "BR", "Arma Reforger", "PvP", "short", "views", 130),
            CohortVideoSample("ch3", "v4", "BR", "Arma Reforger", "PvP", "short", "views", 140),
        ]
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        assert result.supporting_video_ids == ("v1", "v2", "v3", "v4", "v5")

    def test_classification_result_is_frozen(self):
        """Verify that PatternClassification is frozen."""
        samples = []
        result = classify_pattern_repetition(
            samples, market="BR", game="Arma Reforger", format="short"
        )
        with pytest.raises(AttributeError):
            result.status = "REPEATED"


class TestRejectUnavailableCompetitorMetric:
    """Tests for reject_unavailable_competitor_metric function."""

    def test_reject_ctr_lowercase(self):
        """Raise error for 'ctr' (lowercase)."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("ctr")

    def test_reject_ctr_uppercase(self):
        """Raise error for 'CTR' (uppercase, case-insensitive)."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("CTR")

    def test_reject_ctr_mixed_case(self):
        """Raise error for 'CTr' (mixed case, case-insensitive)."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("CTr")

    def test_reject_average_view_duration(self):
        """Raise error for 'average_view_duration'."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("average_view_duration")

    def test_reject_average_view_duration_uppercase(self):
        """Raise error for 'AVERAGE_VIEW_DURATION' (case-insensitive)."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("AVERAGE_VIEW_DURATION")

    def test_reject_average_view_percentage(self):
        """Raise error for 'average_view_percentage'."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("average_view_percentage")

    def test_reject_average_view_percentage_uppercase(self):
        """Raise error for 'AVERAGE_VIEW_PERCENTAGE' (case-insensitive)."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("AVERAGE_VIEW_PERCENTAGE")

    def test_reject_retention(self):
        """Raise error for 'retention'."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("retention")

    def test_reject_retention_uppercase(self):
        """Raise error for 'RETENTION' (uppercase, case-insensitive)."""
        with pytest.raises(CompetitorMetricNotPublicError):
            reject_unavailable_competitor_metric("RETENTION")

    def test_accept_views(self):
        """Do not raise error for 'views' (public metric)."""
        # Should not raise
        reject_unavailable_competitor_metric("views")

    def test_accept_views_uppercase(self):
        """Do not raise error for 'VIEWS' (public metric, case-insensitive)."""
        # Should not raise
        reject_unavailable_competitor_metric("VIEWS")

    def test_accept_likes(self):
        """Do not raise error for 'likes' (public metric)."""
        # Should not raise
        reject_unavailable_competitor_metric("likes")

    def test_accept_comments(self):
        """Do not raise error for 'comments' (public metric)."""
        # Should not raise
        reject_unavailable_competitor_metric("comments")

    def test_accept_views_per_hour(self):
        """Do not raise error for 'views_per_hour' (public metric)."""
        # Should not raise
        reject_unavailable_competitor_metric("views_per_hour")

    def test_error_message_is_informative(self):
        """Error message explains why the metric is rejected."""
        with pytest.raises(CompetitorMetricNotPublicError) as exc_info:
            reject_unavailable_competitor_metric("ctr")
        assert "not publicly available" in str(exc_info.value).lower()
        assert "ctr" in str(exc_info.value).lower()
