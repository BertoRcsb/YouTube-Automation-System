"""Tests for upload_approved_live_short._verify_local dimension and fps validation."""

from __future__ import annotations

import json
import pytest
from pathlib import Path
from unittest.mock import patch

from scripts.upload_approved_live_short import _verify_local


@pytest.mark.unit
class TestUploadVerifyLocal:
    """Tests for _verify_local() dimension and fps validation."""

    def _make_report_and_approval(
        self,
        width: int,
        height: int,
        fps: float,
        output_path: str = "/tmp/test_video.mp4",
        upscaled: bool = False,
        qc_passed: bool = True,
        has_audio: bool = True,
    ) -> tuple[dict, dict]:
        """Helper to create report and approval dicts with specified dimensions."""
        payload_sha = "abc123payload"

        report = {
            "status": "READY_FOR_REVIEW",
            "payload_sha256": payload_sha,
            "approved_candidates": [
                {
                    "candidate_id": "test_candidate_1",
                    "metadata": {
                        "title": "Test Title",
                        "description": "Test Description",
                        "tags": ["tag1", "tag2"],
                        "related_video_id": "related_123",
                    },
                    "render_qc": {
                        "passed": qc_passed,
                        "upscaled": upscaled,
                        "width": width,
                        "height": height,
                        "fps": fps,
                        "has_audio": has_audio,
                        "output_path": output_path,
                        "render_sha256": "render_sha_123",
                        "verified_render_sha256": "render_sha_123",
                        "duration_seconds": 15.5,
                    },
                }
            ],
        }

        approval = {
            "approved": True,
            "payload_sha256": payload_sha,
        }

        return report, approval

    def test_accepts_1080x1920_at_60fps(self, tmp_path: Path):
        """Should accept the preferred 1080x1920 at 60 fps."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=60.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        # Mock the _sha256 function to return the expected hash
        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            # Should not raise
            result_report, candidate, media_path, sha = _verify_local(
                report_path, approval_path
            )

            assert result_report == report
            assert candidate["candidate_id"] == "test_candidate_1"
            assert media_path == video_path.resolve()
            assert sha == "render_sha_123"

    def test_accepts_720x1280_at_60fps(self, tmp_path: Path):
        """Should accept the 720p fallback 720x1280 at 60 fps."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=720, height=1280, fps=60.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            # Should not raise
            result_report, candidate, media_path, sha = _verify_local(
                report_path, approval_path
            )

            assert result_report == report

    def test_accepts_1080x1920_at_30fps(self, tmp_path: Path):
        """Should accept 1080x1920 at lower fps (30 instead of 60)."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=30.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            # Should not raise
            result_report, candidate, media_path, sha = _verify_local(
                report_path, approval_path
            )

            assert result_report == report

    def test_accepts_720x1280_at_30fps(self, tmp_path: Path):
        """Should accept 720x1280 at lower fps."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=720, height=1280, fps=30.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            # Should not raise
            result_report, candidate, media_path, sha = _verify_local(
                report_path, approval_path
            )

            assert result_report == report

    def test_rejects_1080x1080_invalid_aspect_ratio(self, tmp_path: Path):
        """Should reject 1080x1080 (square, not 9:16)."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1080, fps=60.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            with pytest.raises(ValueError) as exc_info:
                _verify_local(report_path, approval_path)

            assert "1080x1080" in str(exc_info.value)
            assert "not approved" in str(exc_info.value)

    def test_rejects_upscaled_flag(self, tmp_path: Path):
        """Should reject renders with upscaled=True."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=60.0, upscaled=True, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            with pytest.raises(ValueError) as exc_info:
                _verify_local(report_path, approval_path)

            assert "upscale" in str(exc_info.value)

    def test_rejects_qc_not_passed(self, tmp_path: Path):
        """Should reject renders where QC did not pass."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=60.0, qc_passed=False, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            with pytest.raises(ValueError) as exc_info:
                _verify_local(report_path, approval_path)

            assert "QC" in str(exc_info.value)

    def test_rejects_no_audio(self, tmp_path: Path):
        """Should reject renders without audio."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=60.0, has_audio=False, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            with pytest.raises(ValueError) as exc_info:
                _verify_local(report_path, approval_path)

            assert "audio" in str(exc_info.value)

    def test_rejects_hash_mismatch_render_sha256(self, tmp_path: Path):
        """Should reject when actual file hash doesn't match render_sha256."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=60.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "different_hash"  # Doesn't match expected

            with pytest.raises(ValueError) as exc_info:
                _verify_local(report_path, approval_path)

            assert "render bytes changed" in str(exc_info.value)

    def test_rejects_hash_mismatch_verified_render_sha256(self, tmp_path: Path):
        """Should reject when actual file hash doesn't match verified_render_sha256."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=60.0, output_path=str(video_path)
        )
        # Make verified hash different from render hash
        report["approved_candidates"][0]["render_qc"]["verified_render_sha256"] = "different_verified_hash"

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"  # Matches render_sha256 but not verified

            with pytest.raises(ValueError) as exc_info:
                _verify_local(report_path, approval_path)

            assert "render bytes changed" in str(exc_info.value)

    def test_accepts_fps_exactly_60(self, tmp_path: Path):
        """Should accept exactly 60.0 fps."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=60.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            # Should not raise
            _verify_local(report_path, approval_path)

    def test_rejects_fps_zero(self, tmp_path: Path):
        """Should reject 0 fps."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=0.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            with pytest.raises(ValueError) as exc_info:
                _verify_local(report_path, approval_path)

            assert "fps" in str(exc_info.value)

    def test_rejects_fps_above_60(self, tmp_path: Path):
        """Should reject fps above 60."""
        video_path = tmp_path / "video.mp4"
        video_path.write_text("dummy video content")

        report, approval = self._make_report_and_approval(
            width=1080, height=1920, fps=120.0, output_path=str(video_path)
        )

        report_path = tmp_path / "report.json"
        approval_path = tmp_path / "approval.json"

        report_path.write_text(json.dumps(report), encoding="utf-8")
        approval_path.write_text(json.dumps(approval), encoding="utf-8")

        with patch("scripts.upload_approved_live_short._sha256") as mock_sha256:
            mock_sha256.return_value = "render_sha_123"

            with pytest.raises(ValueError) as exc_info:
                _verify_local(report_path, approval_path)

            assert "fps" in str(exc_info.value)
