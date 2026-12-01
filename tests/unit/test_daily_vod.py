from types import SimpleNamespace

import pytest

from src.application.services.daily_vod import VodUnavailable, fetch_own_vod
from src.infrastructure.video.ytdlp_downloader import YtDlpError

LIVE = "9kMvi8jrERQ"
GOOD = SimpleNamespace(height=1080, has_audio=True, duration_seconds=3600.0)
ROOMY = lambda _p: SimpleNamespace(free=500 * 1024**3)  # noqa: E731


class FakeDownloader:
    def __init__(self, errors=()):
        self.errors = list(errors)
        self.calls = []

    def download_vod(self, video_id, target, *, min_height):
        self.calls.append((video_id, target.name, min_height))
        if self.errors:
            raise self.errors.pop(0)
        target.write_bytes(b"video")
        return target


def _run(tmp_path, **kw):
    kw.setdefault("verify_owner", lambda _id: True)
    kw.setdefault("probe", lambda _p: GOOD)
    kw.setdefault("disk_usage", ROOMY)
    kw.setdefault("sleep", lambda _s: None)
    return fetch_own_vod(LIVE, tmp_path, **kw)


def test_downloads_and_validates(tmp_path):
    dl = FakeDownloader()
    info = _run(tmp_path, downloader=dl)
    assert dl.calls == [(LIVE, f"live-{LIVE}.mp4", 720)]
    assert info["origin"] == "own_channel_vod" and info["height"] == 1080


def test_existing_valid_file_is_reused(tmp_path):
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / f"live-{LIVE}.mp4").write_bytes(b"x")
    dl = FakeDownloader()
    _run(tmp_path, downloader=dl)
    assert dl.calls == []


def test_foreign_owner_blocks_before_download(tmp_path):
    dl = FakeDownloader()
    with pytest.raises(VodUnavailable, match="não pertence"):
        _run(tmp_path, downloader=dl, verify_owner=lambda _id: False)
    assert dl.calls == []


def test_low_disk_blocks(tmp_path):
    with pytest.raises(VodUnavailable, match="Espaço"):
        _run(tmp_path, downloader=FakeDownloader(), disk_usage=lambda _p: SimpleNamespace(free=1))


def test_waits_while_hd_is_processing_then_succeeds(tmp_path):
    dl = FakeDownloader([YtDlpError("Requested format is not available")])
    _run(tmp_path, downloader=dl, wait_seconds=600)
    assert len(dl.calls) == 2


def test_not_ready_without_wait_fails_clearly(tmp_path):
    dl = FakeDownloader([YtDlpError("Requested format is not available")])
    with pytest.raises(VodUnavailable, match="ainda não disponível"):
        _run(tmp_path, downloader=dl)


def test_low_resolution_is_rejected(tmp_path):
    low = SimpleNamespace(height=480, has_audio=True, duration_seconds=10.0)
    with pytest.raises(VodUnavailable, match="720p"):
        _run(tmp_path, downloader=FakeDownloader(), probe=lambda _p: low)
