from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from src.domain.entities.video import Video
from src.domain.entities.video_asset import VideoAsset
from src.domain.enums.video_asset_type import VideoAssetType
from src.infrastructure.video.ffprobe import FFProbeError, FFProbeWrapper, VideoProbeResult

SUPPORTED_VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".m4v")


@dataclass(frozen=True, slots=True)
class ResolvedLocalVideoAsset:
    path: Path
    sha256: str
    probe: VideoProbeResult
    expected_duration_seconds: float
    duration_delta_seconds: float
    match_source: str


class LocalVideoAssetResolver:
    """Resolve and verify a local source file for one persisted YouTube video.

    A filename coincidence is not enough. The candidate must be explicitly
    linked as an ORIGINAL asset or use the exact YouTube ID as its filename,
    and its FFprobe duration must match the YouTube duration within tolerance.
    """

    def __init__(
        self, storage_path: str = "./storage", duration_tolerance_ratio: float | None = None
    ):
        self.storage_path = Path(storage_path)
        self.duration_tolerance_ratio = (
            duration_tolerance_ratio
            if duration_tolerance_ratio is not None
            else float(os.getenv("LOCAL_ASSET_DURATION_TOLERANCE_RATIO", "0.005"))
        )

    def resolve(
        self,
        video: Video,
        assets: Iterable[VideoAsset] = (),
    ) -> ResolvedLocalVideoAsset | None:
        expected = video.duration_seconds
        if expected is None or expected <= 0:
            return None

        candidates: list[tuple[Path, str]] = []
        for asset in assets:
            if asset.video_id == video.id.value and asset.asset_type == VideoAssetType.ORIGINAL:
                candidates.append((Path(asset.file_path), "VIDEO_ASSET_ORIGINAL"))

        incoming = self.storage_path / "incoming"
        for extension in SUPPORTED_VIDEO_EXTENSIONS:
            candidates.append(
                (incoming / f"{video.youtube_video_id}{extension}", "YOUTUBE_ID_FILENAME")
            )

        seen: set[Path] = set()
        for path, match_source in candidates:
            canonical = path.resolve()
            if canonical in seen or not canonical.is_file():
                continue
            seen.add(canonical)
            try:
                probe = FFProbeWrapper.probe_video(str(canonical))
            except FFProbeError:
                continue
            delta = abs(probe.duration_seconds - expected)
            tolerance = max(2.0, expected * self.duration_tolerance_ratio)
            if delta > tolerance:
                continue
            return ResolvedLocalVideoAsset(
                path=canonical,
                sha256=self._sha256(canonical),
                probe=probe,
                expected_duration_seconds=expected,
                duration_delta_seconds=delta,
                match_source=match_source,
            )
        return None

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
