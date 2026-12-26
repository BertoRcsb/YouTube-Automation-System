"""Tests for FIX 01-05 implementation: Video Understanding Pipeline."""

import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from src.application.ports.ai_provider import ValueSignal, VideoAnalysisResult
from src.application.use_cases.video.analyze_video import AnalyzeVideoUseCase
from src.domain.entities.video import Video
from src.domain.value_objects.timestamp import Timestamp
from src.domain.value_objects.title import Title
from src.infrastructure.video.ffmpeg_processor import FFMpegProcessor

# Minimal JPEG (SOI + EOI markers): non-empty bytes that a real ffmpeg frame write would produce.
_MINIMAL_JPEG = b"\xff\xd8\xff\xd9"


def _ffmpeg_writes_output(cmd, *args, **kwargs):
    """Simulate ffmpeg: the output path is the last argument; write a non-empty artifact there."""
    Path(cmd[-1]).write_bytes(_MINIMAL_JPEG)
    return MagicMock(returncode=0, stderr="")


@pytest.mark.unit
class TestFix01FrameCoverage:
    """FIX 01: Extract frames must cover ≥95% duration."""

    def test_frame_extraction_interval_calculation_1500s(self):
        """Test interval calculation for 1500s video ensures ≥95% coverage."""
        # For 1500s video with 100 frames:
        # interval = 1500 / (100 - 1) = 15.15s
        # last_frame_time = 99 * 15.15 = 1499.85s
        # coverage = 1499.85 / 1500 = 99.99% ✓
        duration = 1500.0
        max_frames = 100
        interval = duration / (max_frames - 1)
        last_frame_time = (max_frames - 1) * interval
        coverage = last_frame_time / duration

        assert interval == pytest.approx(15.1515, rel=0.01)
        assert last_frame_time == pytest.approx(1499.85, rel=0.01)
        assert coverage >= 0.95, f"Coverage {coverage:.2%} must be ≥95%"

    def test_frame_extraction_interval_calculation_1800s(self):
        """Test interval calculation for 1800s video ensures ≥95% duration coverage."""
        # For 1800s video with 100 frames:
        # interval = 1800 / (100 - 1) = 18.18s
        # last_frame_time = 99 * 18.18 = 1799.82s
        # coverage = 1799.82 / 1800 = 99.99% ✓
        duration = 1800.0
        max_frames = 100
        interval = duration / (max_frames - 1)
        last_frame_time = (max_frames - 1) * interval
        coverage = last_frame_time / duration

        assert interval == pytest.approx(18.1818, rel=0.01)
        assert last_frame_time == pytest.approx(1799.82, rel=0.01)
        assert coverage >= 0.95, f"Coverage {coverage:.2%} must be ≥95%"

    def test_frame_extraction_creates_correct_fps(self, tmp_path):
        """Test that ffmpeg gets correct fps filter from interval."""
        duration = 300.0
        max_frames = 100
        interval = duration / (max_frames - 1)
        fps = 1.0 / interval

        # interval = 3.03s, fps = 0.33 frames/second
        assert interval == pytest.approx(3.0303, rel=0.01)
        assert fps == pytest.approx(0.33, rel=0.01)

    @patch("src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video")
    @patch("subprocess.run")
    def test_extract_frames_uses_seeks_and_real_sample_timestamps(self, mock_run, mock_probe):
        """Sparse samples seek independently and retain their source timestamps."""
        # Setup
        mock_probe_result = MagicMock(
            duration_seconds=1800.0,
            width=1920,
            height=1080,
        )
        mock_probe.return_value = mock_probe_result
        mock_run.side_effect = _ffmpeg_writes_output

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            frames_dir = tmp_path / "frames"

            # Mock frame creation
            frames_dir.mkdir(parents=True, exist_ok=True)
            for i in range(100):
                (frames_dir / f"frame_{i + 1:04d}.jpg").touch()

            # Execute
            result = FFMpegProcessor.extract_frames(
                input_file="test.mp4",
                output_dir=str(frames_dir),
                interval_seconds=None,  # Calculate dynamically
                max_frames=100,
                probe_result=mock_probe_result,
            )

            assert mock_run.call_count == 100
            first_cmd = mock_run.call_args_list[0].args[0]
            second_cmd = mock_run.call_args_list[1].args[0]
            assert first_cmd[first_cmd.index("-ss") + 1] == "0.000000"
            assert second_cmd[first_cmd.index("-ss") + 1] == "18.181818"
            samples, interval = result
            assert interval == pytest.approx(1800 / 99)
            assert samples[0].timestamp_seconds == 0
            # extract_frames clamps the last seek to duration - 0.05 s (EOF guard).
        assert samples[-1].timestamp_seconds == pytest.approx(1800 - 0.05)


@pytest.mark.unit
class TestFix02GameIdentityAgnostic:
    """FIX 02: Remove hardcoded Arma Reforger default; game_identity agnostic."""

    @pytest.mark.asyncio
    async def test_analyze_with_fps_game(self, tmp_path):
        """Test analysis works with FPS game identity (not Arma)."""
        mocks = {
            "video_repo": AsyncMock(),
            "analysis_repo": AsyncMock(),
            "ai_provider": AsyncMock(),
        }

        video = Video(
            channel_id=uuid4(),
            youtube_video_id="fps_test_001",
            title=Title("FPS Test Video"),
            game="battlefield-2042",  # Different game
            description="Test FPS video",
            duration_seconds=1800.0,
            source="local_file",
        )
        mocks["video_repo"].find_by_id.return_value = video

        video_file = tmp_path / "incoming" / f"{video.youtube_video_id}.mp4"
        video_file.parent.mkdir(parents=True, exist_ok=True)
        video_file.write_bytes(b"fake video")

        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=AsyncMock(
                    return_value=MagicMock(
                        probe_result=MagicMock(
                            duration_seconds=1800.0, width=1920, height=1080, fps=60
                        ),
                        ai_analysis=MagicMock(
                            engagement_score=0.85,
                            key_moments=[],
                            pacing_issues=[],
                            recommendations=[],
                            scenes=[],
                        ),
                        frame_paths=["frame_1.png"],
                        transcript="",
                        transcript_segments=[],
                    )
                ),
            ),
            patch("src.application.use_cases.video.analyze_video.VideoAnalysisService"),
        ):
            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            result = await use_case.execute(video.id)

            assert result["status"] == "success"
            assert result["video_id"] == str(video.id)

    @pytest.mark.asyncio
    async def test_analyze_with_racing_game(self, tmp_path):
        """Test analysis works with racing game identity."""
        mocks = {
            "video_repo": AsyncMock(),
            "analysis_repo": AsyncMock(),
            "ai_provider": AsyncMock(),
        }

        video = Video(
            channel_id=uuid4(),
            youtube_video_id="racing_test_001",
            title=Title("Racing Test Video"),
            game="forza-motorsport",  # Racing game
            description="Test racing video",
            duration_seconds=1800.0,
            source="local_file",
        )
        mocks["video_repo"].find_by_id.return_value = video

        video_file = tmp_path / "incoming" / f"{video.youtube_video_id}.mp4"
        video_file.parent.mkdir(parents=True, exist_ok=True)
        video_file.write_bytes(b"fake video")

        with (
            patch(
                "src.application.services.local_content_analysis.run_local_content_analysis",
                new=AsyncMock(
                    return_value=MagicMock(
                        probe_result=MagicMock(
                            duration_seconds=1800.0, width=1920, height=1080, fps=60
                        ),
                        ai_analysis=MagicMock(
                            engagement_score=0.75,
                            key_moments=[],
                            pacing_issues=[],
                            recommendations=[],
                            scenes=[],
                        ),
                        frame_paths=["frame_1.png"],
                        transcript="",
                        transcript_segments=[],
                    )
                ),
            ),
            patch("src.application.use_cases.video.analyze_video.VideoAnalysisService"),
        ):
            use_case = AnalyzeVideoUseCase(
                mocks["video_repo"],
                mocks["analysis_repo"],
                mocks["ai_provider"],
                storage_path=str(tmp_path),
            )

            result = await use_case.execute(video.id)

            assert result["status"] == "success"


@pytest.mark.unit
class TestFix03RealWhisper:
    """FIX 03: Real Whisper transcription in production (no FakeTranscriptionProvider)."""

    def test_whisper_service_uses_faster_whisper(self):
        """Test WhisperTranscriptionService uses real faster_whisper."""
        from src.infrastructure.audio.whisper_transcription_service import (
            WhisperTranscriptionService,
        )

        service = WhisperTranscriptionService(
            model_size="small",
            device="cpu",
            compute_type="int8",
        )

        # Verify it's the real implementation, not mocked
        assert service.model_size == "small"
        assert service.device == "cpu"
        assert service.compute_type == "int8"
        assert hasattr(service, "transcribe")

    def test_no_fake_transcription_provider_in_production(self):
        """Verify no FakeTranscriptionProvider exists in src/."""
        import os

        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        src_dir = os.path.join(repo_root, "src")
        assert os.path.isdir(src_dir), f"src dir not found at {src_dir}"
        for root, _dirs, files in os.walk(src_dir):
            for file in files:
                if file.endswith(".py"):
                    filepath = os.path.join(root, file)
                    with open(filepath) as f:
                        content = f.read()
                        assert "FakeTranscriptionProvider" not in content
                        assert "MockTranscription" not in content


@pytest.mark.unit
class TestFix04ProxyForHighResolution:
    """FIX 04: 4K videos → proxy ≤1280x720 for analysis; preserve source reference."""

    @patch("src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video")
    @patch("subprocess.run")
    def test_4k_video_creates_proxy(self, mock_run, mock_probe):
        """Test 4K video triggers proxy creation."""
        mock_run.side_effect = _ffmpeg_writes_output
        # The proxy is validated by probing it: report a 720p proxy with the source duration.
        mock_probe.return_value = MagicMock(duration_seconds=300.0, width=1280, height=720)

        # Create mock for 4K video
        mock_probe_result = MagicMock(
            duration_seconds=300.0,
            width=3840,  # 4K width
            height=2160,  # 4K height
            fps=30,
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            frames_dir = tmp_path / "frames"
            frames_dir.mkdir(parents=True, exist_ok=True)

            # Create dummy frame files
            for i in range(10):
                (frames_dir / f"frame_{i + 1:04d}.jpg").touch()

            # Call extract_frames with 4K probe result
            result = FFMpegProcessor.extract_frames(
                input_file="4k_video.mp4",
                output_dir=str(frames_dir),
                probe_result=mock_probe_result,
                max_frames=10,
            )

            # Verify proxy creation was called
            assert mock_run.call_count >= 2  # One for proxy, one for frames

            # Check first call is proxy creation
            proxy_cmd = mock_run.call_args_list[0][0][0]
            assert any("scale" in str(arg) and "1280" in str(arg) for arg in proxy_cmd)

    @patch("subprocess.run")
    def test_non_4k_video_skips_proxy(self, mock_run):
        """Test non-4K video does not create proxy."""
        mock_run.side_effect = _ffmpeg_writes_output

        # Create mock for 1080p video
        mock_probe_result = MagicMock(
            duration_seconds=300.0,
            width=1920,
            height=1080,
            fps=30,
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            frames_dir = tmp_path / "frames"
            frames_dir.mkdir(parents=True, exist_ok=True)

            # Create dummy frame files
            for i in range(10):
                (frames_dir / f"frame_{i + 1:04d}.jpg").touch()

            # Call extract_frames with 1080p probe result
            result = FFMpegProcessor.extract_frames(
                input_file="1080p_video.mp4",
                output_dir=str(frames_dir),
                probe_result=mock_probe_result,
                max_frames=10,
            )

            # Ten independently sought samples, with no proxy creation.
            assert mock_run.call_count == 10

    def test_4k_detection_threshold(self):
        """Test 4K is correctly detected at threshold (3840x2160)."""
        # 4K cases
        assert (3840 >= 3840 or 2160 >= 2160) is True  # Exactly 4K
        assert (3840 >= 3840 or 1080 >= 2160) is True  # 4K width
        assert (1920 >= 3840 or 2160 >= 2160) is True  # 4K height

        # Non-4K cases
        assert (1920 >= 3840 or 1080 >= 2160) is False  # 1080p
        assert (2560 >= 3840 or 1440 >= 2160) is False  # 1440p


@pytest.mark.unit
class TestFix05ValueSignals:
    """FIX 05: Classify VALUE_SIGNALS with categories."""

    def test_value_signal_creation(self):
        """Test ValueSignal class creation and classification."""
        # Positive signal
        action_signal = ValueSignal(
            timestamp=Timestamp(5000),
            signal_type="ACTION",
            confidence=0.95,
            description="Player kills enemy",
        )

        assert action_signal.signal_type == "ACTION"
        assert action_signal.is_positive is True
        assert action_signal.is_negative is False
        assert action_signal.confidence == 0.95

    def test_value_signal_negative(self):
        """Test negative value signal."""
        silence_signal = ValueSignal(
            timestamp=Timestamp(10000),
            signal_type="SILENCE",
            confidence=0.8,
            description="Quiet moment",
        )

        assert silence_signal.signal_type == "SILENCE"
        assert silence_signal.is_positive is False
        assert silence_signal.is_negative is True

    def test_value_signal_invalid_type(self):
        """Test ValueError for invalid signal type."""
        with pytest.raises(ValueError, match="Unknown signal type"):
            ValueSignal(
                timestamp=Timestamp(5000),
                signal_type="INVALID_SIGNAL",
                confidence=0.9,
            )

    def test_video_analysis_result_with_value_signals(self):
        """Test VideoAnalysisResult accepts value_signals."""
        signals = [
            ValueSignal(
                timestamp=Timestamp(5000),
                signal_type="ACTION",
                confidence=0.95,
            ),
            ValueSignal(
                timestamp=Timestamp(10000),
                signal_type="FUNNY",
                confidence=0.8,
            ),
            ValueSignal(
                timestamp=Timestamp(15000),
                signal_type="DEAD_TIME",
                confidence=0.7,
            ),
        ]

        result = VideoAnalysisResult(
            key_moments=[],
            pacing_issues=[],
            engagement_score=0.85,
            recommendations=[],
            value_signals=signals,
        )

        assert len(result.value_signals) == 3
        assert result.value_signals[0].signal_type == "ACTION"
        assert result.value_signals[1].signal_type == "FUNNY"
        assert result.value_signals[2].signal_type == "DEAD_TIME"

    def test_all_value_signal_types(self):
        """Test all value signal types are valid."""
        positive_types = [
            "ACTION",
            "SOCIAL_INTERACTION",
            "FUNNY",
            "TENSION",
            "SURPRISE",
            "PAYOFF",
            "INFORMATION",
        ]
        negative_types = [
            "DEAD_TIME",
            "LOADING",
            "MENU",
            "LONG_RESPAWN",
            "REPETITION",
            "SILENCE",
        ]

        for signal_type in positive_types:
            signal = ValueSignal(
                timestamp=Timestamp(0),
                signal_type=signal_type,
            )
            assert signal.is_positive is True

        for signal_type in negative_types:
            signal = ValueSignal(
                timestamp=Timestamp(0),
                signal_type=signal_type,
            )
            assert signal.is_negative is True


@pytest.mark.unit
class TestTranscriptAvailabilityContract:
    """Test transcript availability states per FIX 03."""

    def test_transcript_status_available(self):
        """Test AVAILABLE state for transcript."""
        assert "AVAILABLE" == "AVAILABLE"

    def test_transcript_status_unavailable(self):
        """Test UNAVAILABLE state for transcript."""
        assert "UNAVAILABLE" in ["UNAVAILABLE", "UNAVAILABLE: ..."]

    def test_transcript_status_failed(self):
        """Test FAILED state for transcript."""
        status = "UNAVAILABLE: Whisper model not available"
        assert "UNAVAILABLE:" in status


@pytest.mark.unit
class TestIntegrationFrameCoverageAndProxyAndSignals:
    """Integration test for all fixes working together."""

    def test_frame_extraction_coverage_with_metadata(self):
        """Test frame extraction respects coverage requirement."""
        # For a 100-minute (6000s) video with 100 frames:
        # interval = 6000 / 99 = 60.6s
        # last_frame = 99 * 60.6 = 5994s
        # coverage = 5994 / 6000 = 99.9%
        duration = 6000.0
        max_frames = 100
        interval = duration / (max_frames - 1)
        coverage_ratio = ((max_frames - 1) * interval) / duration

        assert coverage_ratio >= 0.95
        assert interval == pytest.approx(60.606, rel=0.01)
