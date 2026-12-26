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

    probe = patch(
        "src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video", return_value=_probe(9000)
    )
    with (
        probe,
        patch("subprocess.run", side_effect=fake_run),
        pytest.raises(YtDlpError, match="incomplete"),
    ):
        YtDlpDownloader.verify_decodable(media)


def test_complete_vod_passes(tmp_path):
    media = tmp_path / "live.mp4"
    media.write_bytes(b"x")

    def fake_run(cmd, **kwargs):
        Path(cmd[-1]).write_bytes(b"jpg")
        return SimpleNamespace(returncode=0)

    with (
        patch(
            "src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video", return_value=_probe(9000)
        ),
        patch("subprocess.run", side_effect=fake_run),
    ):
        YtDlpDownloader.verify_decodable(media)


def test_native_vod_selects_maximum_and_never_imports_cookies(tmp_path):
    target = tmp_path / "live.mp4"
    meta = SimpleNamespace(width=3840, height=2160, has_audio=True, duration_seconds=1)
    downloader = YtDlpDownloader(cookies="not-a-real-cookie-file")

    def fake_run(cmd, **kwargs):
        target.write_bytes(b"video")
        return SimpleNamespace(returncode=0)

    with (
        patch.object(downloader, "_check_available"),
        patch("subprocess.run", side_effect=fake_run) as run,
        patch("src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video", return_value=meta),
        patch.object(downloader, "verify_decodable") as decode,
    ):
        assert downloader.download_vod("aaaaaaaaaaa", target) == target
        args = run.call_args.args[0]
        assert (
            args[args.index("-f") + 1]
            == "bv[width>=1080][height>=1080]+ba/b[width>=1080][height>=1080]"
        )
        assert args[args.index("-S") + 1] == "res,fps"
        assert (
            "--format-sort-force" in args and "--ignore-config" in args and "--cookies" not in args
        )
        decode.assert_called_once_with(target)


@pytest.mark.parametrize("width,height", [(1280, 720), (1440, 1080), (720, 1280)])
def test_native_vod_refuses_substandard_probe(tmp_path, width, height):
    target = tmp_path / "live.mp4"
    target.write_bytes(b"existing")
    meta = SimpleNamespace(width=width, height=height, has_audio=True, duration_seconds=1)
    downloader = YtDlpDownloader()
    with (
        patch.object(downloader, "_check_available"),
        patch("subprocess.run", return_value=SimpleNamespace(returncode=0)),
        patch("src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video", return_value=meta),
        pytest.raises(YtDlpError, match="minimum resolution"),
    ):
        downloader.download_vod("aaaaaaaaaaa", target)


def test_native_vod_refuses_explicit_720p_before_invocation(tmp_path):
    with patch("subprocess.run") as run, pytest.raises(YtDlpError, match="at least 1080p"):
        YtDlpDownloader().download_vod("aaaaaaaaaaa", tmp_path / "live.mp4", min_height=720)
    run.assert_not_called()


def test_native_vod_access_denied_is_not_retried(tmp_path):
    downloader = YtDlpDownloader()
    with (
        patch.object(downloader, "_check_available"),
        patch(
            "subprocess.run",
            return_value=SimpleNamespace(returncode=1, stderr="HTTP 403 Forbidden"),
        ) as run,
        pytest.raises(YtDlpError, match="HTTP 403"),
    ):
        downloader.download_vod("aaaaaaaaaaa", tmp_path / "live.mp4")
    run.assert_called_once()
