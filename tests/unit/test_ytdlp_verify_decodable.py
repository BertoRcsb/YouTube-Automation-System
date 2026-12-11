from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.infrastructure.video.ytdlp_downloader import YtDlpDownloader, YtDlpError


def _probe(duration):
    return SimpleNamespace(duration_seconds=duration)


def test_truncated_vod_is_rejected(tmp_path):
    media = tmp_path / "live.mp4"
    media.write_bytes(b"x")

    def fake_run(cmd, **kwargs):
        # Only the earliest seek produces a frame, like a VOD cut short.
        if float(cmd[cmd.index("-ss") + 1]) < 600:
            Path(cmd[-1]).write_bytes(b"jpg")
        return SimpleNamespace(returncode=0)

    probe = patch("src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video", return_value=_probe(9000))
    with probe, patch("subprocess.run", side_effect=fake_run), pytest.raises(YtDlpError, match="incomplete"):
        YtDlpDownloader.verify_decodable(media)


def test_complete_vod_passes(tmp_path):
    media = tmp_path / "live.mp4"
    media.write_bytes(b"x")

    def fake_run(cmd, **kwargs):
        Path(cmd[-1]).write_bytes(b"jpg")
        return SimpleNamespace(returncode=0)

    with patch("src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video", return_value=_probe(9000)), \
         patch("subprocess.run", side_effect=fake_run):
        YtDlpDownloader.verify_decodable(media)
