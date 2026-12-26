from types import SimpleNamespace

import pytest

from src.application.services.daily_vod import VodUnavailable, fetch_own_vod
from src.infrastructure.video.ytdlp_downloader import YtDlpError

LIVE = "9kMvi8jrERQ"
GOOD = SimpleNamespace(width=1920, height=1080, has_audio=True, duration_seconds=3600.0)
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
    kw.setdefault("verify_owner", lambda _id: "UCowner")
    kw.setdefault("probe", lambda _p: GOOD)
    kw.setdefault("disk_usage", ROOMY)
    kw.setdefault("sleep", lambda _s: None)
    return fetch_own_vod(LIVE, tmp_path, **kw)


def test_downloads_and_validates(tmp_path):
    dl = FakeDownloader()
    info = _run(tmp_path, downloader=dl)
    assert dl.calls == [(LIVE, f"live-{LIVE}.mp4", 1080)]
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
    low = SimpleNamespace(width=1280, height=720, has_audio=True, duration_seconds=10.0)
    with pytest.raises(VodUnavailable, match="1080p"):
        _run(tmp_path, downloader=FakeDownloader(), probe=lambda _p: low)


def test_insufficient_width_is_rejected(tmp_path):
    low = SimpleNamespace(width=1440, height=1080, has_audio=True, duration_seconds=10.0)
    with pytest.raises(VodUnavailable, match="1080p"):
        _run(tmp_path, downloader=FakeDownloader(), probe=lambda _p: low)


def test_receipt_binds_exact_owner_live_and_digest(tmp_path):
    dl = FakeDownloader()
    first = _run(tmp_path, downloader=dl)
    assert first["verified_receipt"] == {
        "schema": 1,
        "channel_id": "UCowner",
        "live_id": LIVE,
        "sha256": __import__("hashlib").sha256(b"video").hexdigest(),
    }
    assert _run(tmp_path, downloader=dl)["verified_receipt"] == first["verified_receipt"]
    assert len(dl.calls) == 1
    assert (
        _run(tmp_path, downloader=dl, verify_owner=lambda _: "UCother")["verified_receipt"] is None
    )


def test_same_name_unreceipted_and_replaced_file_never_proves_timeline(tmp_path):
    target = tmp_path / "source" / f"live-{LIVE}.mp4"
    target.parent.mkdir()
    target.write_bytes(b"other")
    dl = FakeDownloader()
    assert _run(tmp_path, downloader=dl)["verified_receipt"] is None
    assert not dl.calls
    assert target.read_bytes() == b"other"


def test_hash_change_invalidates_receipt_without_overwriting_media(tmp_path):
    dl = FakeDownloader()
    info = _run(tmp_path, downloader=dl)
    target = tmp_path / "source" / f"live-{LIVE}.mp4"
    assert info["verified_receipt"]
    target.write_bytes(b"other")  # same length and same valid probe metadata
    assert _run(tmp_path, downloader=dl)["verified_receipt"] is None
    assert target.read_bytes() == b"other"
    assert len(dl.calls) == 1


def test_legacy_boolean_owner_never_creates_bounded_proof(tmp_path):
    info = _run(tmp_path, downloader=FakeDownloader(), verify_owner=lambda _: True)
    assert info["verified_receipt"] is None


def test_receipt_persist_failure_keeps_media_but_not_proof(tmp_path, monkeypatch):
    from src.application.services import daily_vod

    def fail(*args):
        raise OSError("could not persist receipt")

    monkeypatch.setattr(daily_vod, "_write_receipt", fail)
    info = _run(tmp_path, downloader=FakeDownloader())
    assert info["verified_receipt"] is None
