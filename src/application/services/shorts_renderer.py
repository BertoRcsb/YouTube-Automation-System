"""Local-only vertical Shorts renderer with an auditable dry-run manifest."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from src.infrastructure.video.ffprobe import FFProbeWrapper, VideoProbeResult


class ShortsRenderError(RuntimeError):
    """Raised when a Short cannot be safely rendered or verified."""


@dataclass(frozen=True, slots=True)
class ShortsRenderResult:
    output_path: str
    manifest_path: str
    dry_run: bool
    command: tuple[str, ...]
    probe: dict[str, object] | None


class ShortsRenderer:
    """Render one selected source segment to 1080x1920 without publishing it."""

    def __init__(
        self,
        *,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        probe: Callable[[str], VideoProbeResult] = FFProbeWrapper.probe_video,
    ) -> None:
        self.runner = runner
        self.probe = probe

    def render(
        self,
        source: str | Path,
        output: str | Path,
        *,
        start_seconds: float,
        end_seconds: float,
        dry_run: bool = True,
        max_duration_seconds: float = 60.0,
    ) -> ShortsRenderResult:
        source_path = Path(source).resolve()
        output_path = Path(output).resolve()
        if not source_path.is_file():
            raise ShortsRenderError(f"source is not a file: {source_path}")
        source_probe = self.probe(str(source_path))
        duration = end_seconds - start_seconds
        if start_seconds < 0 or duration <= 0:
            raise ShortsRenderError("invalid Short time range")
        if duration > max_duration_seconds:
            raise ShortsRenderError(f"Short duration exceeds {max_duration_seconds:g} seconds")
        if end_seconds > source_probe.duration_seconds + 0.1:
            raise ShortsRenderError(
                f"Short ends at {end_seconds:g}s, beyond source duration "
                f"{source_probe.duration_seconds:g}s"
            )

        command = self._command(source_path, output_path, start_seconds, duration)
        manifest_path = output_path.with_suffix(output_path.suffix + ".manifest.json")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        manifest: dict[str, Any] = {
            "schema_version": 1,
            "source_path": str(source_path),
            "output_path": str(output_path),
            "start_seconds": start_seconds,
            "end_seconds": end_seconds,
            "duration_seconds": duration,
            "format": {"width": 1080, "height": 1920, "aspect_ratio": "9:16"},
            "command": command,
            "dry_run": dry_run,
            "published": False,
            "status": "DRY_RUN" if dry_run else "PLANNED",
            "source_probe": asdict(source_probe),
            "probe": None,
        }

        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        if not dry_run:
            result = self.runner(
                command,
                capture_output=True,
                text=True,
                timeout=max(300, int(duration * 30)),
            )
            if result.returncode != 0:
                manifest["status"] = "FAILED"
                manifest["error"] = result.stderr[-800:]
                manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
                raise ShortsRenderError(f"FFmpeg failed: {result.stderr[-800:]}")
            verified = self.probe(str(output_path))
            if (verified.width, verified.height) != (1080, 1920):
                raise ShortsRenderError(
                    f"rendered Short is {verified.width}x{verified.height}, expected 1080x1920"
                )
            if not verified.has_audio:
                raise ShortsRenderError("rendered Short has no audio")
            manifest["probe"] = asdict(verified)
            manifest["status"] = "VERIFIED_LOCAL"

        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return ShortsRenderResult(
            output_path=str(output_path),
            manifest_path=str(manifest_path),
            dry_run=dry_run,
            command=tuple(command),
            probe=manifest["probe"],
        )

    @staticmethod
    def _command(source: Path, output: Path, start: float, duration: float) -> list[str]:
        video_filter = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1"
        )
        return [
            "ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", str(source),
            "-t", f"{duration:.3f}", "-vf", video_filter,
            "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(output),
        ]
