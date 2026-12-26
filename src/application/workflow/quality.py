from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TranscriptAudit:
    status: str
    reasons: tuple[str, ...]
    segment_count: int
    duplicate_ratio: float
    lexical_diversity: float
    coverage_ratio: float
    max_end_ms: int
    max_segment_duration_ms: int = 0
    dominant_token_ratio: float = 0.0


def audit_transcript(payload: dict[str, Any], duration_ms: int) -> TranscriptAudit:
    """Fail-closed audit for ASR output before it can drive public metadata."""
    segments = payload.get("segments") or []
    texts = [
        str(item.get("text", "")).strip().casefold() for item in segments if isinstance(item, dict)
    ]
    words = [word for text in texts for word in text.split() if word]
    token_counts = Counter(words)
    unique_texts = len({text for text in texts if text})
    unique_words = len(set(words))
    max_end_ms = max(
        (int(float(item.get("end", 0)) * 1000) for item in segments if isinstance(item, dict)),
        default=0,
    )
    max_segment_duration_ms = max(
        (
            max(0, int((float(item.get("end", 0)) - float(item.get("start", 0))) * 1000))
            for item in segments
            if isinstance(item, dict)
        ),
        default=0,
    )
    covered_ms = sum(
        max(
            0,
            min(duration_ms, int(float(item.get("end", 0)) * 1000))
            - max(0, int(float(item.get("start", 0)) * 1000)),
        )
        for item in segments
        if isinstance(item, dict)
    )
    coverage_ratio = min(1.0, covered_ms / duration_ms) if duration_ms else 0.0
    duplicate_ratio = 1.0 - (unique_texts / len(texts)) if texts else 1.0
    lexical_diversity = unique_words / len(words) if words else 0.0
    dominant_token_ratio = max(token_counts.values(), default=0) / len(words) if words else 0.0
    longest_repeated_run = 0
    current_run = 0
    previous_text = None
    for text in texts:
        if text and text == previous_text:
            current_run += 1
        else:
            current_run = 1 if text else 0
        longest_repeated_run = max(longest_repeated_run, current_run)
        previous_text = text
    reasons: list[str] = []
    if not texts:
        reasons.append("TRANSCRIPT_EMPTY")
    if duplicate_ratio > 0.35:
        reasons.append("TRANSCRIPT_REPETITIVE")
    if lexical_diversity < 0.12:
        reasons.append("TRANSCRIPT_LOW_LEXICAL_DIVERSITY")
    if max_end_ms > duration_ms + 1000:
        reasons.append("TRANSCRIPT_TIMESTAMP_OUT_OF_RANGE")
    if max_segment_duration_ms > 60_000:
        reasons.append("TRANSCRIPT_SEGMENT_DURATION_OUTLIER")
    if dominant_token_ratio > 0.08:
        reasons.append("TRANSCRIPT_TOKEN_DOMINANCE")
    if longest_repeated_run >= 5:
        reasons.append("TRANSCRIPT_REPEATED_RUN")
    if coverage_ratio < 0.05 and texts:
        reasons.append("TRANSCRIPT_COVERAGE_TOO_LOW")
    return TranscriptAudit(
        status="VALID" if not reasons else "INVALID",
        reasons=tuple(reasons),
        segment_count=len(segments),
        duplicate_ratio=round(duplicate_ratio, 6),
        lexical_diversity=round(lexical_diversity, 6),
        coverage_ratio=round(coverage_ratio, 6),
        max_end_ms=max_end_ms,
        max_segment_duration_ms=max_segment_duration_ms,
        dominant_token_ratio=round(dominant_token_ratio, 6),
    )


def validate_timeline(payload: dict[str, Any], duration_ms: int) -> tuple[bool, tuple[str, ...]]:
    mappings = payload.get("mappings") or payload.get("segments") or []
    reasons: list[str] = []
    previous = -1
    covered = 0
    for item in mappings:
        start = int(item.get("start_ms", item.get("start", 0)))
        end = int(item.get("end_ms", item.get("end", 0)))
        # Timeline timestamps are rounded to integer milliseconds during
        # persistence. Allow the same one-second rounding tolerance used by
        # transcript validation when the final source endpoint is fractional.
        if start < 0 or end <= start or end > duration_ms + 1000:
            reasons.append("TIMELINE_INTERVAL_INVALID")
        if start < previous:
            reasons.append("TIMELINE_NOT_ORDERED")
        previous = start
        covered += max(0, end - start)
    if not mappings:
        reasons.append("TIMELINE_EMPTY")
    if duration_ms and covered / duration_ms < 0.95:
        reasons.append("TIMELINE_COVERAGE_INCOMPLETE")
    return not reasons, tuple(dict.fromkeys(reasons))
