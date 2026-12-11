"""Spec 002 RF-09: simple Short cover from the Short's own sharpest frame."""

import shutil
import subprocess

import pytest
from PIL import Image

from src.application.services.daily_short_cover import _short_headline, make_short_cover

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")


def test_cover_is_vertical_jpeg_under_limit_with_hash(tmp_path):
    video = tmp_path / "short.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=4",
         "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    cover = make_short_cover(video, tmp_path / "covers" / "c.jpg", title="Granada no telhado! #shorts")
    image = Image.open(cover["path"])
    assert image.size == (1080, 1920) and image.format == "JPEG"
    assert cover["valid"] is True and len(cover["sha256"]) == 64
    assert 0 < cover["frame_seconds"] < 4
    assert cover["headline"] == "GRANADA NO TELHADO!"


def test_headline_drops_hashtags_and_never_cuts_words():
    assert _short_headline("O inimigo cruzou o descampado em Anizay | Arma Reforger PS5") == (
        "O INIMIGO CRUZOU O"
    )
