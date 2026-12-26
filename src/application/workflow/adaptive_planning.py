from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from .universal_contracts import (
    CapabilityPlan,
    ContentFormat,
    ContentProfile,
    MediaProbe,
    Segment,
    SegmentManifest,
)


@dataclass(frozen=True)
class AdaptiveSegmenter:
    overlap_ms: int = 10_000
    dense_window_ms: int = 6 * 60_000
    sparse_window_ms: int = 12 * 60_000

    def build(self, probe: MediaProbe, source_hash: str, configuration: dict) -> SegmentManifest:
        if probe.duration_ms <= 0:
            raise ValueError("duration must be positive")
        config_hash = hashlib.sha256(
            json.dumps(configuration, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        window = self.dense_window_ms if probe.speech_density >= 0.5 else self.sparse_window_ms
        if probe.scene_change_density >= 0.75:
            window = max(60_000, window // 2)
        segments: list[Segment] = []
        start = 0
        index = 0
        while start < probe.duration_ms:
            end = min(probe.duration_ms, start + window)
            segments.append(
                Segment(index=index, start_ms=start, end_ms=end, overlap_ms=self.overlap_ms)
            )
            if end == probe.duration_ms:
                break
            start = end - min(self.overlap_ms, end)
            index += 1
        return SegmentManifest(
            source_hash=source_hash,
            configuration_hash=config_hash,
            duration_ms=probe.duration_ms,
            segments=tuple(segments),
            coverage_ratio=1.0,
            checkpoints=tuple(f"segment:{s.index}" for s in segments),
        )


def build_capability_plan(
    profile: ContentProfile, available: set[str], mode: str = "MAX"
) -> CapabilityPlan:
    required: set[str] = {"media_probe", "visual_analysis"}
    optional: set[str] = {"ocr", "audio_analysis"}
    not_applicable: set[str] = set()
    if profile.speech_detected:
        required.add("transcription")
    else:
        not_applicable.add("transcription")
    if ContentFormat.TUTORIAL in profile.labels:
        required.add("dependency_analysis")
    if ContentFormat.INTERVIEW in profile.labels or ContentFormat.PODCAST in profile.labels:
        required.add("speaker_turns")
    if ContentFormat.MUSIC in profile.labels:
        required.add("audio_structure")
    unavailable = required - available
    return CapabilityPlan(
        required=tuple(sorted(required)),
        optional=tuple(sorted(optional - required)),
        not_applicable=tuple(sorted(not_applicable)),
        unavailable_required=tuple(sorted(unavailable)),
        mode=mode,
    )
