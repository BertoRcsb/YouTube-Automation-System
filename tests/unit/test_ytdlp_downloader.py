from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.infrastructure.video.ytdlp_downloader import YtDlpDownloader, YtDlpError

pytestmark = pytest.mark.unit


def _which(known: dict[str, str | None]):
    def _fn(name):
        return known.get(name, f"/usr/bin/{name}")

    return _fn


def test_check_available_raises_when_binary_missing():
    downloader = YtDlpDownloader()
    with patch("shutil.which", side_effect=_which({"yt-dlp": None})), pytest.raises(YtDlpError):
        downloader._check_available()


def test_check_available_raises_when_node_missing():
    downloader = YtDlpDownloader()
    with (
        patch("shutil.which", side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": None})),
        pytest.raises(YtDlpError),
    ):
        downloader._check_available()


def test_check_available_passes_when_both_present():
    downloader = YtDlpDownloader()
    with patch(
        "shutil.which", side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": "/usr/bin/node"})
    ):
        downloader._check_available()


def test_download_success(tmp_path):
    downloader = YtDlpDownloader()
    out_dir = tmp_path / "out"
    target = out_dir / "source.mp4"

    def fake_run(cmd, **kwargs):
        out_dir.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fake-mp4-bytes")
        return MagicMock(returncode=0, stdout="", stderr="")

    probe_result = MagicMock(duration_seconds=12.3)
    with (
        patch(
            "shutil.which",
            side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": "/usr/bin/node"}),
        ),
        patch("subprocess.run", side_effect=fake_run) as mock_run,
        patch(
            "src.infrastructure.video.ffprobe.FFProbeWrapper.probe_video", return_value=probe_result
        ),
    ):
        result = downloader.download("abc123", out_dir)

    assert result == target
    assert target.exists()
    cmd_args = mock_run.call_args[0][0]
    assert "--js-runtimes" in cmd_args
    assert "node" in cmd_args
    assert "https://www.youtube.com/watch?v=abc123" in cmd_args


def test_download_failure_raises_with_stderr(tmp_path):
    downloader = YtDlpDownloader()
    out_dir = tmp_path / "out"

    with (
        patch(
            "shutil.which",
            side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": "/usr/bin/node"}),
        ),
        patch(
            "subprocess.run",
            return_value=MagicMock(returncode=1, stdout="", stderr="boom: network error"),
        ),
        pytest.raises(YtDlpError, match="boom: network error"),
    ):
        downloader.download("abc123", out_dir)


def test_download_sections_builds_expected_flags(tmp_path):
    downloader = YtDlpDownloader()
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)
    (out_dir / "sec_10.0.mp4").write_bytes(b"x")
    (out_dir / "sec_5.0.mp4").write_bytes(b"x")

    with (
        patch(
            "shutil.which",
            side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": "/usr/bin/node"}),
        ),
        patch(
            "subprocess.run", return_value=MagicMock(returncode=0, stdout="", stderr="")
        ) as mock_run,
    ):
        result = downloader.download_sections("abc123", [(0.0, 4.0), (10.0, 14.0)], out_dir)

    cmd_args = mock_run.call_args[0][0]
    assert cmd_args.count("--download-sections") == 2
    assert "*0.0-4.0" in cmd_args
    assert "*10.0-14.0" in cmd_args
    assert "--force-keyframes-at-cuts" in cmd_args
    assert "--js-runtimes" in cmd_args
    assert result == sorted(
        [out_dir / "sec_10.0.mp4", out_dir / "sec_5.0.mp4"], key=lambda p: p.name
    )


def test_download_sections_failure(tmp_path):
    downloader = YtDlpDownloader()
    out_dir = tmp_path / "out"
    with (
        patch(
            "shutil.which",
            side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": "/usr/bin/node"}),
        ),
        patch(
            "subprocess.run", return_value=MagicMock(returncode=1, stdout="", stderr="bad section")
        ),
        pytest.raises(YtDlpError, match="bad section"),
    ):
        downloader.download_sections("abc123", [(0.0, 4.0)], out_dir)


def test_probe_duration_success():
    downloader = YtDlpDownloader()
    with (
        patch(
            "shutil.which",
            side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": "/usr/bin/node"}),
        ),
        patch(
            "subprocess.run", return_value=MagicMock(returncode=0, stdout="125.5\n", stderr="")
        ) as mock_run,
    ):
        duration = downloader.probe_duration("abc123")

    assert duration == 125.5
    cmd_args = mock_run.call_args[0][0]
    assert "--js-runtimes" in cmd_args
    assert "--skip-download" in cmd_args


def test_probe_duration_malformed_output_raises():
    downloader = YtDlpDownloader()
    with (
        patch(
            "shutil.which",
            side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": "/usr/bin/node"}),
        ),
        patch(
            "subprocess.run",
            return_value=MagicMock(returncode=0, stdout="not-a-number\n", stderr=""),
        ),
        pytest.raises(YtDlpError),
    ):
        downloader.probe_duration("abc123")


def test_probe_duration_failure_raises():
    downloader = YtDlpDownloader()
    with (
        patch(
            "shutil.which",
            side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp", "node": "/usr/bin/node"}),
        ),
        patch(
            "subprocess.run",
            return_value=MagicMock(returncode=1, stdout="", stderr="auth required"),
        ),
        pytest.raises(YtDlpError, match="auth required"),
    ):
        downloader.probe_duration("abc123")


def test_custom_js_runtimes_env(monkeypatch, tmp_path):
    monkeypatch.setenv("YTDLP_JS_RUNTIMES", "deno")
    downloader = YtDlpDownloader()
    assert downloader.js_runtimes == "deno"
    with (
        patch("shutil.which", side_effect=_which({"yt-dlp": "/usr/bin/yt-dlp"})),
        patch(
            "subprocess.run", return_value=MagicMock(returncode=0, stdout="1.0\n", stderr="")
        ) as mock_run,
    ):
        downloader.probe_duration("abc123")
    cmd_args = mock_run.call_args[0][0]
    assert "deno" in cmd_args
