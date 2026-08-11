"""Complete generate SEO tests — ETAPA 8: SEO >= 90%."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.application.use_cases.seo.generate_seo import (
    GenerateSeoUseCase,
    SeoGenerationError,
    VideoNotFoundError,
)
from src.domain.entities.video import Video
from src.domain.value_objects.title import Title


@pytest.mark.unit
class TestGenerateSeoUseCase:
    """Complete test suite for GenerateSeoUseCase."""

    @pytest.fixture
    def mocks(self):
        """Setup mocks."""
        return {
            "video_repo": AsyncMock(),
            "analysis_repo": AsyncMock(),
            "seo_provider": AsyncMock(),
        }

    @pytest.fixture
    def sample_video(self):
        """Create sample video."""
        return Video(
            channel_id=uuid4(),
            youtube_video_id="test_seo_001",
            title=Title("Test SEO Video"),
            game="arma-reforger",
            description="Test video for SEO",
            duration_seconds=1800.0,
        )

    @pytest.fixture
    def sample_seo_result(self):
        """Create sample SEO generation result."""
        return MagicMock(
            seo_score=0.92,
            title_candidates=[
                "Best Arma 3 Tactical Guide 2024 | Gameplay Tips",
                "Arma Reforger Best Tactics | Ultimate Guide",
                "Gaming Tips for Arma Reforger 2024",
            ],
            description="A comprehensive guide to tactical gameplay in Arma Reforger...",
            keywords=["arma", "gaming", "tactics", "guide", "reforger"],
            tags=["gaming", "fps", "military", "tactics", "pc"],
            hashtags=["#Arma", "#Gaming", "#Tactics"],
            search_intent="tutorial",
            recommendations=[
                "Focus on high-value keywords in title",
                "Increase video length to 15+ minutes",
                "Add more B-roll footage",
            ],
        )

    @pytest.fixture
    def sample_edit_plan(self):
        """Create sample edit plan."""
        plan = MagicMock()
        plan.segments = [
            MagicMock(action="keep", duration_seconds=900),
            MagicMock(action="cut", duration_seconds=150),
            MagicMock(action="keep", duration_seconds=750),
        ]

        def total_keep_duration():
            mock = MagicMock()
            mock.seconds = 1650
            return mock

        def total_cut_duration():
            mock = MagicMock()
            mock.seconds = 150
            return mock

        plan.total_keep_duration = total_keep_duration
        plan.total_cut_duration = total_cut_duration
        return plan

    # ========================================================================
    # TEST: VIDEO NOT FOUND
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_video_not_found(self, mocks):
        """Test SEO generation fails when video not found."""
        video_id = uuid4()
        mocks["video_repo"].find_by_id.return_value = None

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        with pytest.raises(VideoNotFoundError, match="not found"):
            await use_case.execute(video_id)

    # ========================================================================
    # TEST: HAPPY PATH - WITH ANALYSIS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_success_with_analysis(
        self, mocks, sample_video, sample_seo_result, sample_edit_plan
    ):
        """Test successful SEO generation with existing analysis."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = sample_edit_plan
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        assert result["status"] == "success"
        assert result["video_id"] == str(sample_video.id)
        assert result["seo_score"] == 0.92
        assert len(result["keywords"]) == 5
        assert mocks["analysis_repo"].save_seo_analysis.called

    # ========================================================================
    # TEST: HAPPY PATH - WITHOUT ANALYSIS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_success_without_analysis(
        self, mocks, sample_video, sample_seo_result
    ):
        """Test successful SEO generation without prior analysis."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        assert result["status"] == "success"
        assert result["video_id"] == str(sample_video.id)
        assert result["seo_score"] == 0.92
        # Verify SEO provider was called with analysis_data=None
        call_args = mocks["seo_provider"].generate_seo.call_args
        assert call_args.kwargs["analysis"] is None

    # ========================================================================
    # TEST: SEO PROVIDER ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_provider_error(self, mocks, sample_video):
        """Test SEO generation fails on provider error."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.side_effect = Exception("API error")

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        with pytest.raises(SeoGenerationError, match="SEO generation failed"):
            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: REPOSITORY SAVE ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_save_error(self, mocks, sample_video, sample_seo_result):
        """Test SEO generation fails on save error."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result
        mocks["analysis_repo"].save_seo_analysis.side_effect = Exception("DB error")

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        with pytest.raises(SeoGenerationError, match="SEO generation failed"):
            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: TITLE CANDIDATES
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_uses_first_title_candidate(
        self, mocks, sample_video, sample_seo_result
    ):
        """Test that SEO uses first title candidate."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        # Should use first candidate
        assert result["title"] == sample_seo_result.title_candidates[0]
        assert result["title_candidates"] == sample_seo_result.title_candidates

    @pytest.mark.asyncio
    async def test_generate_seo_falls_back_to_video_title(
        self, mocks, sample_video, sample_seo_result
    ):
        """Test that SEO falls back to video title if no candidates."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None

        # SEO result with empty title_candidates
        seo_result_no_candidates = MagicMock(
            seo_score=0.85,
            title_candidates=[],
            description="Generated description",
            keywords=["keyword1", "keyword2"],
            tags=["tag1", "tag2"],
            hashtags=["#tag1"],
            search_intent="general",
            recommendations=[],
        )

        mocks["seo_provider"].generate_seo.return_value = seo_result_no_candidates

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        # Should use video's original title
        assert result["title"] == sample_video.title.value

    # ========================================================================
    # TEST: RETURN VALUE STRUCTURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_return_structure(self, mocks, sample_video, sample_seo_result):
        """Test SEO generation returns all required fields."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        # Check all required fields
        required_fields = [
            "video_id",
            "status",
            "title",
            "description_length",
            "tags_count",
            "hashtags_count",
            "keywords",
            "seo_score",
            "search_intent",
            "recommendations",
            "title_candidates",
        ]

        for field in required_fields:
            assert field in result, f"Missing field: {field}"

    # ========================================================================
    # TEST: COUNTS CALCULATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_counts(self, mocks, sample_video, sample_seo_result):
        """Test that SEO calculates counts correctly."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        # Check counts match
        assert result["tags_count"] == len(sample_seo_result.tags)
        assert result["hashtags_count"] == len(sample_seo_result.hashtags)
        assert result["description_length"] == len(sample_seo_result.description)

    # ========================================================================
    # TEST: ANALYSIS DATA PASSED TO PROVIDER
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_passes_analysis_to_provider(
        self, mocks, sample_video, sample_seo_result, sample_edit_plan
    ):
        """Test that analysis data is passed to SEO provider."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = sample_edit_plan
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        # Verify provider was called with analysis data
        call_kwargs = mocks["seo_provider"].generate_seo.call_args.kwargs
        assert call_kwargs["analysis"] is not None
        assert call_kwargs["analysis"]["keep_duration"] == 1650
        assert call_kwargs["analysis"]["cut_duration"] == 150

    # ========================================================================
    # TEST: VIDEO METADATA IN PROVIDER CALL
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_provides_metadata_to_provider(
        self, mocks, sample_video, sample_seo_result
    ):
        """Test that video metadata is passed to provider."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        # Verify metadata was passed
        call_kwargs = mocks["seo_provider"].generate_seo.call_args.kwargs
        metadata = call_kwargs["metadata"]

        assert metadata["title"] == sample_video.title.value
        assert metadata["game"] == sample_video.game
        assert metadata["youtube_video_id"] == sample_video.youtube_video_id
        assert metadata["video_duration_seconds"] == sample_video.duration_seconds

    # ========================================================================
    # TEST: SEARCH INTENT
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_includes_search_intent(
        self, mocks, sample_video, sample_seo_result
    ):
        """Test that search intent is included in result."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        assert result["search_intent"] == sample_seo_result.search_intent

    # ========================================================================
    # TEST: RECOMMENDATIONS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_includes_recommendations(
        self, mocks, sample_video, sample_seo_result
    ):
        """Test that recommendations are included in result."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        assert result["recommendations"] == sample_seo_result.recommendations
        assert len(result["recommendations"]) > 0

    # ========================================================================
    # TEST: TRANSCRIPT GENERATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_generates_transcript(self, mocks, sample_video, sample_seo_result):
        """Test that SEO generates placeholder transcript."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        # Verify transcript was passed to provider
        call_kwargs = mocks["seo_provider"].generate_seo.call_args.kwargs
        transcript = call_kwargs["transcript"]

        assert sample_video.title.value in transcript
        assert "gaming video" in transcript.lower()

    # ========================================================================
    # TEST: SCORE VALUE PASSTHROUGH
    # ========================================================================

    @pytest.mark.asyncio
    async def test_generate_seo_score_passthrough(self, mocks, sample_video, sample_seo_result):
        """Test that SEO score is passed through to result."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].find_edit_plan_by_video.return_value = None
        mocks["seo_provider"].generate_seo.return_value = sample_seo_result

        use_case = GenerateSeoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["seo_provider"],
        )

        result = await use_case.execute(sample_video.id)

        assert result["seo_score"] == sample_seo_result.seo_score
        assert result["seo_score"] == 0.92
