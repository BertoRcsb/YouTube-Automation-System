"""Safe ingestion of local recordings and PS5 exports."""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from src.infrastructure.video.ffprobe import FFProbeWrapper, VideoProbeResult


class IngestionError(RuntimeError):
    """Raised when a source cannot be safely ingested."""


@dataclass(frozen=True, slots=True)
class SourceQualityProfile:
    """The quality actually received from the source, never a delivery target."""

    width: int
    height: int
    fps: float
    bitrate: int | None
    codec: str | None
    audio_codec: str | None
    audio_channels: int | None
    color_space: str | None

    @classmethod
    def from_probe(cls, probe: VideoProbeResult) -> SourceQualityProfile:
        values = asdict(probe)
        return cls(
            width=int(values.get("width", 0)),
            height=int(values.get("height", 0)),
            fps=float(values.get("fps", 0)),
            bitrate=(
                int(values["bitrate_kbps"]) * 1000
                if values.get("bitrate_kbps") is not None
                else None
            ),
            codec=values.get("codec_video"),
            audio_codec=values.get("codec_audio"),
            audio_channels=None,
            color_space=values.get("color_space") or values.get("pix_fmt"),
        )

    @property
    def short_edge(self) -> int:
        return min(self.width, self.height)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class IngestedMedia:
    source_path: str
    asset_path: str
    source_kind: str
    sha256: str
    size_bytes: int
    duplicate: bool
    probe: dict[str, object]
    manifest_path: str


class MediaIngestionService:
    """Settle, fingerprint, deduplicate, probe and copy a recording.

    The source is never moved or modified. The checksum is the stable asset ID,
    making retries idempotent even when PS5 exports have different filenames.
    """

    ALLOWED_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}

    def __init__(
        self,
        storage_root: str | Path,
        *,
        probe: Callable[[str], VideoProbeResult] = FFProbeWrapper.probe_video,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.storage_root = Path(storage_root)
        self.probe = probe
        self.sleep = sleep

    def ingest(
        self,
        source: str | Path,
        *,
        source_kind: str = "local",
        settle_seconds: float = 2.0,
    ) -> IngestedMedia:
        path = Path(source).expanduser().resolve()
        kind = source_kind.lower().strip()
        if kind not in {"local", "ps5_export"}:
            raise IngestionError("source_kind must be local or ps5_export")
        if not path.is_file():
            raise IngestionError(f"source is not a file: {path}")
        if path.suffix.lower() not in self.ALLOWED_SUFFIXES:
            raise IngestionError(f"unsupported video extension: {path.suffix}")

        first = path.stat()
        if settle_seconds > 0:
            self.sleep(settle_seconds)
        second = path.stat()
        if (first.st_size, first.st_mtime_ns) != (second.st_size, second.st_mtime_ns):
            raise IngestionError("source is still changing; retry after the export finishes")
        if second.st_size <= 0:
            raise IngestionError("source is empty")

        digest = self._sha256(path)
        media_dir = self.storage_root / "incoming" / digest
        manifest_path = media_dir / "ingest.json"
        asset_path = media_dir / f"source{path.suffix.lower()}"
        duplicate = manifest_path.exists() and asset_path.exists()

        media_probe = self.probe(str(path))
        if media_probe.duration_seconds <= 0 or media_probe.width <= 0 or media_probe.height <= 0:
            raise IngestionError("probe returned invalid media dimensions or duration")

        media_dir.mkdir(parents=True, exist_ok=True)
        if not duplicate:
            shutil.copy2(path, asset_path)

        quality = SourceQualityProfile.from_probe(media_probe)
        probe_data = asdict(media_probe)
        manifest = {
            "schema_version": 2,
            "source_path": str(path),
            "asset_path": str(asset_path),
            "source_kind": kind,
            "sha256": digest,
            "size_bytes": second.st_size,
            "probe": probe_data,
            "source_quality_profile": quality.to_dict(),
            "upscaled": False,
            "segments": [],
            "remote_write": False,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return IngestedMedia(
            source_path=str(path),
            asset_path=str(asset_path),
            source_kind=kind,
            sha256=digest,
            size_bytes=second.st_size,
            duplicate=duplicate,
            probe=probe_data,
            manifest_path=str(manifest_path),
        )

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()
