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
    async def test_analyze_success(self, mocks, sample_video, sample_analysis, sample_edit_plan):
        """Test successful video analysis."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.return_value = sample_analysis

        with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
            probe_result = MagicMock(
                duration_seconds=1800.0,
                width=1920,
                height=1080,
                fps=60,
            )
            MockProbe.probe_video.return_value = probe_result

            with patch(
                "src.application.use_cases.video.analyze_video.FFMpegProcessor"
            ) as MockFFmpeg:
                MockFFmpeg.extract_frames.return_value = [f"frame_{i}.png" for i in range(10)]
                MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                with patch(
                    "src.application.use_cases.video.analyze_video.VideoAnalysisService"
                ) as MockService:
                    MockService.create_edit_plan_from_analysis.return_value = sample_edit_plan
                    MockService.get_cut_duration.return_value = 150.0
                    MockService.get_keep_duration.return_value = 1650.0

                    with patch("os.path.exists", return_value=True):
                        use_case = AnalyzeVideoUseCase(
                            mocks["video_repo"],
                            mocks["analysis_repo"],
                            mocks["ai_provider"],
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
    async def test_analyze_video_file_not_found(self, mocks, sample_video):
        """Test analysis fails when video file doesn't exist."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        with patch("os.path.exists", return_value=False):
            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
            )

            with pytest.raises(AnalysisError, match="Video file not found"):
                await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: FFPROBE ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_ffprobe_error(self, mocks, sample_video):
        """Test analysis fails on FFProbe error."""
        mocks["video_repo"].find_by_id.return_value = sample_video

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                from src.infrastructure.video.ffprobe import FFProbeError

                MockProbe.probe_video.side_effect = FFProbeError("Invalid video format")

                use_case = AnalyzeVideoUseCase(
                    mocks["video_repo"],
                    mocks["analysis_repo"],
                    mocks["ai_provider"],
                )

                with pytest.raises(AnalysisError, match="Video probe failed"):
                    await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: AI PROVIDER ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_ai_provider_error(self, mocks, sample_video):
        """Test analysis fails on AI provider error."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.side_effect = Exception("AI API error")

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                probe_result = MagicMock(
                    duration_seconds=1800.0,
                    width=1920,
                    height=1080,
                    fps=60,
                )
                MockProbe.probe_video.return_value = probe_result

                with patch(
                    "src.application.use_cases.video.analyze_video.FFMpegProcessor"
                ) as MockFFmpeg:
                    MockFFmpeg.extract_frames.return_value = [f"frame_{i}.png" for i in range(10)]
                    MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                    use_case = AnalyzeVideoUseCase(
                        mocks["video_repo"],
                        mocks["analysis_repo"],
                        mocks["ai_provider"],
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
        self, mocks, sample_video, sample_analysis, sample_edit_plan
    ):
        """Test analysis fails on analysis repo save error."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.return_value = sample_analysis
        mocks["analysis_repo"].save_edit_plan.side_effect = Exception("DB error")

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                probe_result = MagicMock(
                    duration_seconds=1800.0,
                    width=1920,
                    height=1080,
                    fps=60,
                )
                MockProbe.probe_video.return_value = probe_result

                with patch(
                    "src.application.use_cases.video.analyze_video.FFMpegProcessor"
                ) as MockFFmpeg:
                    MockFFmpeg.extract_frames.return_value = [f"frame_{i}.png" for i in range(10)]
                    MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                    with patch(
                        "src.application.use_cases.video.analyze_video.VideoAnalysisService"
                    ) as MockService:
                        MockService.create_edit_plan_from_analysis.return_value = sample_edit_plan
                        MockService.get_cut_duration.return_value = 150.0
                        MockService.get_keep_duration.return_value = 1650.0

                        use_case = AnalyzeVideoUseCase(
                            mocks["video_repo"],
                            mocks["analysis_repo"],
                            mocks["ai_provider"],
                        )

                        with pytest.raises(AnalysisError, match="Analysis failed"):
                            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: PROBES VIDEO METADATA
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_probes_video_metadata(
        self, mocks, sample_video, sample_analysis, sample_edit_plan
    ):
        """Test that analysis probes video for metadata."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.return_value = sample_analysis

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                probe_result = MagicMock(
                    duration_seconds=1800.0,
                    width=1920,
                    height=1080,
                    fps=60,
                )
                MockProbe.probe_video.return_value = probe_result

                with patch(
                    "src.application.use_cases.video.analyze_video.FFMpegProcessor"
                ) as MockFFmpeg:
                    MockFFmpeg.extract_frames.return_value = [f"frame_{i}.png" for i in range(10)]
                    MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                    with patch(
                        "src.application.use_cases.video.analyze_video.VideoAnalysisService"
                    ) as MockService:
                        MockService.create_edit_plan_from_analysis.return_value = sample_edit_plan
                        MockService.get_cut_duration.return_value = 150.0
                        MockService.get_keep_duration.return_value = 1650.0

                        use_case = AnalyzeVideoUseCase(
                            mocks["video_repo"],
                            mocks["analysis_repo"],
                            mocks["ai_provider"],
                        )

                        result = await use_case.execute(sample_video.id)

                        # Verify probe was called
                        MockProbe.probe_video.assert_called_once()
                        assert result["duration_seconds"] == 1800.0

    # ========================================================================
    # TEST: COMPRESSION RATIO CALCULATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_compression_ratio(
        self, mocks, sample_video, sample_analysis, sample_edit_plan
    ):
        """Test that compression ratio is calculated correctly."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.return_value = sample_analysis

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                probe_result = MagicMock(
                    duration_seconds=1800.0,
                    width=1920,
                    height=1080,
                    fps=60,
                )
                MockProbe.probe_video.return_value = probe_result

                with patch(
                    "src.application.use_cases.video.analyze_video.FFMpegProcessor"
                ) as MockFFmpeg:
                    MockFFmpeg.extract_frames.return_value = [f"frame_{i}.png" for i in range(10)]
                    MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                    with patch(
                        "src.application.use_cases.video.analyze_video.VideoAnalysisService"
                    ) as MockService:
                        MockService.create_edit_plan_from_analysis.return_value = sample_edit_plan
                        # 300 seconds cut, 1500 seconds kept = 300/1800 = 0.1667 cut, 0.8333 compression
                        MockService.get_cut_duration.return_value = 300.0
                        MockService.get_keep_duration.return_value = 1500.0

                        use_case = AnalyzeVideoUseCase(
                            mocks["video_repo"],
                            mocks["analysis_repo"],
                            mocks["ai_provider"],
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
        self, mocks, sample_video, sample_analysis, sample_edit_plan
    ):
        """Test analysis returns all required fields."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.return_value = sample_analysis

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                probe_result = MagicMock(
                    duration_seconds=1800.0,
                    width=1920,
                    height=1080,
                    fps=60,
                )
                MockProbe.probe_video.return_value = probe_result

                with patch(
                    "src.application.use_cases.video.analyze_video.FFMpegProcessor"
                ) as MockFFmpeg:
                    MockFFmpeg.extract_frames.return_value = [f"frame_{i}.png" for i in range(10)]
                    MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                    with patch(
                        "src.application.use_cases.video.analyze_video.VideoAnalysisService"
                    ) as MockService:
                        MockService.create_edit_plan_from_analysis.return_value = sample_edit_plan
                        MockService.get_cut_duration.return_value = 150.0
                        MockService.get_keep_duration.return_value = 1650.0

                        use_case = AnalyzeVideoUseCase(
                            mocks["video_repo"],
                            mocks["analysis_repo"],
                            mocks["ai_provider"],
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
        self, mocks, sample_video, sample_analysis, sample_edit_plan
    ):
        """Test that analysis extracts frames correctly."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.return_value = sample_analysis

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                probe_result = MagicMock(
                    duration_seconds=1800.0,
                    width=1920,
                    height=1080,
                    fps=60,
                )
                MockProbe.probe_video.return_value = probe_result

                with patch(
                    "src.application.use_cases.video.analyze_video.FFMpegProcessor"
                ) as MockFFmpeg:
                    frame_list = [f"frame_{i}.png" for i in range(10)]
                    MockFFmpeg.extract_frames.return_value = frame_list
                    MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                    with patch(
                        "src.application.use_cases.video.analyze_video.VideoAnalysisService"
                    ) as MockService:
                        MockService.create_edit_plan_from_analysis.return_value = sample_edit_plan
                        MockService.get_cut_duration.return_value = 150.0
                        MockService.get_keep_duration.return_value = 1650.0

                        use_case = AnalyzeVideoUseCase(
                            mocks["video_repo"],
                            mocks["analysis_repo"],
                            mocks["ai_provider"],
                        )

                        result = await use_case.execute(sample_video.id)

                        # Verify frames were extracted and count is in result
                        MockFFmpeg.extract_frames.assert_called_once()
                        assert result is not None  # Analysis completed

    # ========================================================================
    # TEST: AUDIO EXTRACTION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_extracts_audio(
        self, mocks, sample_video, sample_analysis, sample_edit_plan
    ):
        """Test that analysis extracts audio correctly."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.return_value = sample_analysis

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                probe_result = MagicMock(
                    duration_seconds=1800.0,
                    width=1920,
                    height=1080,
                    fps=60,
                )
                MockProbe.probe_video.return_value = probe_result

                with patch(
                    "src.application.use_cases.video.analyze_video.FFMpegProcessor"
                ) as MockFFmpeg:
                    MockFFmpeg.extract_frames.return_value = [f"frame_{i}.png" for i in range(10)]
                    MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                    with patch(
                        "src.application.use_cases.video.analyze_video.VideoAnalysisService"
                    ) as MockService:
                        MockService.create_edit_plan_from_analysis.return_value = sample_edit_plan
                        MockService.get_cut_duration.return_value = 150.0
                        MockService.get_keep_duration.return_value = 1650.0

                        use_case = AnalyzeVideoUseCase(
                            mocks["video_repo"],
                            mocks["analysis_repo"],
                            mocks["ai_provider"],
                        )

                        result = await use_case.execute(sample_video.id)

                        # Verify audio was extracted
                        MockFFmpeg.extract_audio.assert_called_once()
                        assert result is not None

    # ========================================================================
    # TEST: CUSTOM STORAGE PATH
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_with_custom_storage_path(
        self, mocks, sample_video, sample_analysis, sample_edit_plan
    ):
        """Test analysis with custom storage path."""
        custom_path = "/custom/storage"
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["ai_provider"].analyze_video.return_value = sample_analysis

        with patch("os.path.exists", return_value=True):
            with patch("src.application.use_cases.video.analyze_video.FFProbeWrapper") as MockProbe:
                probe_result = MagicMock(
                    duration_seconds=1800.0,
                    width=1920,
                    height=1080,
                    fps=60,
                )
                MockProbe.probe_video.return_value = probe_result

                with patch(
                    "src.application.use_cases.video.analyze_video.FFMpegProcessor"
                ) as MockFFmpeg:
                    MockFFmpeg.extract_frames.return_value = [f"frame_{i}.png" for i in range(10)]
                    MockFFmpeg.extract_audio.return_value = "/tmp/audio.wav"

                    with patch(
                        "src.application.use_cases.video.analyze_video.VideoAnalysisService"
                    ) as MockService:
                        MockService.create_edit_plan_from_analysis.return_value = sample_edit_plan
                        MockService.get_cut_duration.return_value = 150.0
                        MockService.get_keep_duration.return_value = 1650.0

                        use_case = AnalyzeVideoUseCase(
                            mocks["video_repo"],
                            mocks["analysis_repo"],
                            mocks["ai_provider"],
                            storage_path=custom_path,
                        )

                        result = await use_case.execute(sample_video.id)

                        assert result["status"] == "success"
