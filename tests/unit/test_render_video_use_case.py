"""Tests for RenderVideoUseCase and related rendering workflow."""

import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.use_cases.video.render_video import (
    EditPlanNotFoundError,
    RenderVideoError,
    RenderVideoUseCase,
)
from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType
from src.domain.entities.rendered_video_asset import RenderedVideoAsset
from src.domain.value_objects.timestamp import Timestamp
from src.infrastructure.video.synthetic_video_generator import generate_test_video


@pytest.fixture
def temp_output_dir():
    """Create a temporary directory for test output."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield tmpdir


async def _assert_native_render_refusal(use_case, video_id, input_video, output_dir, repo):
    """Native Windows must refuse delivery without mutating originals or stored assets."""
    prior = input_video.read_bytes()
    output_base = output_dir / str(video_id)
    output_base.mkdir(parents=True)
    destination = output_base / "final.mp4"
    destination.write_bytes(prior)
    work = output_base / "work"
    work.mkdir()
    cache = work / "existing-cache.bin"
    cache.write_bytes(b"verified previous cache")
    with pytest.raises(
        RenderVideoError,
        match="Rendering failed: resumable rendering requires Linux/WSL; native Windows is unsupported",
    ):
        await use_case.execute(video_id=video_id, input_file=str(input_video))
    assert input_video.read_bytes() == prior
    assert destination.read_bytes() == prior
    assert cache.read_bytes() == b"verified previous cache"
    assert set(work.iterdir()) == {cache}
    assert set(output_base.iterdir()) == {destination, work}
    repo.save_rendered_video_asset.assert_not_called()


class TestRenderVideoUseCase:
    """Test suite for RenderVideoUseCase."""

    @pytest.mark.asyncio
    async def test_render_video_creates_output_file(self, temp_output_dir):
        """RenderVideoUseCase should create a rendered video file."""
        # Setup: Create input video
        input_video = Path(temp_output_dir) / "input.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=5.0,
            width=1920,
            height=1080,
        )

        # Setup: Create edit plan and mock repo
        video_id = uuid4()
        seg1 = EditSegment(
            start=Timestamp(0),
            end=Timestamp(2500),
            segment_type=SegmentType.KEEP,
        )
        seg2 = EditSegment(
            start=Timestamp(3000),
            end=Timestamp(5000),
            segment_type=SegmentType.KEEP,
        )
        plan = EditPlan(video_id=video_id, segments=[seg1, seg2])

        mock_repo = AsyncMock()
        mock_repo.find_edit_plan_by_video = AsyncMock(return_value=plan)
        mock_repo.save_rendered_video_asset = AsyncMock()

        # Execute: Render video
        output_dir = Path(temp_output_dir) / "rendered"
        use_case = RenderVideoUseCase(mock_repo, output_dir=str(output_dir))
        if os.name == "nt":
            await _assert_native_render_refusal(
                use_case, video_id, input_video, output_dir, mock_repo
            )
            return
        result = await use_case.execute(
            video_id=video_id,
            input_file=str(input_video),
        )

        # Verify: Output file exists
        assert result["status"] == "success"
        assert Path(result["output_file"]).exists()
        assert result["duration_seconds"] > 1.0
        assert result["width"] == 1920
        assert result["height"] == 1080
        mock_repo.save_rendered_video_asset.assert_called_once()

    @pytest.mark.asyncio
    async def test_render_video_persists_asset(self, temp_output_dir):
        """RenderVideoUseCase should persist RenderedVideoAsset to repository."""
        input_video = Path(temp_output_dir) / "input.mp4"
        generate_test_video(str(input_video), duration_seconds=3.0)

        video_id = uuid4()
        plan = EditPlan(
            video_id=video_id,
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(3000),
                    segment_type=SegmentType.KEEP,
                )
            ],
        )

        mock_repo = AsyncMock()
        mock_repo.find_edit_plan_by_video = AsyncMock(return_value=plan)
        mock_repo.save_rendered_video_asset = AsyncMock()

        output_dir = Path(temp_output_dir) / "rendered"
        use_case = RenderVideoUseCase(mock_repo, output_dir=str(output_dir))
        if os.name == "nt":
            await _assert_native_render_refusal(
                use_case, video_id, input_video, output_dir, mock_repo
            )
            return
        result = await use_case.execute(
            video_id=video_id,
            input_file=str(input_video),
        )

        # Verify: Asset was persisted
        assert result["status"] == "success"
        mock_repo.save_rendered_video_asset.assert_called_once()
        call_args = mock_repo.save_rendered_video_asset.call_args
        asset = call_args[0][0]
        assert asset.video_id == video_id
        assert asset.file_path == result["output_file"]
        assert asset.duration_seconds == result["duration_seconds"]

    @pytest.mark.asyncio
    async def test_render_video_fails_without_edit_plan(self, temp_output_dir):
        """RenderVideoUseCase should fail if no edit plan exists."""
        input_video = Path(temp_output_dir) / "input.mp4"
        generate_test_video(str(input_video), duration_seconds=2.0)

        video_id = uuid4()
        mock_repo = AsyncMock()
        mock_repo.find_edit_plan_by_video = AsyncMock(return_value=None)

        output_dir = Path(temp_output_dir) / "rendered"
        use_case = RenderVideoUseCase(mock_repo, output_dir=str(output_dir))

        with pytest.raises(EditPlanNotFoundError):
            await use_case.execute(
                video_id=video_id,
                input_file=str(input_video),
            )

    @pytest.mark.asyncio
    async def test_render_video_preserves_4k_resolution(self, temp_output_dir):
        """RenderVideoUseCase should preserve 4K resolution through rendering."""
        input_video = Path(temp_output_dir) / "input_4k.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=3.0,
            width=3840,
            height=2160,
        )

        video_id = uuid4()
        plan = EditPlan(
            video_id=video_id,
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(3000),
                    segment_type=SegmentType.KEEP,
                )
            ],
        )

        mock_repo = AsyncMock()
        mock_repo.find_edit_plan_by_video = AsyncMock(return_value=plan)
        mock_repo.save_rendered_video_asset = AsyncMock()

        output_dir = Path(temp_output_dir) / "rendered"
        use_case = RenderVideoUseCase(mock_repo, output_dir=str(output_dir))
        if os.name == "nt":
            await _assert_native_render_refusal(
                use_case, video_id, input_video, output_dir, mock_repo
            )
            return
        result = await use_case.execute(
            video_id=video_id,
            input_file=str(input_video),
        )

        assert result["width"] == 3840
        assert result["height"] == 2160
        assert result["is_4k"] is True

    @pytest.mark.asyncio
    async def test_render_video_handles_multiple_segments(self, temp_output_dir):
        """RenderVideoUseCase should handle multiple non-overlapping segments."""
        input_video = Path(temp_output_dir) / "input.mp4"
        generate_test_video(str(input_video), duration_seconds=10.0)

        video_id = uuid4()
        plan = EditPlan(
            video_id=video_id,
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(2000),
                    segment_type=SegmentType.KEEP,
                ),
                EditSegment(
                    start=Timestamp(2500),
                    end=Timestamp(5000),
                    segment_type=SegmentType.KEEP,
                ),
                EditSegment(
                    start=Timestamp(7000),
                    end=Timestamp(10000),
                    segment_type=SegmentType.KEEP,
                ),
            ],
        )

        mock_repo = AsyncMock()
        mock_repo.find_edit_plan_by_video = AsyncMock(return_value=plan)
        mock_repo.save_rendered_video_asset = AsyncMock()

        output_dir = Path(temp_output_dir) / "rendered"
        use_case = RenderVideoUseCase(mock_repo, output_dir=str(output_dir))
        if os.name == "nt":
            await _assert_native_render_refusal(
                use_case, video_id, input_video, output_dir, mock_repo
            )
            return
        result = await use_case.execute(
            video_id=video_id,
            input_file=str(input_video),
        )

        # Total duration should be ~6.5 seconds (2 + 2.5 + 3)
        assert result["status"] == "success"
        assert 5.0 < result["duration_seconds"] < 8.0


class TestRenderedVideoAssetEntity:
    """Test suite for RenderedVideoAsset entity."""

    def test_rendered_video_asset_creation(self):
        """RenderedVideoAsset should store all metadata."""
        asset = RenderedVideoAsset(
            video_id=uuid4(),
            file_path="/path/to/rendered.mp4",
            duration_seconds=10.5,
            width=1920,
            height=1080,
            codec_video="h264",
            codec_audio="aac",
        )
        assert asset.file_path == "/path/to/rendered.mp4"
        assert asset.duration_seconds == 10.5
        assert asset.width == 1920
        assert asset.height == 1080

    def test_rendered_video_asset_is_4k(self):
        """RenderedVideoAsset should correctly detect 4K."""
        asset_4k = RenderedVideoAsset(
            video_id=uuid4(),
            file_path="/path/to/video.mp4",
            duration_seconds=10.0,
            width=3840,
            height=2160,
            codec_video="h264",
            codec_audio="aac",
        )
        assert asset_4k.is_4k() is True
        assert asset_4k.resolution_str() == "3840x2160"

    def test_rendered_video_asset_resolution_str(self):
        """RenderedVideoAsset should format resolution correctly."""
        asset = RenderedVideoAsset(
            video_id=uuid4(),
            file_path="/path/to/video.mp4",
            duration_seconds=5.0,
            width=1920,
            height=1080,
            codec_video="h264",
            codec_audio="aac",
        )
        assert asset.resolution_str() == "1920x1080"
        assert asset.is_4k() is False
