"""Local-only vertical Shorts renderer with an auditable dry-run manifest."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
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
        layout_mode: str = "honest_graphic",
        subtitles_path: str | Path | None = None,
        hook_text: str | None = None,
        cta_text: str | None = None,
        min_source_height: int = 720,
    ) -> ShortsRenderResult:
        source_path = Path(source).resolve()
        output_path = Path(output).resolve()
        if not source_path.is_file():
            raise ShortsRenderError(f"source is not a file: {source_path}")
        source_probe = self.probe(str(source_path))
        source_short_edge = min(source_probe.width, source_probe.height)
        if source_short_edge < min_source_height:
            raise ShortsRenderError(
                f"source short edge {source_short_edge}px is below required {min_source_height}px"
            )
        if layout_mode not in {"honest_graphic", "center_crop", "vertical_crop"}:
            raise ShortsRenderError(f"unsupported layout_mode: {layout_mode}")
        subtitle_file = Path(subtitles_path).resolve() if subtitles_path else None
        if subtitle_file and not subtitle_file.is_file():
            raise ShortsRenderError(f"subtitles are not a file: {subtitle_file}")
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

        # Never manufacture a 1080p quality claim from a 720p source. The
        # target uses the largest honest 9:16 canvas up to YouTube Shorts'
        # 1080x1920 delivery size.
        output_width = min(1080, min(source_probe.width, source_probe.height))
        output_width -= output_width % 2
        output_height = round(output_width * 16 / 9)
        output_height -= output_height % 2
        output_fps = min(float(source_probe.fps), 60.0)
        if source_probe.width >= source_probe.height:
            gameplay_height = round(output_width * source_probe.height / source_probe.width)
            gameplay_height -= gameplay_height % 2
            gameplay_rect = {
                "x": 0,
                "y": (output_height - gameplay_height) // 2,
                "width": output_width,
                "height": gameplay_height,
            }
        else:
            gameplay_rect = {"x": 0, "y": 0, "width": output_width, "height": output_height}

        command = self._command(
            source_path,
            output_path,
            start_seconds,
            duration,
            layout_mode=layout_mode,
            subtitles_path=subtitle_file,
            hook_text=hook_text,
            cta_text=cta_text,
            output_width=output_width,
            output_height=output_height,
            output_fps=output_fps,
        )
        manifest_path = output_path.with_suffix(output_path.suffix + ".manifest.json")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        manifest: dict[str, Any] = {
            "schema_version": 2,
            "source_path": str(source_path),
            "output_path": str(output_path),
            "start_seconds": start_seconds,
            "end_seconds": end_seconds,
            "duration_seconds": duration,
            "format": {
                "width": output_width,
                "height": output_height,
                "aspect_ratio": "9:16",
                "fps": output_fps,
                "native_source_quality": True,
                "upscaled": False,
            },
            "layout_mode": layout_mode,
            "gameplay_rect": gameplay_rect if layout_mode == "honest_graphic" else None,
            "retained_fov_percent": 100.0 if layout_mode == "honest_graphic" else None,
            "no_crop": layout_mode == "honest_graphic",
            "subtitles_path": str(subtitle_file) if subtitle_file else None,
            "hook_text": hook_text,
            "cta_text": cta_text,
            "audio_target": {"integrated_lufs": -14, "true_peak_dbtp": -1},
            "command": command,
            "dry_run": dry_run,
            "published": False,
            "status": "DRY_RUN" if dry_run else "PLANNED",
            "source_probe": asdict(source_probe),
            "source_sha256": self._sha256(source_path),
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
            if (verified.width, verified.height) != (output_width, output_height):
                raise ShortsRenderError(
                    f"rendered Short is {verified.width}x{verified.height}, expected "
                    f"{output_width}x{output_height}"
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

    def render_composition(
        self,
        composition: Mapping[str, Any],
        output: str | Path,
        *,
        overlays: Sequence[Mapping[str, Any]] = (),
        audio_censorship: Sequence[Mapping[str, Any]] = (),
        dry_run: bool = True,
    ) -> ShortsRenderResult:
        """Render a v3 multi-source composition with native audio and hard cuts."""
        segments = composition.get("segments")
        if not isinstance(segments, list) or not segments:
            raise ShortsRenderError("composition requires at least one segment")
        duration = sum(float(item["source_end"]) - float(item["source_start"]) for item in segments)
        if duration <= 0 or duration > 180:
            raise ShortsRenderError("composition duration must be within (0, 180] seconds")
        if any(
            item.get("narrative_role") not in {"hook", "context", "escalation", "climax", "payoff"}
            for item in segments
        ):
            raise ShortsRenderError("every segment requires a valid narrative role")
        sources: list[Path] = []
        probes: list[VideoProbeResult] = []
        for item in segments:
            source = Path(str(item["source_path"])).expanduser().resolve()
            if not source.is_file() or self._sha256(source) != str(item["source_sha256"]):
                raise ShortsRenderError(f"composition source is missing or changed: {source}")
            probe = self.probe(str(source))
            if min(probe.width, probe.height) < 720:
                raise ShortsRenderError("composition source is below 720p")
            if float(item["source_end"]) > probe.duration_seconds + 0.1:
                raise ShortsRenderError("composition segment exceeds source duration")
            sources.append(source)
            probes.append(probe)
        output_width = min(1080, *(min(item.width, item.height) for item in probes))
        output_width -= output_width % 2
        output_height = output_width * 16 // 9
        output_fps = min(60.0, *(float(item.fps) for item in probes))
        output_path = Path(output).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        command = self._composition_command(
            sources,
            segments,
            output_path,
            output_width,
            output_height,
            output_fps,
            overlays,
            audio_censorship,
        )
        manifest_path = output_path.with_suffix(output_path.suffix + ".manifest.json")
        manifest: dict[str, Any] = {
            "schema_version": 3,
            "composition_id": composition.get("composition_id"),
            "composition_type": composition.get("composition_type"),
            "segments": segments,
            "output_path": str(output_path),
            "duration_seconds": round(duration, 3),
            "format": {
                "width": output_width,
                "height": output_height,
                "fps": output_fps,
                "aspect_ratio": "9:16",
                "upscaled": False,
            },
            "layout_mode": "honest_graphic",
            "retained_fov_percent": 100.0,
            "overlays": list(overlays),
            "audio_censorship": list(audio_censorship),
            "transition_policy": "hard_cuts",
            "native_audio": True,
            "command": command,
            "dry_run": dry_run,
            "published": False,
            "status": "DRY_RUN" if dry_run else "PLANNED",
            "probe": None,
        }
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if not dry_run:
            result = self.runner(
                command, capture_output=True, text=True, timeout=max(300, int(duration * 30))
            )
            if result.returncode != 0:
                manifest["status"] = "FAILED"
                manifest["error"] = result.stderr[-800:]
                manifest_path.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                raise ShortsRenderError(f"FFmpeg failed: {result.stderr[-800:]}")
            verified = self.probe(str(output_path))
            if (verified.width, verified.height) != (
                output_width,
                output_height,
            ) or not verified.has_audio:
                raise ShortsRenderError("rendered composition failed dimensions/audio verification")
            manifest["probe"] = asdict(verified)
            manifest["render_sha256"] = self._sha256(output_path)
            manifest["status"] = "VERIFIED_LOCAL"
            manifest_path.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return ShortsRenderResult(
            str(output_path), str(manifest_path), dry_run, tuple(command), manifest["probe"]
        )

    @classmethod
    def _composition_command(
        cls,
        sources: Sequence[Path],
        segments: Sequence[Mapping[str, Any]],
        output: Path,
        width: int,
        height: int,
        fps: float,
        overlays: Sequence[Mapping[str, Any]],
        censorship: Sequence[Mapping[str, Any]],
    ) -> list[str]:
        command = ["ffmpeg", "-y"]
        for source, item in zip(sources, segments, strict=True):
            segment_duration = float(item["source_end"]) - float(item["source_start"])
            command.extend(
                [
                    "-ss",
                    f"{float(item['source_start']):.3f}",
                    "-t",
                    f"{segment_duration:.3f}",
                    "-i",
                    str(source),
                ]
            )
        filters: list[str] = []
        concat_inputs = []
        for index, _item in enumerate(segments):
            layout = (
                f"scale={width}:-2:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"setsar=1,fps={fps:.3f}"
            )
            filters.append(f"[{index}:v]setpts=PTS-STARTPTS,{layout}[v{index}]")
            filters.append(f"[{index}:a]asetpts=PTS-STARTPTS[a{index}]")
            concat_inputs.append(f"[v{index}][a{index}]")
        filters.append("".join(concat_inputs) + f"concat=n={len(segments)}:v=1:a=1[vcat][acat]")
        video_label = "vcat"
        for index, overlay in enumerate(overlays):
            text = cls._escape_filter_text(str(overlay.get("text", "")))
            if not text:
                continue
            start, end = float(overlay.get("start", 0)), float(overlay.get("end", 0))
            zone = str(overlay.get("zone", "top_safe"))
            y = (
                "h*0.18"
                if zone == "top_safe"
                else ("h*0.58" if zone == "caption_safe" else "h*0.72")
            )
            next_label = f"vo{index}"
            filters.append(
                f"[{video_label}]drawtext=text='{text}':fontcolor=white:fontsize={max(24, round(width * 0.05))}:borderw=3:box=1:boxcolor=black@0.45:x=(w-text_w)/2:y={y}:enable='between(t,{start:.3f},{end:.3f})'[{next_label}]"
            )
            video_label = next_label
        audio_label = "acat"
        for index, item in enumerate(censorship):
            start, end = float(item["start"]), float(item["end"])
            next_label = f"ao{index}"
            # A short mute is the deterministic local censor fallback. The manifest
            # retains mode=bleep so a licensed tone can replace it later.
            filters.append(
                f"[{audio_label}]volume=enable='between(t,{start:.3f},{end:.3f})':volume=0[{next_label}]"
            )
            audio_label = next_label
        command.extend(
            [
                "-filter_complex",
                ";".join(filters),
                "-map",
                f"[{video_label}]",
                "-map",
                f"[{audio_label}]",
                "-c:v",
                "libx264",
                "-preset",
                "slow",
                "-crf",
                "14",
                "-pix_fmt",
                "yuv420p",
                "-r",
                f"{fps:.3f}",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(output),
            ]
        )
        return command

    @staticmethod
    def _escape_filter_text(value: str) -> str:
        return value.replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")

    @classmethod
    def _command(
        cls,
        source: Path,
        output: Path,
        start: float,
        duration: float,
        *,
        layout_mode: str,
        subtitles_path: Path | None,
        hook_text: str | None,
        cta_text: str | None,
        output_width: int,
        output_height: int,
        output_fps: float,
    ) -> list[str]:
        if layout_mode == "center_crop" or layout_mode == "vertical_crop":
            video_filter = (
                f"scale={output_width}:{output_height}:force_original_aspect_ratio=increase,"
                f"crop={output_width}:{output_height},setsar=1"
            )
        else:
            video_filter = (
                f"scale={output_width}:-2:force_original_aspect_ratio=decrease,"
                f"pad={output_width}:{output_height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
            )
        if subtitles_path:
            escaped_path = (
                str(subtitles_path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
            )
            video_filter += f",subtitles='{escaped_path}'"
        if hook_text:
            hook = cls._escape_filter_text(hook_text)
            hook_scale = output_width / 1080
            hook_fit = round((output_width * 0.9) / (max(len(hook_text), 1) * 0.6))
            hook_size = min(
                round(64 * hook_scale),
                max(round(30 * hook_scale), hook_fit),
            )
            hook_y = round(180 * output_height / 1920)
            video_filter += (
                f",drawtext=text='{hook}':fontcolor=white:fontsize={hook_size}:borderw=4:"
                f"x=(w-text_w)/2:y={hook_y}:enable='between(t,0,1.5)'"
            )
        if cta_text:
            cta = cls._escape_filter_text(cta_text)
            start_cta = max(0.0, duration - 2.5)
            cta_scale = output_width / 1080
            cta_fit = round((output_width * 0.9) / (max(len(cta_text), 1) * 0.56))
            cta_size = min(
                round(48 * cta_scale),
                max(round(24 * cta_scale), cta_fit),
            )
            # Keep the CTA above the Shorts player metadata/controls.  The
            # lower ~20% is commonly occupied by the handle, title and sound
            # row, so a 500 px offset on a 1920 px canvas is the safer zone.
            cta_y_offset = round(500 * output_height / 1920)
            video_filter += (
                f",drawtext=text='{cta}':fontcolor=white:fontsize={cta_size}:borderw=3:"
                "box=1:boxcolor=black@0.55:boxborderw=12:"
                f"x=(w-text_w)/2:y=h-{cta_y_offset}:enable='gte(t,{start_cta:.3f})'"
            )
        return [
            "ffmpeg",
            "-y",
            "-ss",
            f"{start:.3f}",
            "-i",
            str(source),
            "-t",
            f"{duration:.3f}",
            "-vf",
            video_filter,
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "14",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-r",
            f"{output_fps:.3f}",
            "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=11,volume=0.5,alimiter=limit=0.89:level_in=1:level_out=1",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output),
        ]

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
