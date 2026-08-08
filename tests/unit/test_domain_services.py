"""Comprehensive tests for domain services."""

import pytest
from uuid import uuid4

from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType
from src.domain.entities.seo_analysis import SeoAnalysis
from src.domain.entities.video import Video
from src.domain.enums.video_status import VideoStatus
from src.domain.services.seo_scoring_service import SeoScoringService
from src.domain.services.video_analysis_service import VideoAnalysisService
from src.domain.services.video_selection_service import VideoSelectionService
from src.domain.value_objects.seo_score import SeoScore
from src.domain.value_objects.tags import Tags
from src.domain.value_objects.timestamp import Timestamp
from src.domain.value_objects.title import Title
from src.application.ports.ai_provider import (
    VideoAnalysisResult,
    KeyMoment,
    PacingIssue,
)


# ============================================================================
# FIXTURES
# ============================================================================


@pytest.fixture
def sample_video():
    """Create a sample video for testing."""
    return Video(
        channel_id=uuid4(),
        youtube_video_id="test_video_123",
        title=Title("Test Gaming Video"),
        game="arma-reforger",
        status=VideoStatus.IMPORTED,
    )


@pytest.fixture
def sample_seo_analysis():
    """Create a sample SEO analysis for testing."""
    return SeoAnalysis(
        video_id=uuid4(),
        title=Title("Test Title for SEO"),
        description="This is a comprehensive description of the video content with good length.",
        tags=Tags(["gaming", "arma", "reforger", "gameplay", "highlights"]),
        keywords=["gaming", "arma-reforger", "gameplay", "highlights", "fps"],
        seo_score=SeoScore(75.0),
    )


# ============================================================================
# TEST: SeoScoringService
# ============================================================================


class TestSeoScoringService:
    """Tests for SeoScoringService."""

    def test_calculate_score_with_good_analysis(self, sample_seo_analysis):
        """Test score calculation with complete, good-quality analysis."""
        score = SeoScoringService.calculate_score(sample_seo_analysis)
        assert isinstance(score, SeoScore)
        assert 0 <= score.value <= 100

    def test_calculate_score_with_minimal_analysis(self):
        """Test score calculation with minimal data."""
        analysis = SeoAnalysis(
            video_id=uuid4(),
            title=Title("Short"),
            description="x" * 151,  # Minimum length
            tags=Tags([]),
            keywords=[],
            seo_score=SeoScore(0.0),
        )
        score = SeoScoringService.calculate_score(analysis)
        assert 0 <= score.value <= 100

    def test_calculate_score_is_capped_at_100(self):
        """Test that score never exceeds 100."""
        analysis = SeoAnalysis(
            video_id=uuid4(),
            title=Title("Perfect Title That Is Exactly Right For YouTube SEO"),
            description="x" * 2000,
            tags=Tags(["tag" + str(i) for i in range(20)]),
            keywords=["keyword" + str(i) for i in range(10)],
            seo_score=SeoScore(100.0),
        )
        score = SeoScoringService.calculate_score(analysis)
        assert score.value <= 100.0

    # ===== Title Scoring Tests =====

    def test_score_title_very_short(self):
        """Test title scoring for very short title."""
        score = SeoScoringService._score_title("Short")
        assert 0 <= score <= 25

    def test_score_title_min_length(self):
        """Test title scoring at exactly 30 characters."""
        title_30_chars = "x" * 30
        score = SeoScoringService._score_title(title_30_chars)
        assert 15 <= score <= 25

    def test_score_title_ideal_length(self):
        """Test title scoring at ideal length (45 chars)."""
        title_45_chars = "x" * 45
        score = SeoScoringService._score_title(title_45_chars)
        # Exact bounds depend on implementation
        assert 15 <= score <= 25

    def test_score_title_max_length(self):
        """Test title scoring at exactly 60 characters."""
        title_60_chars = "x" * 60
        score = SeoScoringService._score_title(title_60_chars)
        assert 15 <= score <= 25

    def test_score_title_with_episode_keyword(self):
        """Test title scoring bonus for episode/part keywords."""
        title_with_episode = "Game Episode Part"
        title_without = "Game Video Part"
        score_with = SeoScoringService._score_title(title_with_episode)
        score_without = SeoScoringService._score_title(title_without)
        assert score_with > score_without

    def test_score_title_below_min_scales(self):
        """Test title score scales with length below minimum."""
        title_10_chars = "x" * 10
        title_20_chars = "x" * 20
        score_10 = SeoScoringService._score_title(title_10_chars)
        score_20 = SeoScoringService._score_title(title_20_chars)
        assert score_10 < score_20

    # ===== Description Scoring Tests =====

    def test_score_description_empty(self):
        """Test description scoring for empty description."""
        score = SeoScoringService._score_description("")
        assert 0 <= score <= 5

    def test_score_description_at_minimum(self):
        """Test description scoring at minimum length."""
        desc_min = "x" * 150
        score = SeoScoringService._score_description(desc_min)
        assert 15 <= score <= 25

    def test_score_description_good_length(self):
        """Test description scoring at good length."""
        desc_good = "x" * 500
        score = SeoScoringService._score_description(desc_good)
        assert 20 <= score <= 25

    def test_score_description_with_newline_bonus(self):
        """Test description scoring bonus for newlines."""
        without_newline = "x" * 300
        with_newline = "x" * 150 + "\n" + "x" * 150
        score_without = SeoScoringService._score_description(without_newline)
        score_with = SeoScoringService._score_description(with_newline)
        assert score_with >= score_without  # Both might be capped at 25

    def test_score_description_exceeds_max(self):
        """Test description that exceeds max length."""
        too_long = "x" * 5001
        score = SeoScoringService._score_description(too_long)
        # Exceeding max means no bonus for length, but may have min length points
        assert 0 <= score <= 25

    # ===== Tags Scoring Tests =====

    def test_score_tags_empty(self):
        """Test tag scoring with no tags."""
        score = SeoScoringService._score_tags(Tags([]))
        assert 0 <= score <= 5

    def test_score_tags_few(self):
        """Test tag scoring with few tags."""
        score = SeoScoringService._score_tags(Tags(["tag1", "tag2", "tag3"]))
        assert 5 <= score <= 10

    def test_score_tags_optimal(self):
        """Test tag scoring with optimal count (5-15)."""
        score = SeoScoringService._score_tags(Tags([f"tag{i}" for i in range(10)]))
        assert 15 <= score <= 25

    def test_score_tags_excessive(self):
        """Test tag scoring with too many tags."""
        score = SeoScoringService._score_tags(Tags([f"tag{i}" for i in range(30)]))
        assert 10 <= score <= 15

    def test_score_tags_scales_below_min(self):
        """Test tags score scales below optimal."""
        score_1 = SeoScoringService._score_tags(Tags(["tag1"]))
        score_3 = SeoScoringService._score_tags(Tags(["tag1", "tag2", "tag3"]))
        score_5 = SeoScoringService._score_tags(Tags([f"tag{i}" for i in range(5)]))
        assert score_1 < score_3 < score_5

    # ===== Keywords Scoring Tests =====

    def test_score_keywords_empty(self):
        """Test keyword scoring with no keywords."""
        score = SeoScoringService._score_keywords([])
        assert 0 <= score <= 5

    def test_score_keywords_few(self):
        """Test keyword scoring with few keywords."""
        score = SeoScoringService._score_keywords(["key1", "key2"])
        assert 0 <= score <= 10

    def test_score_keywords_meets_threshold(self):
        """Test keyword scoring at/above 5-keyword threshold."""
        score = SeoScoringService._score_keywords(["k1", "k2", "k3", "k4", "k5"])
        assert 20 <= score <= 25

    def test_score_keywords_exceeds_threshold(self):
        """Test keyword scoring with more than threshold."""
        score = SeoScoringService._score_keywords([f"key{i}" for i in range(10)])
        assert 20 <= score <= 25


# ============================================================================
# TEST: VideoSelectionService
# ============================================================================


class TestVideoSelectionService:
    """Tests for VideoSelectionService."""

    def test_can_be_analyzed_imported_status(self):
        """Test that imported videos can be analyzed."""
        video = Video(
            channel_id=uuid4(),
            youtube_video_id="test_123",
            title=Title("Video Title"),
            status=VideoStatus.IMPORTED,
        )
        assert VideoSelectionService.can_be_analyzed(video) is True

    @pytest.mark.parametrize(
        "status",
        [VideoStatus.ANALYZING, VideoStatus.ANALYZED, VideoStatus.READY],
    )
    def test_can_be_analyzed_rejects_other_statuses(self, status):
        """Test that non-imported videos cannot be analyzed."""
        video = Video(
            channel_id=uuid4(),
            youtube_video_id="test_123",
            title=Title("Video Title"),
            status=status,
        )
        assert VideoSelectionService.can_be_analyzed(video) is False

    def test_filter_by_status_returns_matching(self):
        """Test filter_by_status returns only matching videos."""
        videos = [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i:02d}"),
                status=VideoStatus.IMPORTED,
            )
            for i in range(3)
        ] + [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i:02d}"),
                status=VideoStatus.ANALYZED,
            )
            for i in range(3, 5)
        ]

        imported = VideoSelectionService.filter_by_status(
            videos, VideoStatus.IMPORTED
        )
        assert len(imported) == 3
        assert all(v.status == VideoStatus.IMPORTED for v in imported)

    def test_filter_by_status_empty_list(self):
        """Test filter_by_status with empty list."""
        result = VideoSelectionService.filter_by_status([], VideoStatus.IMPORTED)
        assert result == []

    def test_filter_by_status_no_matches(self):
        """Test filter_by_status when no videos match."""
        videos = [
            Video(
                channel_id=uuid4(),
                youtube_video_id="vid_1",
                title=Title("Video 1"),
                status=VideoStatus.IMPORTED,
            )
        ]
        result = VideoSelectionService.filter_by_status(
            videos, VideoStatus.READY
        )
        assert result == []

    def test_filter_by_game_returns_matching(self):
        """Test filter_by_game returns only matching videos."""
        videos = [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i:02d}"),
                game="arma-reforger",
            )
            for i in range(3)
        ] + [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i:02d}"),
                game="dayz",
            )
            for i in range(3, 5)
        ]

        arma_videos = VideoSelectionService.filter_by_game(
            videos, "arma-reforger"
        )
        assert len(arma_videos) == 3
        assert all(v.game == "arma-reforger" for v in arma_videos)

    def test_filter_by_game_none_game(self):
        """Test filter_by_game with None game values."""
        videos = [
            Video(
                channel_id=uuid4(),
                youtube_video_id="vid_1",
                title=Title("Video 1"),
                game=None,
            ),
            Video(
                channel_id=uuid4(),
                youtube_video_id="vid_2",
                title=Title("Video 2"),
                game="arma-reforger",
            ),
        ]
        result = VideoSelectionService.filter_by_game(videos, "arma-reforger")
        assert len(result) == 1
        assert result[0].youtube_video_id == "vid_2"

    def test_filter_analyzable_returns_imported_only(self):
        """Test filter_analyzable returns only imported videos."""
        videos = [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i:02d}"),
                status=VideoStatus.IMPORTED,
            )
            for i in range(3)
        ] + [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i:02d}"),
                status=VideoStatus.ANALYZED,
            )
            for i in range(3, 5)
        ]

        analyzable = VideoSelectionService.filter_analyzable(videos)
        assert len(analyzable) == 3
        assert all(
            VideoSelectionService.can_be_analyzed(v) for v in analyzable
        )

    def test_filter_analyzable_empty(self):
        """Test filter_analyzable with empty list."""
        result = VideoSelectionService.filter_analyzable([])
        assert result == []


# ============================================================================
# TEST: VideoAnalysisService
# ============================================================================


class TestVideoAnalysisService:
    """Tests for VideoAnalysisService."""

    def test_merge_segments_empty_list(self):
        """Test merge_segments with empty list."""
        result = VideoAnalysisService._merge_segments([])
        assert result == []

    def test_merge_segments_single_segment(self):
        """Test merge_segments with single segment."""
        segment = EditSegment(
            start=Timestamp(0),
            end=Timestamp(1000),
            segment_type=SegmentType.KEEP,
        )
        result = VideoAnalysisService._merge_segments([segment])
        assert len(result) == 1
        assert result[0] == segment

    def test_merge_segments_non_overlapping(self):
        """Test merge_segments with non-overlapping segments."""
        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(1000),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(2000),
                end=Timestamp(3000),
                segment_type=SegmentType.CUT,
            ),
        ]
        result = VideoAnalysisService._merge_segments(segments)
        assert len(result) == 2

    def test_merge_segments_overlapping_same_type(self):
        """Test merge_segments merges overlapping segments of same type."""
        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(1500),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(1000),
                end=Timestamp(2000),
                segment_type=SegmentType.KEEP,
            ),
        ]
        result = VideoAnalysisService._merge_segments(segments)
        assert len(result) == 1
        assert result[0].start.milliseconds == 0
        assert result[0].end.milliseconds == 2000

    def test_merge_segments_overlapping_different_type(self):
        """Test merge_segments doesn't merge different types."""
        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(1500),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(1000),
                end=Timestamp(2000),
                segment_type=SegmentType.CUT,
            ),
        ]
        result = VideoAnalysisService._merge_segments(segments)
        assert len(result) == 2

    def test_merge_segments_touching_segments(self):
        """Test merge_segments with touching same-type segments."""
        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(1000),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(1000),
                end=Timestamp(2000),
                segment_type=SegmentType.KEEP,
            ),
        ]
        result = VideoAnalysisService._merge_segments(segments)
        assert len(result) == 1
        assert result[0].start.milliseconds == 0
        assert result[0].end.milliseconds == 2000

    def test_merge_segments_complex_scenario(self):
        """Test merge_segments with mixed overlapping/non-overlapping/touching."""
        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(1000),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(500),
                end=Timestamp(1500),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(2000),
                end=Timestamp(3000),
                segment_type=SegmentType.CUT,
            ),
            EditSegment(
                start=Timestamp(3000),
                end=Timestamp(4000),
                segment_type=SegmentType.CUT,
            ),
        ]
        result = VideoAnalysisService._merge_segments(segments)
        assert len(result) == 2
        assert result[0].start.milliseconds == 0
        assert result[0].end.milliseconds == 1500
        assert result[1].start.milliseconds == 2000
        assert result[1].end.milliseconds == 4000

    def test_create_edit_plan_no_issues_no_moments(self):
        """Test edit plan with no pacing issues and no key moments."""
        analysis = VideoAnalysisResult(
            key_moments=[],
            pacing_issues=[],
            engagement_score=75.0,
            recommendations=[],
        )
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            uuid4(), analysis, 3600.0
        )
        assert len(plan.segments) == 1
        assert plan.segments[0].segment_type == SegmentType.KEEP
        assert plan.segments[0].start.milliseconds == 0
        assert plan.segments[0].end.milliseconds == 3600000

    def test_create_edit_plan_with_pacing_issues(self):
        """Test edit plan with pacing issues generates CUT segments."""
        analysis = VideoAnalysisResult(
            key_moments=[],
            pacing_issues=[
                PacingIssue(
                    start=Timestamp(1000000),
                    end=Timestamp(2000000),
                    issue_type="slow_pacing",
                    severity=0.8,
                )
            ],
            engagement_score=75.0,
            recommendations=[],
        )
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            uuid4(), analysis, 3600.0
        )
        cut_segments = [s for s in plan.segments if s.segment_type == SegmentType.CUT]
        assert len(cut_segments) > 0

    def test_get_cut_duration_no_cuts(self):
        """Test get_cut_duration with no CUT segments."""
        plan = EditPlan(
            video_id=uuid4(),
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(3600000),
                    segment_type=SegmentType.KEEP,
                )
            ],
        )
        duration = VideoAnalysisService.get_cut_duration(plan)
        assert duration == 0.0

    def test_get_cut_duration_with_cuts(self):
        """Test get_cut_duration calculates correctly."""
        plan = EditPlan(
            video_id=uuid4(),
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(1000000),
                    segment_type=SegmentType.KEEP,
                ),
                EditSegment(
                    start=Timestamp(1000000),
                    end=Timestamp(2000000),
                    segment_type=SegmentType.CUT,
                ),
            ],
        )
        duration = VideoAnalysisService.get_cut_duration(plan)
        assert duration == 1000.0

    def test_get_keep_duration_only_keeps(self):
        """Test get_keep_duration with only KEEP segments."""
        plan = EditPlan(
            video_id=uuid4(),
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(3600000),
                    segment_type=SegmentType.KEEP,
                )
            ],
        )
        duration = VideoAnalysisService.get_keep_duration(plan)
        assert duration == 3600.0

    def test_get_keep_duration_with_cuts(self):
        """Test get_keep_duration excludes CUT segments."""
        plan = EditPlan(
            video_id=uuid4(),
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(1000000),
                    segment_type=SegmentType.KEEP,
                ),
                EditSegment(
                    start=Timestamp(1000000),
                    end=Timestamp(2000000),
                    segment_type=SegmentType.CUT,
                ),
                EditSegment(
                    start=Timestamp(2000000),
                    end=Timestamp(3600000),
                    segment_type=SegmentType.KEEP,
                ),
            ],
        )
        duration = VideoAnalysisService.get_keep_duration(plan)
        assert duration == 2600.0

    def test_get_keep_duration_mixed_types(self):
        """Test get_keep_duration counts only KEEP type segments."""
        plan = EditPlan(
            video_id=uuid4(),
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(1000000),
                    segment_type=SegmentType.KEEP,
                ),
                EditSegment(
                    start=Timestamp(1000000),
                    end=Timestamp(1500000),
                    segment_type=SegmentType.HIGHLIGHT,
                ),
                EditSegment(
                    start=Timestamp(1500000),
                    end=Timestamp(2000000),
                    segment_type=SegmentType.SHORT_CANDIDATE,
                ),
                EditSegment(
                    start=Timestamp(2000000),
                    end=Timestamp(3600000),
                    segment_type=SegmentType.KEEP,
                ),
            ],
        )
        duration = VideoAnalysisService.get_keep_duration(plan)
        assert duration == 2600.0
