"""Spec 002 RF-10 (CA-08): local Instagram/TikTok package, files only."""

import json
import shutil
import subprocess

import pytest

from src.application.services.daily_social_pack import build_social_pack, captions

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")


def _short(tmp_path, size="1080x1920", rate=60):
    video = tmp_path / "short.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={size}:rate={rate}:duration=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(video),
        ],
        check=True,
    )
    return video


def test_pack_reencodes_keeps_fps_and_writes_captions(tmp_path):
    row = {
        "candidate_id": "abc",
        "video_path": str(_short(tmp_path)),
        "title": "Granada no telhado! #shorts",
        "tags": ["Arma Reforger", "PS5", "gameplay"],
    }
    manifest = build_social_pack(row, tmp_path / "social")
    assert manifest["probe"]["width"] == 1080 and manifest["probe"]["height"] == 1920
    assert manifest["probe"]["fps"] == 60.0
    assert manifest["probe"]["video_codec"] == "h264" and manifest["probe"]["audio_codec"] == "aac"
    assert (tmp_path / "social" / "abc.mp4").is_file()
    saved = json.loads((tmp_path / "social" / "abc.json").read_text())
    assert saved["instagram_caption"].startswith("Granada no telhado!")
    assert "#armareforger" in saved["tiktok_caption"] and "#shorts" not in saved["tiktok_caption"]
    assert len(saved["instagram_caption"]) <= 2200


def test_non_vertical_short_is_refused(tmp_path):
    row = {"candidate_id": "x", "video_path": str(_short(tmp_path, size="1280x720", rate=30))}
    with pytest.raises(ValueError, match="9:16"):
        build_social_pack(row, tmp_path / "social")


def test_captions_limits():
    out = captions("x" * 3000, [])
    assert len(out["instagram"]) <= 2200 and len(out["tiktok"]) <= 2200
