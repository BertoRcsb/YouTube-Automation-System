"""Test suite for editor-renderer workstream (render.py, ffmpeg_processor.py, edit_plan.py)."""

import hashlib
import os
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest

from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType
from src.domain.entities.rendered_video_asset import RenderedVideoAsset
from src.domain.value_objects.timestamp import Timestamp
from src.infrastructure.video.render import RenderError, render_edit_plan, verify_rendered_video
from src.infrastructure.video.synthetic_video_generator import (
    generate_test_video,
)


def _assert_windows_render_refuses(
    input_video: Path, output_video: Path, keep_segments: list[tuple[float, float]], work_dir: str
) -> None:
    """Native Windows must not bypass resumable renderer's POSIX safety guard."""
    original_sha256 = hashlib.sha256(input_video.read_bytes()).hexdigest()
    with pytest.raises(
        RenderError,
        match=r"^resumable rendering requires Linux/WSL; native Windows is unsupported$",
    ):
        render_edit_plan(
            input_file=str(input_video),
            output_file=str(output_video),
            keep_segments=keep_segments,
            work_dir=work_dir,
        )
    assert hashlib.sha256(input_video.read_bytes()).hexdigest() == original_sha256
    assert not output_video.exists()
    assert not list(Path(work_dir).iterdir())


class TestEditSegmentValidation:
    """Verify EditSegment constraint: no overlaps."""

    def test_edit_segment_rejects_end_before_start(self):
        """EditSegment should reject end <= start."""
        with pytest.raises(ValueError, match="End timestamp must be after start"):
            EditSegment(
                start=Timestamp(1000),
                end=Timestamp(500),
                segment_type=SegmentType.KEEP,
            )

    def test_edit_segment_rejects_end_equal_start(self):
        """EditSegment should reject end == start."""
        with pytest.raises(ValueError, match="End timestamp must be after start"):
            EditSegment(
                start=Timestamp(1000),
                end=Timestamp(1000),
                segment_type=SegmentType.KEEP,
            )

    def test_edit_plan_rejects_overlapping_segments(self):
        """EditPlan should reject segments that overlap."""
        seg1 = EditSegment(
            start=Timestamp(0),
            end=Timestamp(5000),
            segment_type=SegmentType.KEEP,
        )
        seg2 = EditSegment(
            start=Timestamp(3000),
            end=Timestamp(8000),
            segment_type=SegmentType.CUT,
        )
        with pytest.raises(ValueError, match="cannot overlap"):
            EditPlan(video_id=uuid4(), segments=[seg1, seg2])

    def test_edit_plan_accepts_non_overlapping_segments(self):
        """EditPlan should accept non-overlapping segments."""
        seg1 = EditSegment(
            start=Timestamp(0),
            end=Timestamp(5000),
            segment_type=SegmentType.KEEP,
        )
        seg2 = EditSegment(
            start=Timestamp(5000),
            end=Timestamp(10000),
            segment_type=SegmentType.CUT,
        )
        plan = EditPlan(video_id=uuid4(), segments=[seg1, seg2])
        assert len(plan.segments) == 2

    def test_add_segment_maintains_no_overlap_constraint(self):
        """EditPlan.add_segment should maintain no-overlap constraint."""
        seg1 = EditSegment(
            start=Timestamp(0),
            end=Timestamp(5000),
            segment_type=SegmentType.KEEP,
        )
        plan = EditPlan(video_id=uuid4(), segments=[seg1])

        # Try to add overlapping segment
        seg2 = EditSegment(
            start=Timestamp(3000),
            end=Timestamp(8000),
            segment_type=SegmentType.CUT,
        )
        with pytest.raises(ValueError, match="cannot overlap"):
            plan.add_segment(seg2)

    def test_add_non_overlapping_segment_success(self):
        """EditPlan.add_segment should succeed with non-overlapping segment."""
        seg1 = EditSegment(
            start=Timestamp(0),
            end=Timestamp(5000),
            segment_type=SegmentType.KEEP,
        )
        plan = EditPlan(video_id=uuid4(), segments=[seg1])

        seg2 = EditSegment(
            start=Timestamp(5000),
            end=Timestamp(10000),
            segment_type=SegmentType.CUT,
        )
        plan.add_segment(seg2)
        assert len(plan.segments) == 2


class TestSyntheticVideoGeneration:
    """Verify synthetic video generation for E2E testing."""

    @pytest.fixture
    def temp_output_dir(self):
        """Temporary directory for test output."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield tmpdir

    def test_generate_test_video_creates_file_1080p(self, temp_output_dir):
        """Generate synthetic 1080p video."""
        output_path = Path(temp_output_dir) / "test_1080p.mp4"
        result = generate_test_video(
            str(output_path),
            duration_seconds=2.0,
            width=1920,
            height=1080,
            fps=30,
        )
        assert Path(result).exists()
        assert Path(result).stat().st_size > 0

    def test_generate_test_video_creates_file_4k(self, temp_output_dir):
        """Generate synthetic 4K video."""
        output_path = Path(temp_output_dir) / "test_4k.mp4"
        result = generate_test_video(
            str(output_path),
            duration_seconds=2.0,
            width=3840,
            height=2160,
            fps=30,
        )
        assert Path(result).exists()
        assert Path(result).stat().st_size > 0

    def test_generate_test_video_respects_duration(self, temp_output_dir):
        """Generated video should match requested duration."""
        output_path = Path(temp_output_dir) / "test_duration.mp4"
        from src.infrastructure.video.ffprobe import FFProbeWrapper

        result = generate_test_video(
            str(output_path),
            duration_seconds=3.0,
            width=1920,
            height=1080,
        )
        probe = FFProbeWrapper.probe_video(result)
        assert abs(probe.duration_seconds - 3.0) < 0.5  # Allow 0.5s tolerance


class TestRenderedVideoAsset:
    """Verify RenderedVideoAsset entity."""

    def test_rendered_asset_creation(self):
        """RenderedVideoAsset should store all metadata."""
        asset = RenderedVideoAsset(
            video_id=uuid4(),
            file_path="/tmp/rendered.mp4",
            duration_seconds=10.5,
            width=3840,
            height=2160,
            codec_video="h264",
            codec_audio="aac",
        )
        assert asset.file_path == "/tmp/rendered.mp4"
        assert asset.duration_seconds == 10.5
        assert asset.width == 3840
        assert asset.height == 2160
        assert asset.codec_video == "h264"
        assert asset.codec_audio == "aac"

    def test_rendered_asset_resolution_str(self):
        """RenderedVideoAsset should format resolution as WIDTHxHEIGHT."""
        asset = RenderedVideoAsset(
            video_id=uuid4(),
            file_path="/tmp/test.mp4",
            duration_seconds=5.0,
            width=3840,
            height=2160,
            codec_video="h264",
            codec_audio="aac",
        )
        assert asset.resolution_str() == "3840x2160"

    def test_rendered_asset_is_4k(self):
        """RenderedVideoAsset.is_4k() should detect 4K resolution."""
        asset_4k = RenderedVideoAsset(
            video_id=uuid4(),
            file_path="/tmp/test.mp4",
            duration_seconds=5.0,
            width=3840,
            height=2160,
            codec_video="h264",
            codec_audio="aac",
        )
        assert asset_4k.is_4k()

        asset_1080p = RenderedVideoAsset(
            video_id=uuid4(),
            file_path="/tmp/test.mp4",
            duration_seconds=5.0,
            width=1920,
            height=1080,
            codec_video="h264",
            codec_audio="aac",
        )
        assert not asset_1080p.is_4k()

    def test_rendered_asset_rejects_invalid_duration(self):
        """RenderedVideoAsset should reject non-positive duration."""
        with pytest.raises(ValueError, match="Duration must be positive"):
            RenderedVideoAsset(
                video_id=uuid4(),
                file_path="/tmp/test.mp4",
                duration_seconds=0.0,
                width=1920,
                height=1080,
                codec_video="h264",
                codec_audio="aac",
            )

    def test_rendered_asset_rejects_invalid_resolution(self):
        """RenderedVideoAsset should reject non-positive resolution."""
        with pytest.raises(ValueError, match="Resolution must be positive"):
            RenderedVideoAsset(
                video_id=uuid4(),
                file_path="/tmp/test.mp4",
                duration_seconds=5.0,
                width=0,
                height=1080,
                codec_video="h264",
                codec_audio="aac",
            )


class TestFFMpegRenderingRealFile:
    """Verify FFmpeg generates real files during rendering."""

    @pytest.fixture
    def temp_dirs(self):
        """Temporary directories for input/output."""
        with tempfile.TemporaryDirectory() as tmpdir:
            work_dir = Path(tmpdir) / "work"
            work_dir.mkdir()
            yield {
                "tmpdir": tmpdir,
                "work": str(work_dir),
            }

    def test_render_edit_plan_generates_real_file_1080p(self, temp_dirs):
        """render_edit_plan should generate a real MP4 file."""
        # Create input video
        input_video = Path(temp_dirs["tmpdir"]) / "input.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=5.0,
            width=1920,
            height=1080,
        )

        # Render keep segments
        output_video = Path(temp_dirs["tmpdir"]) / "output.mp4"
        keep_segments = [(1.0, 3.0), (3.5, 4.5)]

        if os.name == "nt":
            _assert_windows_render_refuses(
                input_video, output_video, keep_segments, temp_dirs["work"]
            )
            return
        result = render_edit_plan(
            input_file=str(input_video),
            output_file=str(output_video),
            keep_segments=keep_segments,
            work_dir=temp_dirs["work"],
        )

        # Verify file exists and is valid
        assert Path(result).exists()
        assert Path(result).stat().st_size > 0
        assert str(result) == str(output_video)

    def test_verify_rendered_video_validates_file_existence(self, temp_dirs):
        """verify_rendered_video should fail on missing file."""
        with pytest.raises(RenderError, match="rendered file missing"):
            verify_rendered_video("/nonexistent/file.mp4")

    def test_verify_rendered_video_validates_file_size(self, temp_dirs):
        """verify_rendered_video should fail on empty file."""
        empty_file = Path(temp_dirs["tmpdir"]) / "empty.mp4"
        empty_file.touch()
        with pytest.raises(RenderError, match="rendered file is empty"):
            verify_rendered_video(str(empty_file))

    def test_verify_rendered_video_validates_duration(self, temp_dirs):
        """verify_rendered_video should reject files shorter than min duration."""
        # Create very short video
        input_video = Path(temp_dirs["tmpdir"]) / "short.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=0.5,
            width=1920,
            height=1080,
        )

        with pytest.raises(RenderError, match="rendered duration too short"):
            verify_rendered_video(str(input_video), expected_min_duration=2.0)

    def test_verify_rendered_video_succeeds_on_valid_file(self, temp_dirs):
        """verify_rendered_video should return metadata for valid file."""
        input_video = Path(temp_dirs["tmpdir"]) / "valid.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=3.0,
            width=1920,
            height=1080,
        )

        result = verify_rendered_video(str(input_video))
        assert result["path"] == str(input_video)
        assert result["duration_seconds"] > 2.5
        assert result["width"] == 1920
        assert result["height"] == 1080
        assert result["codec_video"] == "h264"
        assert result["has_audio"]

    def test_verify_rendered_video_rejects_resolution_downgrade(self, temp_dirs):
        """A 4K master contract must not silently accept a lower-resolution output."""
        input_video = Path(temp_dirs["tmpdir"]) / "valid_1080p.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=2.0,
            width=1920,
            height=1080,
        )

        with pytest.raises(RenderError, match="rendered width changed"):
            verify_rendered_video(
                str(input_video),
                expected_width=3840,
                expected_height=2160,
            )


class TestRenderingPreserves4K:
    """Verify 4K resolution is preserved through rendering pipeline."""

    @pytest.fixture
    def temp_dirs(self):
        """Temporary directories for input/output."""
        with tempfile.TemporaryDirectory() as tmpdir:
            work_dir = Path(tmpdir) / "work"
            work_dir.mkdir()
            yield {
                "tmpdir": tmpdir,
                "work": str(work_dir),
            }

    def test_render_4k_preserves_resolution(self, temp_dirs):
        """Rendering should preserve 4K (3840x2160) resolution."""
        # Create 4K input video
        input_video = Path(temp_dirs["tmpdir"]) / "input_4k.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=5.0,
            width=3840,
            height=2160,
        )

        # Render keep segments
        output_video = Path(temp_dirs["tmpdir"]) / "output_4k.mp4"
        keep_segments = [(1.0, 3.0), (3.5, 4.5)]

        if os.name == "nt":
            _assert_windows_render_refuses(
                input_video, output_video, keep_segments, temp_dirs["work"]
            )
            return
        render_edit_plan(
            input_file=str(input_video),
            output_file=str(output_video),
            keep_segments=keep_segments,
            work_dir=temp_dirs["work"],
        )

        # Verify resolution preserved
        result = verify_rendered_video(str(output_video))
        assert result["width"] == 3840
        assert result["height"] == 2160

    def test_rendered_asset_from_probe_data_preserves_4k(self, temp_dirs):
        """RenderedVideoAsset should preserve 4K metadata."""
        input_video = Path(temp_dirs["tmpdir"]) / "input_4k.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=3.0,
            width=3840,
            height=2160,
        )

        output_video = Path(temp_dirs["tmpdir"]) / "output_4k.mp4"
        if os.name == "nt":
            _assert_windows_render_refuses(
                input_video, output_video, [(0.5, 2.5)], temp_dirs["work"]
            )
            return
        render_edit_plan(
            input_file=str(input_video),
            output_file=str(output_video),
            keep_segments=[(0.5, 2.5)],
            work_dir=temp_dirs["work"],
        )

        probe_data = verify_rendered_video(str(output_video))

        # Create RenderedVideoAsset from probe data
        asset = RenderedVideoAsset(
            video_id=uuid4(),
            file_path=probe_data["path"],
            duration_seconds=probe_data["duration_seconds"],
            width=probe_data["width"],
            height=probe_data["height"],
            codec_video=probe_data["codec_video"],
            codec_audio=probe_data["codec_audio"],
        )

        assert asset.is_4k()
        assert asset.resolution_str() == "3840x2160"


class TestEndToEndRenderingPipeline:
    """End-to-end test of the rendering pipeline."""

    @pytest.fixture
    def temp_dirs(self):
        """Temporary directories for test."""
        with tempfile.TemporaryDirectory() as tmpdir:
            work_dir = Path(tmpdir) / "work"
            work_dir.mkdir()
            yield {
                "tmpdir": tmpdir,
                "work": str(work_dir),
            }

    def test_e2e_synthetic_video_to_rendered_asset(self, temp_dirs):
        """
        End-to-end: Generate synthetic video → create edit plan →
        render → verify as RenderedVideoAsset.
        """
        # 1. Generate synthetic input video
        input_video = Path(temp_dirs["tmpdir"]) / "e2e_input.mp4"
        generate_test_video(
            str(input_video),
            duration_seconds=4.0,
            width=1920,
            height=1080,
        )

        # 2. Create edit plan
        video_id = uuid4()
        seg1 = EditSegment(
            start=Timestamp(0),
            end=Timestamp(2000),
            segment_type=SegmentType.KEEP,
            reason="important intro",
        )
        seg2 = EditSegment(
            start=Timestamp(2500),
            end=Timestamp(4000),
            segment_type=SegmentType.KEEP,
            reason="key moment",
        )
        plan = EditPlan(video_id=video_id, segments=[seg1, seg2])

        # 3. Render keep segments
        output_video = Path(temp_dirs["tmpdir"]) / "e2e_output.mp4"
        keep_segments = [(0.0, 2.0), (2.5, 4.0)]
        if os.name == "nt":
            _assert_windows_render_refuses(
                input_video, output_video, keep_segments, temp_dirs["work"]
            )
            return
        render_edit_plan(
            input_file=str(input_video),
            output_file=str(output_video),
            keep_segments=keep_segments,
            work_dir=temp_dirs["work"],
        )

        # 4. Verify and create RenderedVideoAsset
        probe_data = verify_rendered_video(str(output_video))
        asset = RenderedVideoAsset(
            video_id=video_id,
            file_path=probe_data["path"],
            duration_seconds=probe_data["duration_seconds"],
            width=probe_data["width"],
            height=probe_data["height"],
            codec_video=probe_data["codec_video"],
            codec_audio=probe_data["codec_audio"],
        )

        # Verify asset properties
        assert Path(asset.file_path).exists()
        assert asset.duration_seconds > 2.0  # Two segments: 2s + 1.5s
        assert asset.width == 1920
        assert asset.height == 1080
        assert asset.codec_video == "h264"
        assert asset.codec_audio == "aac"
