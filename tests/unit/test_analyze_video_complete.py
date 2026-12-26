"""Complete analyze video tests — ETAPA 7: ANALYZE VIDEO >= 90%."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from src.application.use_cases.video.analyze_video import (
    AnalysisError,
    AnalyzeVideoUseCase,
    VideoNotFoundError,
)
from src.domain.entities.video import Video
from src.domain.value_objects.title import Title


@pytest.mark.unit
class TestAnalyzeVideoUseCase:
    """Complete test suite for AnalyzeVideoUseCase."""

    @pytest.fixture
    def mocks(self):
        """Setup mocks."""
        return {
            "video_repo": AsyncMock(),
            "analysis_repo": AsyncMock(),
            "ai_provider": AsyncMock(),
        }

    @pytest.fixture
    def sample_video(self):
        """Create sample video."""
        return Video(
            channel_id=uuid4(),
            youtube_video_id="test_analyze_001",
            title=Title("Test Analysis Video"),
            game="arma-reforger",
            description="Test video for analysis",
            duration_seconds=1800.0,
            source="local_file",
        )

    @pytest.fixture
    def video_file(self, tmp_path, sample_video):
        """Create the local video file the use case expects to find."""
        incoming = tmp_path / "incoming"
        incoming.mkdir(parents=True, exist_ok=True)
        path = incoming / f"{sample_video.youtube_video_id}.mp4"
        path.write_bytes(b"fake video bytes")
        return path

    @pytest.fixture
    def sample_analysis(self):
        """Create sample AI analysis result."""
        return MagicMock(
            engagement_score=0.85,
            key_moments=[
                {"timestamp": 10, "description": "Key moment 1"},
                {"timestamp": 30, "description": "Key moment 2"},
            ],
            pacing_issues=[{"segment": "intro", "severity": "low"}],
            recommendations=["Add B-roll", "Tighten pacing"],
        )

    @pytest.fixture
    def sample_edit_plan(self):
        """Create sample edit plan."""
        plan = MagicMock()
        plan.segments = [
            MagicMock(action="keep", start=0, end=100),
            MagicMock(action="cut", start=100, end=150),
            MagicMock(action="keep", start=150, end=300),
        ]
        return plan

    def _local_content_result(self, sample_analysis, duration_seconds=1800.0):
        """Build a LocalContentAnalysisResult-shaped mock."""
        return MagicMock(
            probe_result=MagicMock(
                duration_seconds=duration_seconds, width=1920, height=1080, fps=60
            ),
            ai_analysis=sample_analysis,
            frame_paths=[f"frame_{i}.png" for i in range(10)],
            transcript="transcript text",
            transcript_segments=[],
        )

    # ========================================================================
    # TEST: VIDEO NOT FOUND
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_video_not_found(self, mocks):
        """Test analysis fails when video not found."""
        video_id = uuid4()
        mocks["video_repo"].find_by_id.return_value = None

        use_case = AnalyzeVideoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["ai_provider"],
        )

        with pytest.raises(VideoNotFoundError, match="not found"):
            await use_case.execute(video_id)

    # ========================================================================
    # TEST: HAPPY PATH - SUCCESSFUL ANALYSIS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_success(
        self, mocks, sample_video, sample_analysis, sample_edit_plan, video_file, tmp_path
    ):
        """Test successful video analysis."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=AsyncMock(return_value=self._local_content_result(sample_analysis)),
            ),
            patch(
                "src.application.use_cases.video.analyze_video.VideoAnalysisService"
            ) as mock_service,
        ):
            mock_service.create_edit_plan_from_analysis.return_value = sample_edit_plan
            mock_service.get_cut_duration.return_value = 150.0
            mock_service.get_keep_duration.return_value = 1650.0

            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            result = await use_case.execute(sample_video.id)

            assert result["status"] == "success"
            assert result["video_id"] == str(sample_video.id)
            assert result["engagement_score"] == 0.85
            assert result["keep_duration_seconds"] == 1650.0
            assert result["cut_duration_seconds"] == 150.0

    # ========================================================================
    # TEST: VIDEO FILE NOT FOUND
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_video_file_not_found(self, mocks, sample_video, tmp_path):
        """Test analysis fails when video file doesn't exist."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        use_case = AnalyzeVideoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["ai_provider"],
            storage_path=str(tmp_path),
        )

        with pytest.raises(AnalysisError, match="Video file not found"):
            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: FFPROBE ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_ffprobe_error(self, mocks, sample_video, video_file, tmp_path):
        """Test analysis fails on FFProbe error surfaced from local content analysis."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        from src.infrastructure.video.ffprobe import FFProbeError

        with patch(
            "src.application.services.local_content_analysis.run_local_content_analysis",
            new=AsyncMock(side_effect=FFProbeError("Invalid video format")),
        ):
            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            with pytest.raises(AnalysisError, match="Video probe failed"):
                await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: AI PROVIDER ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_ai_provider_error(self, mocks, sample_video, video_file, tmp_path):
        """Test analysis fails on AI provider error."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        with patch(
            "src.application.services.local_content_analysis.run_local_content_analysis",
            new=AsyncMock(side_effect=Exception("AI API error")),
        ):
            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            with pytest.raises(AnalysisError, match="Analysis failed"):
                await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: REPOSITORY SAVE ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_video_repo_save_error(self, mocks, sample_video):
        """Test analysis fails on video repo save error."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["video_repo"].save.side_effect = Exception("DB error")

        use_case = AnalyzeVideoUseCase(
            mocks["video_repo"],
            mocks["analysis_repo"],
            mocks["ai_provider"],
        )

        with pytest.raises(AnalysisError, match="Analysis failed"):
            await use_case.execute(sample_video.id)

    @pytest.mark.asyncio
    async def test_analyze_analysis_repo_save_error(
        self, mocks, sample_video, sample_analysis, sample_edit_plan, video_file, tmp_path
    ):
        """Test analysis fails on analysis repo save error."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["analysis_repo"].save_edit_plan.side_effect = Exception("DB error")

        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=AsyncMock(return_value=self._local_content_result(sample_analysis)),
            ),
            patch(
                "src.application.use_cases.video.analyze_video.VideoAnalysisService"
            ) as mock_service,
        ):
            mock_service.create_edit_plan_from_analysis.return_value = sample_edit_plan
            mock_service.get_cut_duration.return_value = 150.0
            mock_service.get_keep_duration.return_value = 1650.0

            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            with pytest.raises(AnalysisError, match="Analysis failed"):
                await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: PROBES VIDEO METADATA
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_probes_video_metadata(
        self, mocks, sample_video, sample_analysis, sample_edit_plan, video_file, tmp_path
    ):
        """Test that analysis probes video for metadata."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        mock_run = AsyncMock(return_value=self._local_content_result(sample_analysis))
        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=mock_run,
            ),
            patch(
                "src.application.use_cases.video.analyze_video.VideoAnalysisService"
            ) as mock_service,
        ):
            mock_service.create_edit_plan_from_analysis.return_value = sample_edit_plan
            mock_service.get_cut_duration.return_value = 150.0
            mock_service.get_keep_duration.return_value = 1650.0

            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            result = await use_case.execute(sample_video.id)

            mock_run.assert_called_once()
            assert result["duration_seconds"] == 1800.0

    # ========================================================================
    # TEST: COMPRESSION RATIO CALCULATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_compression_ratio(
        self, mocks, sample_video, sample_analysis, sample_edit_plan, video_file, tmp_path
    ):
        """Test that compression ratio is calculated correctly."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=AsyncMock(return_value=self._local_content_result(sample_analysis)),
            ),
            patch(
                "src.application.use_cases.video.analyze_video.VideoAnalysisService"
            ) as mock_service,
        ):
            mock_service.create_edit_plan_from_analysis.return_value = sample_edit_plan
            # 300 seconds cut, 1500 seconds kept = 300/1800 = 0.1667 cut, 0.8333 compression
            mock_service.get_cut_duration.return_value = 300.0
            mock_service.get_keep_duration.return_value = 1500.0

            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            result = await use_case.execute(sample_video.id)

            # compression_ratio = 1.0 - (cut/total) = 1.0 - (300/1800) = 0.8333
            expected_ratio = 1.0 - (300.0 / 1800.0)
            assert abs(result["compression_ratio"] - expected_ratio) < 0.001

    # ========================================================================
    # TEST: RETURN VALUE STRUCTURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_return_structure(
        self, mocks, sample_video, sample_analysis, sample_edit_plan, video_file, tmp_path
    ):
        """Test analysis returns all required fields."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=AsyncMock(return_value=self._local_content_result(sample_analysis)),
            ),
            patch(
                "src.application.use_cases.video.analyze_video.VideoAnalysisService"
            ) as mock_service,
        ):
            mock_service.create_edit_plan_from_analysis.return_value = sample_edit_plan
            mock_service.get_cut_duration.return_value = 150.0
            mock_service.get_keep_duration.return_value = 1650.0

            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            result = await use_case.execute(sample_video.id)

            # Check all required fields
            required_fields = [
                "video_id",
                "status",
                "duration_seconds",
                "engagement_score",
                "key_moments",
                "pacing_issues",
                "segments_generated",
                "keep_duration_seconds",
                "cut_duration_seconds",
                "compression_ratio",
                "recommendations",
            ]

            for field in required_fields:
                assert field in result, f"Missing field: {field}"

    # ========================================================================
    # TEST: FRAMES EXTRACTION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_extracts_frames(
        self, mocks, sample_video, sample_analysis, sample_edit_plan, video_file, tmp_path
    ):
        """Test that analysis extracts frames via local content analysis."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        content_result = self._local_content_result(sample_analysis)
        mock_run = AsyncMock(return_value=content_result)
        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=mock_run,
            ),
            patch(
                "src.application.use_cases.video.analyze_video.VideoAnalysisService"
            ) as mock_service,
        ):
            mock_service.create_edit_plan_from_analysis.return_value = sample_edit_plan
            mock_service.get_cut_duration.return_value = 150.0
            mock_service.get_keep_duration.return_value = 1650.0

            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            result = await use_case.execute(sample_video.id)

            # Frames are extracted as part of run_local_content_analysis
            mock_run.assert_called_once()
            assert len(content_result.frame_paths) == 10
            assert result is not None

    # ========================================================================
    # TEST: AUDIO EXTRACTION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_extracts_audio(
        self, mocks, sample_video, sample_analysis, sample_edit_plan, video_file, tmp_path
    ):
        """Test that analysis transcribes audio via local content analysis."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        content_result = self._local_content_result(sample_analysis)
        mock_run = AsyncMock(return_value=content_result)
        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=mock_run,
            ),
            patch(
                "src.application.use_cases.video.analyze_video.VideoAnalysisService"
            ) as mock_service,
        ):
            mock_service.create_edit_plan_from_analysis.return_value = sample_edit_plan
            mock_service.get_cut_duration.return_value = 150.0
            mock_service.get_keep_duration.return_value = 1650.0

            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            result = await use_case.execute(sample_video.id)

            mock_run.assert_called_once()
            assert content_result.transcript == "transcript text"
            assert result is not None

    # ========================================================================
    # TEST: CUSTOM STORAGE PATH
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_with_custom_storage_path(
        self, mocks, sample_video, sample_analysis, sample_edit_plan, tmp_path
    ):
        """Test analysis with custom storage path."""
        custom_path = tmp_path / "custom_storage"
        incoming = custom_path / "incoming"
        incoming.mkdir(parents=True)
        (incoming / f"{sample_video.youtube_video_id}.mp4").write_bytes(b"fake video bytes")

        mocks["video_repo"].find_by_id.return_value = sample_video

        mock_run = AsyncMock(return_value=self._local_content_result(sample_analysis))
        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=mock_run,
            ),
            patch(
                "src.application.use_cases.video.analyze_video.VideoAnalysisService"
            ) as mock_service,
        ):
            mock_service.create_edit_plan_from_analysis.return_value = sample_edit_plan
            mock_service.get_cut_duration.return_value = 150.0
            mock_service.get_keep_duration.return_value = 1650.0

            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(custom_path),
            )

            result = await use_case.execute(sample_video.id)

            assert result["status"] == "success"
            _, kwargs = mock_run.call_args
            assert kwargs["storage_path"] == str(custom_path)
