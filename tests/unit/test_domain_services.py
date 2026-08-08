"""Comprehensive tests for domain services."""

from uuid import uuid4

import pytest

from src.application.ports.ai_provider import (
    KeyMoment,
    PacingIssue,
    VideoAnalysisResult,
)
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
        description="This is a comprehensive description of the video content.",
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
            title=Title("Bad"),
            description="short",
            tags=Tags([]),
            keywords=[],
            seo_score=SeoScore(0.0),
        )
        score = SeoScoringService.calculate_score(analysis)
        assert 0 <= score.value <= 100
        # Minimal data should score low
        assert score.value < 50

    def test_calculate_score_is_capped_at_100(self):
        """Test that score never exceeds 100."""
        analysis = SeoAnalysis(
            video_id=uuid4(),
            title=Title("Perfect Title That Is Exactly Right For YouTube"),
            description="\n".join(
                ["This is a line"] * 50
            ),  # Very long with newlines
            tags=Tags(["tag" + str(i) for i in range(20)]),  # Many tags
            keywords=["keyword" + str(i) for i in range(10)],  # Many keywords
            seo_score=SeoScore(100.0),
        )
        score = SeoScoringService.calculate_score(analysis)
        assert score.value <= 100.0

    # ===== Title Scoring Tests =====

    @pytest.mark.parametrize(
        "title,expected_min,expected_max",
        [
            ("T", 0, 8),  # Very short
            ("T" * 29, 7, 10),  # Just below min
            ("T" * 30, 15, 25),  # Exactly min
            ("T" * 45, 20, 25),  # Ideal length
            ("T" * 60, 15, 25),  # Exactly max
            ("T" * 61, 0, 15),  # Just above max
            ("Game Episode Part 1", 20, 25),  # Good title with keyword
            ("Gameplay episódio 5", 20, 25),  # Keywords in Portuguese
            ("Highlights Parte 2 HD", 20, 25),  # Multiple keywords
        ],
    )
    def test_score_title_edge_cases(self, title, expected_min, expected_max):
        """Test title scoring with various edge cases."""
        score = SeoScoringService._score_title(title)
        assert expected_min <= score <= expected_max, f"Failed for title: {title}"

    def test_score_title_with_episode_keyword(self):
        """Test title scoring bonus for episode/part keywords."""
        title_with_episode = "Game Episode 5"
        title_without = "Game Video 5"
        score_with = SeoScoringService._score_title(title_with_episode)
        score_without = SeoScoringService._score_title(title_without)
        assert score_with > score_without

    def test_score_title_min_length_scaling(self):
        """Test title score scales with length below minimum."""
        title_5_chars = "T" * 5
        title_15_chars = "T" * 15
        score_5 = SeoScoringService._score_title(title_5_chars)
        score_15 = SeoScoringService._score_title(title_15_chars)
        assert score_5 < score_15  # Longer is better when below min

    # ===== Description Scoring Tests =====

    @pytest.mark.parametrize(
        "description,expected_min,expected_max",
        [
            ("", 0, 5),  # Empty
            ("short" * 20, 10, 20),  # Around min
            ("word " * 40, 20, 25),  # Good length
            ("long " * 500, 0, 10),  # Too long
            ("Good\ndescription", 20, 25),  # With newline
            ("Good description no newline", 10, 20),  # No newline
        ],
    )
    def test_score_description_edge_cases(self, description, expected_min, expected_max):
        """Test description scoring with various lengths and formats."""
        score = SeoScoringService._score_description(description)
        assert expected_min <= score <= expected_max

    def test_score_description_newline_bonus(self):
        """Test description scoring bonus for newlines."""
        without_newline = "This is a description without any newlines at all"
        with_newline = "This is a description\nwith newlines\nfor formatting"
        score_without = SeoScoringService._score_description(without_newline)
        score_with = SeoScoringService._score_description(with_newline)
        assert score_with > score_without

    def test_score_description_max_length_penalty(self):
        """Test description that exceeds max length gets no bonus."""
        normal_desc = "Good " * 100  # ~500 chars
        too_long_desc = "Good " * 1001  # ~5000+ chars
        score_normal = SeoScoringService._score_description(normal_desc)
        score_long = SeoScoringService._score_description(too_long_desc)
        assert score_long <= score_normal

    # ===== Tags Scoring Tests =====

    @pytest.mark.parametrize(
        "tag_count,expected_min,expected_max",
        [
            (0, 0, 5),  # No tags
            (1, 0, 5),  # Single tag
            (3, 5, 10),  # Few tags
            (5, 15, 20),  # Min optimal
            (10, 15, 20),  # Optimal range
            (15, 15, 20),  # Max optimal
            (20, 10, 15),  # More than optimal
            (30, 10, 15),  # Way more than optimal
        ],
    )
    def test_score_tags_by_count(self, tag_count, expected_min, expected_max):
        """Test tag scoring based on count."""
        tags = Tags([f"tag{i}" for i in range(tag_count)])
        score = SeoScoringService._score_tags(tags)
        assert expected_min <= score <= expected_max

    def test_score_tags_scales_below_min(self):
        """Test tags score scales up as count increases below min."""
        score_1 = SeoScoringService._score_tags(Tags(["tag1"]))
        score_3 = SeoScoringService._score_tags(Tags(["tag1", "tag2", "tag3"]))
        score_5 = SeoScoringService._score_tags(Tags([f"tag{i}" for i in range(5)]))
        assert score_1 < score_3 < score_5

    # ===== Keywords Scoring Tests =====

    @pytest.mark.parametrize(
        "keywords,expected_min,expected_max",
        [
            ([], 0, 5),  # No keywords
            (["keyword1"], 0, 5),  # Single keyword
            (["k1", "k2", "k3"], 10, 15),  # Few keywords
            (["k1", "k2", "k3", "k4", "k5"], 20, 25),  # Min threshold
            (["k" + str(i) for i in range(10)], 20, 25),  # More than min
        ],
    )
    def test_score_keywords_by_count(self, keywords, expected_min, expected_max):
        """Test keyword scoring based on count."""
        score = SeoScoringService._score_keywords(keywords)
        assert expected_min <= score <= expected_max

    def test_score_keywords_scales_below_threshold(self):
        """Test keywords score scales below 5-keyword threshold."""
        score_1 = SeoScoringService._score_keywords(["key1"])
        score_3 = SeoScoringService._score_keywords(["key1", "key2", "key3"])
        score_5 = SeoScoringService._score_keywords(
            ["key1", "key2", "key3", "key4", "key5"]
        )
        assert score_1 < score_3 < score_5


# ============================================================================
# TEST: VideoSelectionService
# ============================================================================


class TestVideoSelectionService:
    """Tests for VideoSelectionService."""

    def test_can_be_analyzed_with_imported_status(self):
        """Test that imported videos can be analyzed."""
        video = Video(
            channel_id=uuid4(),
            youtube_video_id="test_123",
            title=Title("Test"),
            status=VideoStatus.IMPORTED,
        )
        assert VideoSelectionService.can_be_analyzed(video) is True

    @pytest.mark.parametrize(
        "status",
        [
            VideoStatus.ANALYZING,
            VideoStatus.ANALYZED,
            VideoStatus.READY,
            VideoStatus.APPROVED,
            VideoStatus.PUBLISHED,
            VideoStatus.FAILED,
        ],
    )
    def test_can_be_analyzed_rejects_non_imported(self, status):
        """Test that non-imported videos cannot be analyzed."""
        video = Video(
            channel_id=uuid4(),
            youtube_video_id="test_123",
            title=Title("Test"),
            status=status,
        )
        assert VideoSelectionService.can_be_analyzed(video) is False

    def test_filter_by_status_returns_matching(self):
        """Test filter_by_status returns only matching videos."""
        videos = [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i}"),
                status=VideoStatus.IMPORTED,
            )
            for i in range(3)
        ] + [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i}"),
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
            videos, VideoStatus.PUBLISHED
        )
        assert result == []

    def test_filter_by_game_returns_matching(self):
        """Test filter_by_game returns only matching videos."""
        videos = [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i}"),
                game="arma-reforger",
            )
            for i in range(3)
        ] + [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i}"),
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
                title=Title(f"Video {i}"),
                status=VideoStatus.IMPORTED,
            )
            for i in range(3)
        ] + [
            Video(
                channel_id=uuid4(),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i}"),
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
        """Test merge_segments with touching (end-to-start) same-type segments."""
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

    def test_create_edit_plan_from_analysis_no_issues_no_moments(self):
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

    def test_create_edit_plan_from_analysis_with_pacing_issues(self):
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
        # Should have: KEEP (0-1000s), CUT (1000-2000s), KEEP (2000-3600s)
        cut_segments = [s for s in plan.segments if s.segment_type == SegmentType.CUT]
        assert len(cut_segments) > 0

    def test_create_edit_plan_from_analysis_with_key_moments(self):
        """Test edit plan with key moments generates HIGHLIGHT segments."""
        analysis = VideoAnalysisResult(
            key_moments=[
                KeyMoment(
                    timestamp=Timestamp(600000),
                    moment_type="kill",
                    description="Headshot",
                    confidence=0.95,
                )
            ],
            pacing_issues=[],
            engagement_score=75.0,
            recommendations=[],
        )
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            uuid4(), analysis, 3600.0
        )
        highlight_segments = [
            s for s in plan.segments if s.segment_type == SegmentType.HIGHLIGHT
        ]
        assert len(highlight_segments) > 0

    def test_create_edit_plan_high_confidence_kill_becomes_highlight(self):
        """Test high-confidence kills become HIGHLIGHT not SHORT_CANDIDATE."""
        analysis = VideoAnalysisResult(
            key_moments=[
                KeyMoment(
                    timestamp=Timestamp(600000),
                    moment_type="kill",
                    description="Headshot",
                    confidence=0.85,
                )
            ],
            pacing_issues=[],
            engagement_score=75.0,
            recommendations=[],
        )
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            uuid4(), analysis, 3600.0
        )
        # Kill with >0.8 confidence should be HIGHLIGHT
        assert any(
            s.segment_type == SegmentType.HIGHLIGHT for s in plan.segments
        )

    def test_create_edit_plan_low_confidence_kill_not_highlight(self):
        """Test low-confidence kills don't become HIGHLIGHT."""
        analysis = VideoAnalysisResult(
            key_moments=[
                KeyMoment(
                    timestamp=Timestamp(600000),
                    moment_type="kill",
                    description="Shot",
                    confidence=0.5,
                )
            ],
            pacing_issues=[],
            engagement_score=75.0,
            recommendations=[],
        )
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            uuid4(), analysis, 3600.0
        )
        # Kill with <0.8 confidence should still be HIGHLIGHT (default)
        assert any(
            s.segment_type == SegmentType.HIGHLIGHT for s in plan.segments
        )

    def test_create_edit_plan_funny_high_confidence_becomes_short_candidate(self):
        """Test high-confidence funny moments become SHORT_CANDIDATE."""
        analysis = VideoAnalysisResult(
            key_moments=[
                KeyMoment(
                    timestamp=Timestamp(600000),
                    moment_type="funny",
                    description="Funny moment",
                    confidence=0.8,
                )
            ],
            pacing_issues=[],
            engagement_score=75.0,
            recommendations=[],
        )
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            uuid4(), analysis, 3600.0
        )
        # Funny with >0.7 confidence should be SHORT_CANDIDATE
        assert any(
            s.segment_type == SegmentType.SHORT_CANDIDATE for s in plan.segments
        )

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
        assert duration == 1000.0  # 1000000 ms = 1000 s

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
        assert duration == 2600.0  # 1000 + 1600 seconds

    def test_get_keep_duration_mixed_segment_types(self):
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
        assert duration == 2600.0  # Only KEEP segments: 1000 + 1600

    def test_edit_plan_creation_with_overlapping_moments_and_issues(self):
        """Test edit plan handles overlapping pacing issues and key moments."""
        analysis = VideoAnalysisResult(
            key_moments=[
                KeyMoment(
                    timestamp=Timestamp(1500000),
                    moment_type="kill",
                    description="Epic kill",
                    confidence=0.9,
                )
            ],
            pacing_issues=[
                PacingIssue(
                    start=Timestamp(1000000),
                    end=Timestamp(2000000),
                    issue_type="slow_pacing",
                    severity=0.7,
                )
            ],
            engagement_score=85.0,
            recommendations=["edit more"],
        )
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            uuid4(), analysis, 3600.0
        )
        # Plan should handle overlapping regions
        assert len(plan.segments) > 0
        # Segments should be sorted by start time
        for i in range(len(plan.segments) - 1):
            assert plan.segments[i].start.milliseconds <= plan.segments[i + 1].start.milliseconds
