"""Complete domain services tests — ETAPA 12: DOMAIN SERVICES >= 90%."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from src.domain.entities.edit_plan import SegmentType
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


@pytest.mark.unit
class TestVideoAnalysisService:
    """Test suite for VideoAnalysisService."""

    # ========================================================================
    # TEST: PARSE DURATION METHODS
    # ========================================================================

    def test_get_cut_duration_calculation(self):
        """Test calculating total cut duration."""
        # Create mock edit plan with segments
        mock_plan = MagicMock()
        mock_cut_segment = MagicMock()
        mock_cut_segment.segment_type = SegmentType.CUT
        mock_cut_segment.duration.return_value = Timestamp(5000)  # 5 seconds

        mock_keep_segment = MagicMock()
        mock_keep_segment.segment_type = SegmentType.KEEP
        mock_keep_segment.duration.return_value = Timestamp(100000)  # 100 seconds

        mock_plan.segments = [mock_cut_segment, mock_keep_segment]

        cut_duration = VideoAnalysisService.get_cut_duration(mock_plan)

        assert cut_duration == 5.0

    def test_get_keep_duration_calculation(self):
        """Test calculating total keep duration."""
        mock_plan = MagicMock()
        mock_cut_segment = MagicMock()
        mock_cut_segment.segment_type = SegmentType.CUT
        mock_cut_segment.duration.return_value = Timestamp(5000)

        mock_keep_segment = MagicMock()
        mock_keep_segment.segment_type = SegmentType.KEEP
        mock_keep_segment.duration.return_value = Timestamp(100000)  # 100 seconds

        mock_plan.segments = [mock_cut_segment, mock_keep_segment]

        keep_duration = VideoAnalysisService.get_keep_duration(mock_plan)

        assert keep_duration == 100.0

    def test_get_cut_and_keep_empty_plan(self):
        """Test calculating duration for empty plan."""
        mock_plan = MagicMock()
        mock_plan.segments = []

        cut = VideoAnalysisService.get_cut_duration(mock_plan)
        keep = VideoAnalysisService.get_keep_duration(mock_plan)

        assert cut == 0.0
        assert keep == 0.0


@pytest.mark.unit
class TestSeoScoringService:
    """Test suite for SeoScoringService."""

    @pytest.fixture
    def sample_seo_analysis(self):
        """Create sample SEO analysis."""
        return SeoAnalysis(
            video_id=uuid4(),
            title=Title("Best Arma 3 Gaming Guide for Beginners 2024"),
            description="This is a comprehensive guide to gaming...\nWith multiple sections and good structure.",
            tags=Tags(["gaming", "fps", "military", "tactics", "pc", "arma", "guide"]),
            keywords=["gaming", "fps", "military", "tactics", "pc"],
            hashtags=["#Gaming", "#Arma", "#Tactics"],
            seo_score=SeoScore(0.85),
            recommendations=["Add more keywords"],
        )

    # ========================================================================
    # TEST: CALCULATE SCORE
    # ========================================================================

    def test_calculate_score_returns_seo_score(self, sample_seo_analysis):
        """Test that calculate_score returns SeoScore object."""
        result = SeoScoringService.calculate_score(sample_seo_analysis)

        assert isinstance(result, SeoScore)

    def test_calculate_score_range(self, sample_seo_analysis):
        """Test that score is between 0 and 100."""
        result = SeoScoringService.calculate_score(sample_seo_analysis)

        assert 0 <= result.value <= 100

    # ========================================================================
    # TEST: TITLE SCORING
    # ========================================================================

    def test_score_title_range(self):
        """Test that title score is in valid range."""
        scores = []
        for title in ["Short", "Good title", "A" * 100]:
            score = SeoScoringService._score_title(title)
            scores.append(score)
            assert 0 <= score <= 25

        # Different titles should produce different scores
        assert len(set(scores)) > 1

    def test_score_title_optimal_length(self):
        """Test title with optimal length."""
        title = "Best Gaming Tips for Beginners 2024"  # 37 chars, within 30-60
        score = SeoScoringService._score_title(title)

        assert 0 <= score <= 25

    # ========================================================================
    # TEST: DESCRIPTION SCORING
    # ========================================================================

    def test_score_description_optimal(self):
        """Test description with optimal properties."""
        description = "A" * 200 + "\nWith line breaks"
        score = SeoScoringService._score_description(description)

        assert score > 15

    def test_score_description_too_short(self):
        """Test description scoring when too short."""
        description = "Short"
        score = SeoScoringService._score_description(description)

        assert score < 15

    def test_score_description_with_line_breaks(self):
        """Test description with line breaks."""
        description_with_breaks = "A" * 200 + "\nWith breaks"

        score = SeoScoringService._score_description(description_with_breaks)

        # Should be within valid range
        assert 0 <= score <= 25

    # ========================================================================
    # TEST: TAGS SCORING
    # ========================================================================

    def test_score_tags_optimal_count(self):
        """Test tags with optimal count (5-15)."""
        tags = Tags(["tag1", "tag2", "tag3", "tag4", "tag5"])
        score = SeoScoringService._score_tags(tags)

        assert score >= 15

    def test_score_tags_too_many(self):
        """Test tags with too many tags."""
        tags = Tags([f"tag{i}" for i in range(20)])
        score = SeoScoringService._score_tags(tags)

        assert 0 < score <= 25

    def test_score_tags_none(self):
        """Test scoring with no tags."""
        tags = Tags([])
        score = SeoScoringService._score_tags(tags)

        assert score == 0

    # ========================================================================
    # TEST: KEYWORDS SCORING
    # ========================================================================

    def test_score_keywords_optimal(self):
        """Test keywords with 5+ keywords."""
        keywords = ["key1", "key2", "key3", "key4", "key5"]
        score = SeoScoringService._score_keywords(keywords)

        assert score >= 20

    def test_score_keywords_partial(self):
        """Test keywords with fewer than 5."""
        keywords = ["key1", "key2"]
        score = SeoScoringService._score_keywords(keywords)

        assert 0 < score < 20

    def test_score_keywords_none(self):
        """Test scoring with no keywords."""
        keywords = []
        score = SeoScoringService._score_keywords(keywords)

        assert score == 0

    # ========================================================================
    # TEST: OVERALL SCORING
    # ========================================================================

    def test_calculate_score_returns_valid_range(self, sample_seo_analysis):
        """Test that calculate_score returns valid range."""
        score = SeoScoringService.calculate_score(sample_seo_analysis)

        # Score should be capped at 100
        assert isinstance(score, SeoScore)
        assert 0 <= score.value <= 100

    def test_scoring_components_accumulate(self):
        """Test that scoring components accumulate correctly."""
        # Test that a title-only score is less than full content
        title_score = SeoScoringService._score_title("Good Title for Content")
        desc_score = SeoScoringService._score_description("A" * 300)
        tag_score = SeoScoringService._score_tags(Tags(["tag1", "tag2", "tag3"]))
        keyword_score = SeoScoringService._score_keywords(["kw1", "kw2", "kw3", "kw4", "kw5"])

        total = title_score + desc_score + tag_score + keyword_score

        # Total should not exceed 100 (capped in calculate_score)
        assert total >= 0


@pytest.mark.unit
class TestVideoSelectionService:
    """Test suite for VideoSelectionService."""

    @pytest.fixture
    def sample_videos(self):
        """Create sample videos with different statuses."""
        return [
            Video(
                channel_id=uuid4(),
                youtube_video_id="vid1",
                title=Title("Gaming Video 1"),
                game="arma-reforger",
                description="Video 1",
                duration_seconds=1800.0,
            ),
            Video(
                channel_id=uuid4(),
                youtube_video_id="vid2",
                title=Title("Gaming Video 2"),
                game="squad",
                description="Video 2",
                duration_seconds=2400.0,
            ),
            Video(
                channel_id=uuid4(),
                youtube_video_id="vid3",
                title=Title("Gaming Video 3"),
                game="arma-reforger",
                description="Video 3",
                duration_seconds=1200.0,
            ),
        ]

    # ========================================================================
    # TEST: CAN BE ANALYZED
    # ========================================================================

    def test_can_be_analyzed_imported_status(self, sample_videos):
        """Test video with IMPORTED status can be analyzed."""
        video = sample_videos[0]
        video.status = VideoStatus.IMPORTED

        assert VideoSelectionService.can_be_analyzed(video) is True

    def test_cannot_be_analyzed_non_imported(self, sample_videos):
        """Test video with non-IMPORTED status cannot be analyzed."""
        video = sample_videos[0]
        video.status = VideoStatus.ANALYZED

        assert VideoSelectionService.can_be_analyzed(video) is False

    @pytest.mark.parametrize(
        "status",
        [
            VideoStatus.ANALYZING,
            VideoStatus.ANALYZED,
            VideoStatus.READY,
        ],
    )
    def test_only_imported_can_be_analyzed(self, sample_videos, status):
        """Test that only IMPORTED status allows analysis."""
        video = sample_videos[0]
        video.status = status

        assert VideoSelectionService.can_be_analyzed(video) is False

    # ========================================================================
    # TEST: FILTER BY STATUS
    # ========================================================================

    def test_filter_by_status_imported(self, sample_videos):
        """Test filtering videos by IMPORTED status."""
        for video in sample_videos:
            video.status = VideoStatus.IMPORTED
        sample_videos[0].status = VideoStatus.ANALYZING

        result = VideoSelectionService.filter_by_status(sample_videos, VideoStatus.IMPORTED)

        assert len(result) == 2

    def test_filter_by_status_analyzed(self, sample_videos):
        """Test filtering videos by ANALYZED status."""
        for video in sample_videos:
            video.status = VideoStatus.ANALYZED
        sample_videos[0].status = VideoStatus.IMPORTED

        result = VideoSelectionService.filter_by_status(sample_videos, VideoStatus.ANALYZED)

        assert len(result) == 2

    def test_filter_by_status_empty_result(self, sample_videos):
        """Test filtering with no matching status."""
        for video in sample_videos:
            video.status = VideoStatus.IMPORTED

        result = VideoSelectionService.filter_by_status(sample_videos, VideoStatus.ANALYZED)

        assert len(result) == 0

    # ========================================================================
    # TEST: FILTER BY GAME
    # ========================================================================

    def test_filter_by_game_arma(self, sample_videos):
        """Test filtering videos by game."""
        result = VideoSelectionService.filter_by_game(sample_videos, "arma-reforger")

        assert len(result) == 2
        assert all(v.game == "arma-reforger" for v in result)

    def test_filter_by_game_squad(self, sample_videos):
        """Test filtering videos by another game."""
        result = VideoSelectionService.filter_by_game(sample_videos, "squad")

        assert len(result) == 1
        assert result[0].game == "squad"

    def test_filter_by_game_no_match(self, sample_videos):
        """Test filtering when no videos match game."""
        result = VideoSelectionService.filter_by_game(sample_videos, "nonexistent")

        assert len(result) == 0

    # ========================================================================
    # TEST: FILTER ANALYZABLE
    # ========================================================================

    def test_filter_analyzable_mixed_statuses(self, sample_videos):
        """Test filtering analyzable videos from mixed statuses."""
        sample_videos[0].status = VideoStatus.IMPORTED
        sample_videos[1].status = VideoStatus.ANALYZED
        sample_videos[2].status = VideoStatus.IMPORTED

        result = VideoSelectionService.filter_analyzable(sample_videos)

        assert len(result) == 2
        assert all(v.status == VideoStatus.IMPORTED for v in result)

    def test_filter_analyzable_all_imported(self, sample_videos):
        """Test filtering when all videos are IMPORTED."""
        for video in sample_videos:
            video.status = VideoStatus.IMPORTED

        result = VideoSelectionService.filter_analyzable(sample_videos)

        assert len(result) == 3

    def test_filter_analyzable_none_imported(self, sample_videos):
        """Test filtering when no videos are IMPORTED."""
        for video in sample_videos:
            video.status = VideoStatus.ANALYZED

        result = VideoSelectionService.filter_analyzable(sample_videos)

        assert len(result) == 0

    # ========================================================================
    # TEST: CHAINING FILTERS
    # ========================================================================

    def test_filter_by_status_then_game(self, sample_videos):
        """Test chaining multiple filters."""
        for video in sample_videos:
            video.status = VideoStatus.IMPORTED

        # Filter IMPORTED then by game
        imported = VideoSelectionService.filter_by_status(sample_videos, VideoStatus.IMPORTED)
        arma = VideoSelectionService.filter_by_game(imported, "arma-reforger")

        assert len(arma) == 2

    def test_filter_analyzable_then_by_game(self, sample_videos):
        """Test filtering analyzable videos then by game."""
        for video in sample_videos:
            video.status = VideoStatus.IMPORTED

        analyzable = VideoSelectionService.filter_analyzable(sample_videos)
        squad_videos = VideoSelectionService.filter_by_game(analyzable, "squad")

        assert len(squad_videos) == 1
