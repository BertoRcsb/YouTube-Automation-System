"""Local frame evidence and source/render comparison generation for Shorts v2."""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw


class VisualEvidenceError(RuntimeError):
    """Raised when visual evidence cannot be generated truthfully."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ShortsVisualEvidence:
    """Extract source beats and compare full-frame gameplay with a vertical render."""

    def __init__(
        self,
        *,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.runner = runner

    def evidence_markers(
        self,
        *,
        source: Path,
        markers_document: Mapping[str, Any],
        workspace: Path,
    ) -> dict[str, Any]:
        markers = markers_document.get("markers")
        if not isinstance(markers, list) or not markers:
            raise VisualEvidenceError("Markers document requires a non-empty markers list")
        evidence_root = workspace / "visual_evidence"
        evidenced: list[dict[str, Any]] = []
        storyboard_rows: list[tuple[str, Path]] = []
        for marker_index, marker in enumerate(markers, start=1):
            if not isinstance(marker, Mapping):
                raise VisualEvidenceError("Every marker must be an object")
            beats = marker.get("visual_beats")
            if not isinstance(beats, list) or not beats:
                raise VisualEvidenceError(
                    f"Marker {marker_index} requires visual_beats before evidence extraction"
                )
            normalized_beats: list[dict[str, Any]] = []
            marker_dir = evidence_root / f"marker-{marker_index:02d}"
            for beat in beats:
                if not isinstance(beat, Mapping):
                    raise VisualEvidenceError("Every visual beat must be an object")
                beat_type = str(beat.get("type", "")).strip().lower()
                description = str(beat.get("observed_description", "")).strip()
                try:
                    timestamp = float(beat["timestamp"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise VisualEvidenceError(
                        "Every visual beat requires a numeric timestamp"
                    ) from exc
                if not beat_type or not description:
                    raise VisualEvidenceError(
                        "Every visual beat requires type and observed_description"
                    )
                frame = marker_dir / f"{beat_type}-{timestamp:.3f}.jpg"
                self._extract_frame(source, timestamp, frame)
                normalized = {
                    **dict(beat),
                    "type": beat_type,
                    "timestamp": timestamp,
                    "observed_description": description,
                    "frame_path": str(frame.resolve()),
                    "frame_sha256": sha256_file(frame),
                }
                normalized_beats.append(normalized)
                storyboard_rows.append((f"M{marker_index} {beat_type}: {description}", frame))
            evidenced.append({**dict(marker), "visual_beats": normalized_beats})

        storyboard = workspace / "storyboard.v2.jpg"
        self._storyboard(storyboard_rows, storyboard)
        return {
            **dict(markers_document),
            "schema_version": 2,
            "markers": evidenced,
            "storyboard_path": str(storyboard.resolve()),
            "storyboard_sha256": sha256_file(storyboard),
            "remote_writes": 0,
        }

    def compare_candidate(
        self,
        *,
        source: Path,
        render: Path,
        candidate: Mapping[str, Any],
        output_dir: Path,
    ) -> list[dict[str, Any]]:
        comparisons: list[dict[str, Any]] = []
        start = float(candidate["start"])
        beats = candidate.get("visual_beats", [])
        for beat in beats:
            beat_type = str(beat.get("type", "")).lower()
            if beat_type not in {"hook", "climax", "payoff"}:
                continue
            source_timestamp = float(beat["timestamp"])
            # A beat exactly at the candidate's end (e.g. payoff == end) maps to a
            # render_timestamp equal to the render's own duration, which has no
            # frame to extract. Clamp with a small safety margin before the end.
            render_duration = float(candidate["end"]) - start
            render_timestamp = max(0.0, min(source_timestamp - start, render_duration - 0.1))
            beat_dir = output_dir / beat_type
            source_frame = beat_dir / "source.jpg"
            render_frame = beat_dir / "render.jpg"
            comparison_frame = beat_dir / "comparison.jpg"
            self._extract_frame(source, source_timestamp, source_frame)
            self._extract_frame(render, render_timestamp, render_frame)
            self._side_by_side(source_frame, render_frame, comparison_frame, beat_type)
            comparisons.append(
                {
                    "type": beat_type,
                    "source_timestamp": source_timestamp,
                    "render_timestamp": render_timestamp,
                    "source_frame_path": str(source_frame.resolve()),
                    "source_frame_sha256": sha256_file(source_frame),
                    "render_frame_path": str(render_frame.resolve()),
                    "render_frame_sha256": sha256_file(render_frame),
                    "comparison_frame_path": str(comparison_frame.resolve()),
                    "comparison_frame_sha256": sha256_file(comparison_frame),
                }
            )
        if {item["type"] for item in comparisons} != {"hook", "climax", "payoff"}:
            raise VisualEvidenceError(
                "Candidate requires hook, climax and payoff comparison frames"
            )
        return comparisons

    def _extract_frame(self, media: Path, timestamp: float, output: Path) -> None:
        output.parent.mkdir(parents=True, exist_ok=True)
        command = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{timestamp:.3f}",
            "-i",
            str(media),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(output),
        ]
        result = self.runner(command, capture_output=True, text=True, timeout=120)
        if result.returncode != 0 or not output.is_file():
            raise VisualEvidenceError(
                f"Could not extract frame at {timestamp:.3f}s: {result.stderr[-500:]}"
            )

    @staticmethod
    def _storyboard(rows: list[tuple[str, Path]], output: Path) -> None:
        width = 640
        image_rows: list[Image.Image] = []
        for label, path in rows:
            with Image.open(path) as raw:
                frame = raw.convert("RGB")
                height = round(width * frame.height / frame.width)
                frame = frame.resize((width, height))
            row = Image.new("RGB", (width, height + 44), "black")
            row.paste(frame, (0, 44))
            ImageDraw.Draw(row).text((10, 12), label[:100], fill="white")
            image_rows.append(row)
        canvas = Image.new("RGB", (width, sum(row.height for row in image_rows)), "black")
        y = 0
        for row in image_rows:
            canvas.paste(row, (0, y))
            y += row.height
        output.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(output, quality=90)

    @staticmethod
    def _side_by_side(source: Path, render: Path, output: Path, label: str) -> None:
        target_height = 720
        panels: list[Image.Image] = []
        for path in (source, render):
            with Image.open(path) as raw:
                image = raw.convert("RGB")
                width = round(target_height * image.width / image.height)
                panels.append(image.resize((width, target_height)))
        canvas = Image.new(
            "RGB", (sum(panel.width for panel in panels), target_height + 44), "black"
        )
        x = 0
        for panel in panels:
            canvas.paste(panel, (x, 44))
            x += panel.width
        ImageDraw.Draw(canvas).text((10, 12), f"SOURCE | RENDER — {label}", fill="white")
        output.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(output, quality=90)


__all__ = ["ShortsVisualEvidence", "VisualEvidenceError", "sha256_file"]
