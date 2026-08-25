from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.domain.entities.video import Video
from src.domain.entities.video_asset import VideoAsset
from src.domain.enums.video_asset_type import VideoAssetType
from src.domain.value_objects.title import Title
from src.infrastructure.video.local_asset_resolver import LocalVideoAssetResolver

pytestmark = pytest.mark.unit


def _video(duration: float = 100.0) -> Video:
    return Video(
        channel_id=uuid4(),
        youtube_video_id="YyjPoVyb46E",
        title=Title("Private source"),
        source="youtube_private",
        duration_seconds=duration,
    )


def _probe(duration: float):
    return SimpleNamespace(
        duration_seconds=duration,
        width=1920,
        height=1080,
        fps=60.0,
        codec_video="h264",
        codec_audio="aac",
        bitrate_kbps=10000,
        has_audio=True,
    )


def test_resolves_exact_youtube_id_file_with_duration_and_hash(tmp_path, monkeypatch):
    video = _video()
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    source = incoming / "YyjPoVyb46E.mp4"
    source.write_bytes(b"verified-video-bytes")
    monkeypatch.setattr(
        "src.infrastructure.video.local_asset_resolver.FFProbeWrapper.probe_video",
        lambda path: _probe(100.8),
    )

    resolved = LocalVideoAssetResolver(str(tmp_path)).resolve(video)

    assert resolved is not None
    assert resolved.path == source.resolve()
    assert resolved.match_source == "YOUTUBE_ID_FILENAME"
    assert resolved.duration_delta_seconds == pytest.approx(0.8)
    assert len(resolved.sha256) == 64


def test_rejects_duration_mismatch(tmp_path, monkeypatch):
    video = _video()
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    (incoming / "YyjPoVyb46E.mp4").write_bytes(b"wrong-video")
    monkeypatch.setattr(
        "src.infrastructure.video.local_asset_resolver.FFProbeWrapper.probe_video",
        lambda path: _probe(130.0),
    )

    assert LocalVideoAssetResolver(str(tmp_path)).resolve(video) is None


def test_resolves_explicit_original_asset_with_arbitrary_filename(tmp_path, monkeypatch):
    video = _video()
    source = tmp_path / "capture-from-ps5.mkv"
    source.write_bytes(b"linked-video")
    asset = VideoAsset(
        video_id=video.id.value,
        asset_type=VideoAssetType.ORIGINAL,
        file_path=str(source),
    )
    monkeypatch.setattr(
        "src.infrastructure.video.local_asset_resolver.FFProbeWrapper.probe_video",
        lambda path: _probe(99.5),
    )

    resolved = LocalVideoAssetResolver(str(tmp_path)).resolve(video, [asset])

    assert resolved is not None
    assert resolved.match_source == "VIDEO_ASSET_ORIGINAL"


def test_requires_expected_youtube_duration(tmp_path):
    video = _video(duration=0.0)
    assert LocalVideoAssetResolver(str(tmp_path)).resolve(video) is None
