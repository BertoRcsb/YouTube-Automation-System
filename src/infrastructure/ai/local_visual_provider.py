"""Local evidence-based video analyzer.

This provider does not use synthetic fixtures. It scores extracted frames and
transcript text to produce a conservative retention/editing signal when no
external visual model is configured.
"""

from __future__ import annotations

from pathlib import Path
from statistics import mean

from PIL import Image, ImageFilter, ImageStat

from src.application.ports.ai_provider import KeyMoment, PacingIssue, VideoAnalysisResult
from src.domain.value_objects.timestamp import Timestamp
from src.infrastructure.video.ffmpeg_processor import FrameSample


class LocalVisualAiProvider:
    """Analyze real extracted frames and transcript with deterministic metrics."""

    async def analyze_video(
        self,
        transcript: str,
        metadata: dict,
        frames_analysis: dict | None = None,
    ) -> VideoAnalysisResult:
        duration = float(metadata.get("duration_seconds") or metadata.get("duration") or 0.0)
        frame_samples = self._normalize_frame_samples(frames_analysis)

        scored = []
        for sample in frame_samples:
            frame_path = sample.path
            metrics = self._score_frame(frame_path)
            if not metrics:
                continue
            metrics["timestamp"] = float(sample.timestamp_seconds)
            scored.append(metrics)

        if not scored:
            return VideoAnalysisResult(
                key_moments=[],
                pacing_issues=[],
                engagement_score=0.0,
                recommendations=["LOCAL_ASSET_ANALYSIS_INSUFFICIENT"],
                capability="LOCAL_VISUAL_ANALYSIS",
                scenes=[],
            )

        scores = [float(item["score"]) for item in scored]
        avg_score = mean(scores)
        high_threshold = max(avg_score * 1.15, 0.45)
        low_threshold = min(avg_score * 0.65, 0.28)

        key_moments = [
            KeyMoment(
                timestamp=Timestamp(int(item["timestamp"] * 1000)),
                moment_type="visual_highlight",
                description=(
                    "High visual activity frame from local asset "
                    f"(contrast={item['contrast']:.1f}, sharpness={item['sharpness']:.1f})"
                ),
                confidence=min(float(item["score"]), 1.0),
            )
            for item in sorted(scored, key=lambda value: value["score"], reverse=True)[:20]
            if item["score"] >= high_threshold
        ]

        pacing_issues = self._low_activity_ranges(scored, low_threshold, duration)
        scenes = [
            {
                "start": round(max(item["timestamp"] - 2.5, 0.0), 2),
                "end": round(min(item["timestamp"] + 2.5, duration or item["timestamp"] + 2.5), 2),
                "visual_score": round(float(item["score"]), 4),
                "source": "LOCAL_ASSET",
            }
            for item in scored
        ]

        transcript_bonus = 10.0 if transcript and "[No speech detected" not in transcript else 0.0
        engagement = min(100.0, (avg_score * 85.0) + transcript_bonus + min(len(key_moments), 10))
        return VideoAnalysisResult(
            key_moments=key_moments,
            pacing_issues=pacing_issues,
            engagement_score=round(engagement, 2),
            recommendations=[
                "Use LOCAL_ASSET visual peaks as hook/thumbnail candidates.",
                "Cut or trim sustained low-activity ranges unless needed for context.",
            ],
            capability="LOCAL_VISUAL_ANALYSIS",
            scenes=scenes,
        )

    @staticmethod
    def _score_frame(frame_path: str) -> dict[str, float] | None:
        path = Path(frame_path)
        if not path.exists():
            return None
        img = Image.open(path).convert("L")
        edges = img.filter(ImageFilter.FIND_EDGES)
        stat = ImageStat.Stat(img)
        edge_stat = ImageStat.Stat(edges)
        contrast = float(stat.stddev[0])
        brightness = float(stat.mean[0])
        sharpness = float(edge_stat.var[0])
        entropy = float(img.entropy())
        score = (
            min(contrast, 75.0) / 75.0 * 0.34
            + min(sharpness, 2500.0) / 2500.0 * 0.33
            + min(entropy, 8.0) / 8.0 * 0.33
        )
        if brightness < 24 or brightness > 232:
            score *= 0.55
        return {
            "contrast": contrast,
            "brightness": brightness,
            "sharpness": sharpness,
            "entropy": entropy,
            "score": score,
        }

    @staticmethod
    def _normalize_frame_samples(frames_analysis: dict | None) -> list[FrameSample]:
        samples = (frames_analysis or {}).get("frame_samples") or []
        normalized: list[FrameSample] = []
        for sample in samples:
            if isinstance(sample, FrameSample):
                normalized.append(sample)
                continue
            if isinstance(sample, dict) and sample.get("path"):
                normalized.append(
                    FrameSample(
                        path=str(sample["path"]),
                        timestamp_seconds=float(sample.get("timestamp_seconds", 0.0)),
                        source_width=sample.get("source_width"),
                        source_height=sample.get("source_height"),
                    )
                )
        if normalized:
            return normalized

        frame_paths = list((frames_analysis or {}).get("frame_paths") or [])
        return [
            FrameSample(path=str(path), timestamp_seconds=0.0)
            for path in frame_paths
        ]

    @staticmethod
    def _low_activity_ranges(
        scored: list[dict[str, float]],
        low_threshold: float,
        duration: float,
    ) -> list[PacingIssue]:
        ranges: list[tuple[float, float]] = []
        start: float | None = None
        last_ts = 0.0
        for item in scored:
            ts = float(item["timestamp"])
            if item["score"] <= low_threshold:
                if start is None:
                    start = max(ts - 2.5, 0.0)
                last_ts = ts
            elif start is not None:
                end = min(last_ts + 2.5, duration or last_ts + 2.5)
                if end - start >= 8.0:
                    ranges.append((start, end))
                start = None
        if start is not None:
            end = min(last_ts + 2.5, duration or last_ts + 2.5)
            if end - start >= 8.0:
                ranges.append((start, end))

        return [
            PacingIssue(
                start=Timestamp(int(start * 1000)),
                end=Timestamp(int(end * 1000)),
                issue_type="low_visual_activity",
                severity=0.65,
            )
            for start, end in ranges[:30]
        ]
