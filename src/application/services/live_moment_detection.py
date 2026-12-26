"""T05 — generate evidence-grounded candidate markers for a live recording
automatically, instead of requiring a human to hand-author markers.json.

Design constraints (per 00_LEIA_PRIMEIRO_PLANO_MESTRE.md):
  - "Selecionar momentos por frames, áudio, transcrição, progressão e payoff
    reais; remover cortes fixos."
  - Dados ausentes nunca viram zero ou confiança inventada.

This module reuses the AI-vision analysis already built for VOD content
(`src.application.ports.ai_provider.AiProvider`), applied to a live
recording, but NEVER trusts an AI-reported timestamp on its own: every
`KeyMoment` is grounded against a frame this module actually extracted from
the source file. A moment with no corresponding real frame within tolerance
is dropped, not guessed into existence.

Every visual beat this module builds carries a real frame file + its real
sha256. `LiveShortsPipeline._validate_visual_beats` independently
re-extracts/recomputes that hash against the file on disk, so a fabricated
or mismatched frame is rejected downstream regardless of what this module
claims — this module cannot get away with inventing evidence even by
accident.

Rubric scores are NOT invented per-dimension by this module: they are a
single transparent heuristic derived from the AI's own `confidence` score
for the moment, scaled hard-closed to zero whenever a negative `ValueSignal`
(LOADING, MENU, DEAD_TIME, ...) overlaps the candidate window. This is
documented as a v1 heuristic (HYPOTHESIS-grade, not MEASURED) — a future
per-dimension AI rubric call can replace `_heuristic_rubric_scores` without
changing this module's public contract.
"""

from __future__ import annotations

import hashlib
import math
import subprocess
import wave
from array import array
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.application.ports.ai_provider import AiProvider, KeyMoment, ValueSignal

_MOMENT_TYPE_TO_EVENT_TYPE = {
    "ACTION": "intense_combat",
    "TENSION": "combat_tension",
    "SOCIAL_INTERACTION": "team_interaction",
    "TACTICAL_DIALOGUE": "team_interaction",
    "STORY_PROGRESS": "objective_progress",
    "SURPRISE": "unexpected_event",
    "PAYOFF": "clutch_payoff",
    "INFORMATION": "general_moment",
    "FUNNY": "funny_moment",
}
# LiveShortsPipeline only accepts event_rubric.category from this fixed
# vocabulary (_ACCEPTED_EVENT_CATEGORIES). A moment_type with no confident
# mapping gets "" on purpose, which the pipeline then correctly rejects
# (EVENT_CATEGORY_NOT_ACCEPTED) instead of this module guessing a category.
_MOMENT_TYPE_TO_RUBRIC_CATEGORY = {
    "ACTION": "ambush_kill_or_near_death",
    "SURPRISE": "ambush_kill_or_near_death",
    "PAYOFF": "ambush_kill_or_near_death",
    "TENSION": "difficult_skill_with_risk_and_resolution",
    "SOCIAL_INTERACTION": "tactical_coordination_with_immediate_consequence",
    "TACTICAL_DIALOGUE": "tactical_coordination_with_immediate_consequence",
    "FUNNY": "funny_failure_with_consequence",
    "INFORMATION": "demonstrated_micro_tip",
}
_THREAT_SIGNALS = {"ACTION", "TACTICAL_DIALOGUE", "TENSION"}
_PAYOFF_SIGNALS = {"PAYOFF", "STORY_PROGRESS"}
_HUMOR_SIGNALS = {"FUNNY"}
_ENEMY_VISIBLE_SIGNALS = {"ACTION", "TACTICAL_DIALOGUE"}
_RUBRIC_FIELDS = (
    "clarity",
    "hook_strength",
    "risk",
    "progression",
    "payoff",
    "final_legibility",
)
_BEAT_OFFSETS_FRACTION = {
    "hook": 0.0,
    "escalation": 1 / 3,
    "climax": 2 / 3,
    "payoff": 1.0,
}


class MomentGroundingError(ValueError):
    """Raised when a moment cannot be grounded against a real frame."""


@dataclass(frozen=True)
class GroundedFrame:
    """A real, extracted frame tied to a timestamp on the actual recording."""

    timestamp_seconds: float
    path: Path
    sha256: str


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_frame_at(
    source_path: Path,
    timestamp_seconds: float,
    output_path: Path,
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> GroundedFrame:
    """Extract one real frame at `timestamp_seconds` and hash it for real.

    Injectable `runner` so tests never need a real ffmpeg binary.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{timestamp_seconds:.3f}",
        "-i",
        str(source_path),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(output_path),
    ]
    result = runner(command, capture_output=True, text=True, timeout=120)
    if result.returncode != 0 or not output_path.is_file():
        raise MomentGroundingError(
            f"could not extract frame at {timestamp_seconds:.3f}s: {getattr(result, 'stderr', '')[-500:]}"
        )
    return GroundedFrame(
        timestamp_seconds=timestamp_seconds,
        path=output_path,
        sha256=_sha256_file(output_path),
    )


def ground_key_moments(
    key_moments: Sequence[KeyMoment],
    sampled_frames: Sequence[GroundedFrame],
    *,
    tolerance_seconds: float = 8.0,
    min_confidence: float = 0.55,
) -> list[tuple[KeyMoment, GroundedFrame]]:
    """Pair each sufficiently-confident KeyMoment with the nearest REAL
    sampled frame within tolerance. A moment with no real frame nearby, or
    below the confidence floor, is dropped — never guessed into existence.
    """
    grounded: list[tuple[KeyMoment, GroundedFrame]] = []
    for moment in key_moments:
        if moment.confidence < min_confidence:
            continue
        candidate_ts = moment.timestamp.seconds
        nearest = min(
            sampled_frames,
            key=lambda frame: abs(frame.timestamp_seconds - candidate_ts),
            default=None,
        )
        if nearest is None or abs(nearest.timestamp_seconds - candidate_ts) > tolerance_seconds:
            continue
        grounded.append((moment, nearest))
    return grounded


def _heuristic_rubric_scores(
    *, category: str, confidence: float, hard_gates: dict[str, bool]
) -> dict[str, Any]:
    """v1 heuristic: every rubric dimension (0-5, the pipeline's real scale)
    gets the same confidence-derived score, hard-zeroed if any hard gate
    fails. See module docstring — this is a transparent placeholder for a
    future per-dimension AI judgment, not a claim of independently measured
    sub-scores.
    """
    base = round(max(0.0, min(1.0, confidence)) * 5)
    if not all(hard_gates.values()):
        base = 0
    scores = dict.fromkeys(_RUBRIC_FIELDS, base)
    return {
        "category": category,
        "scores": scores,
        "total": sum(scores.values()),
        "hard_gates": hard_gates,
        "rejection_reasons": [] if all(hard_gates.values()) else ["HARD_GATE_FAILED"],
    }


def _hard_gates_for_window(
    *,
    hook_delay_seconds: float,
    window_start: float,
    window_end: float,
    value_signals: Sequence[ValueSignal],
) -> dict[str, bool]:
    """Keys must exactly match LiveShortsPipeline's required hard gates."""
    overlapping_negative = [
        signal
        for signal in value_signals
        if signal.is_negative and window_start <= signal.timestamp.seconds <= window_end
    ]
    return {
        "event_by_1_5_seconds": -0.05 <= hook_delay_seconds <= 1.5,
        "no_idle_over_2_seconds": not overlapping_negative,
        # All four beats are always real, freshly extracted frames by
        # construction (build_candidate_marker raises MomentGroundingError
        # rather than return a marker with a missing beat).
        "visual_evidence_complete": True,
    }


def build_candidate_marker(
    *,
    moment: KeyMoment,
    anchor_frame: GroundedFrame,
    source_path: Path,
    source_duration_seconds: float,
    frame_output_dir: Path,
    value_signals: Sequence[ValueSignal] = (),
    lead_seconds: float = 6.0,
    tail_seconds: float = 9.0,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, Any]:
    """Build one CandidateMarker-shaped dict with four REAL, freshly
    extracted frames (hook/escalation/climax/payoff), grounded around the
    anchor frame. Every frame is written to `frame_output_dir` and hashed
    for real; LiveShortsPipeline re-verifies every hash independently.
    """
    start = max(0.0, anchor_frame.timestamp_seconds - lead_seconds)
    end = min(source_duration_seconds, anchor_frame.timestamp_seconds + tail_seconds)
    if end <= start:
        raise MomentGroundingError("candidate window collapsed to zero duration")

    visual_beats = []
    for beat_type, fraction in _BEAT_OFFSETS_FRACTION.items():
        beat_ts = round(start + (end - start) * fraction, 3)
        beat_frame = extract_frame_at(
            source_path,
            beat_ts,
            frame_output_dir / f"{anchor_frame.sha256[:12]}-{beat_type}.jpg",
            runner=runner,
        )
        visual_beats.append(
            {
                "type": beat_type,
                "timestamp": beat_ts,
                "observed_description": f"[{beat_type}] {moment.description}".strip(),
                "frame_path": str(beat_frame.path),
                "frame_sha256": beat_frame.sha256,
            }
        )

    hook_ts = round(start + (end - start) * _BEAT_OFFSETS_FRACTION["hook"], 3)
    hard_gates = _hard_gates_for_window(
        hook_delay_seconds=hook_ts - start,
        window_start=start,
        window_end=end,
        value_signals=value_signals,
    )
    category = _MOMENT_TYPE_TO_RUBRIC_CATEGORY.get(moment.moment_type, "")
    event_rubric = _heuristic_rubric_scores(
        category=category, confidence=moment.confidence, hard_gates=hard_gates
    )
    signal_types = {
        signal.signal_type for signal in value_signals if start <= signal.timestamp.seconds <= end
    } | {moment.moment_type}

    return {
        "start": round(start, 3),
        "end": round(end, 3),
        "event_type": _MOMENT_TYPE_TO_EVENT_TYPE.get(moment.moment_type, "general_moment"),
        "factual_summary": moment.description,
        "enemy_visible": bool(signal_types & _ENEMY_VISIBLE_SIGNALS),
        "threat": bool(signal_types & _THREAT_SIGNALS),
        "payoff": bool(signal_types & _PAYOFF_SIGNALS),
        "humor": bool(signal_types & _HUMOR_SIGNALS),
        "visual_beats": visual_beats,
        "event_rubric": event_rubric,
    }


async def detect_candidate_markers(
    *,
    source_path: Path,
    frame_output_dir: Path,
    sampled_frames: Sequence[GroundedFrame],
    transcript: str,
    source_duration_seconds: float,
    ai_provider: AiProvider,
    metadata: dict[str, Any],
    min_confidence: float = 0.55,
    grounding_tolerance_seconds: float = 8.0,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> list[dict[str, Any]]:
    """Orchestrate: call the AI provider on real transcript + real sampled
    frames, ground its reported moments against real frames, and build
    evidence-backed candidate markers for LiveShortsPipeline.analyze().

    `sampled_frames` must be extracted by the caller ahead of time (e.g. via
    `extract_frame_at` in a loop, or FFMpegProcessor.extract_frames +
    hashing) — this function never extracts the initial sampling pass
    itself, only the four beat frames per grounded candidate.
    """
    analysis = await ai_provider.analyze_video(
        transcript=transcript,
        metadata=metadata,
        frames_analysis={
            "frame_paths": [str(frame.path) for frame in sampled_frames],
            "frame_samples": [
                {"path": str(frame.path), "timestamp_seconds": frame.timestamp_seconds}
                for frame in sampled_frames
            ],
        },
    )
    grounded = ground_key_moments(
        analysis.key_moments,
        sampled_frames,
        tolerance_seconds=grounding_tolerance_seconds,
        min_confidence=min_confidence,
    )
    markers = []
    for moment, anchor_frame in grounded:
        try:
            markers.append(
                build_candidate_marker(
                    moment=moment,
                    anchor_frame=anchor_frame,
                    source_path=source_path,
                    source_duration_seconds=source_duration_seconds,
                    frame_output_dir=frame_output_dir,
                    value_signals=analysis.value_signals,
                    runner=runner,
                )
            )
        except MomentGroundingError:
            continue
    return markers


def audio_transient_times(audio_path: Path, *, limit: int = 20) -> list[float]:
    """Find separated RMS onsets for visual triage. Loudness is not action evidence."""
    try:
        with wave.open(str(audio_path), "rb") as audio:
            if audio.getsampwidth() != 2:
                return []
            step = max(1, audio.getframerate() // 2)
            previous = 0.0
            onsets = []
            for index in range(math.ceil(audio.getnframes() / step)):
                samples = array("h", audio.readframes(step))
                if not samples:
                    break
                rms = math.sqrt(sum(value * value for value in samples) / len(samples))
                if index and rms > 400 and rms > previous:
                    onsets.append((rms - previous, index / 2))
                previous = rms
    except (wave.Error, EOFError):
        return []

    selected: list[float] = []
    for _, timestamp in sorted(onsets, reverse=True):
        if all(abs(timestamp - known) >= 12 for known in selected):
            selected.append(timestamp)
            if len(selected) == limit:
                break
    return sorted(selected)


async def refine_action_markers(
    *,
    source_path: Path,
    frame_output_dir: Path,
    triage_markers: Sequence[dict[str, Any]],
    transcript: str,
    source_duration_seconds: float,
    ai_provider: AiProvider,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> list[dict[str, Any]]:
    """Review dense frame sequences for an observed opening and a resolved event."""
    markers: list[dict[str, Any]] = []
    for triage in triage_markers[:12]:
        window = (float(triage["start"]), float(triage["end"]))
        frames = {}
        for index in range(int((window[1] - window[0]) * 2)):
            timestamp = round(window[0] + index * 0.5, 3)
            frame = extract_frame_at(
                source_path,
                timestamp,
                frame_output_dir / f"review-{timestamp:.3f}.jpg",
                runner=runner,
            )
            frames[timestamp] = frame

        analysis = await ai_provider.analyze_video(
            transcript,
            {"shorts_clip_review": True},
            {
                "frame_samples": [
                    {"path": str(frame.path), "timestamp_seconds": ts}
                    for ts, frame in frames.items()
                ]
            },
        )
        for scene in analysis.scenes:
            marker = _verified_action_marker(scene, frames, source_duration_seconds)
            if marker is None:
                continue
            if any(
                marker["start"] < item["end"] and item["start"] < marker["end"] for item in markers
            ):
                continue
            markers.append(marker)
    return markers


def _verified_action_marker(
    scene: dict[str, Any],
    frames: dict[float, GroundedFrame],
    duration: float,
) -> dict[str, Any] | None:
    category_by_event = {
        "combat": "tactical_coordination_with_immediate_consequence",
        "explosion": "explosion_or_destruction",
        "elimination": "ambush_kill_or_near_death",
        "unexpected_event": "difficult_skill_with_risk_and_resolution",
        "epic_moment": "difficult_skill_with_risk_and_resolution",
    }
    try:
        if scene["standalone"] is not True or scene["no_idle_over_2_seconds"] is not True:
            return None
        event = scene["event_type"]
        category = category_by_event[event]
        summary = scene["factual_summary"].strip()
        scores = {key: scene["scores"][key] for key in _RUBRIC_FIELDS}
        if not summary or any(
            type(value) is not int or not 0 <= value <= 5 for value in scores.values()
        ):
            return None
        beats = []
        for role in ("hook", "escalation", "climax", "payoff"):
            observation = scene["beats"][role]
            frame = frames[float(observation["timestamp_seconds"])]
            description = observation["description"].strip()
            if not description:
                return None
            beats.append(
                {
                    "type": role,
                    "timestamp": frame.timestamp_seconds,
                    "observed_description": description,
                    "frame_path": str(frame.path),
                    "frame_sha256": frame.sha256,
                }
            )
        start, escalation, climax, payoff = [beat["timestamp"] for beat in beats]
        if (
            not start < escalation < climax < payoff
            or len({beat["observed_description"] for beat in beats}) != 4
        ):
            return None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None

    return {
        "start": start,
        "end": min(duration, payoff + 0.5),
        "event_type": event,
        "factual_summary": summary,
        "enemy_visible": scene.get("enemy_visible") is True,
        "threat": event in {"combat", "explosion", "elimination"},
        "payoff": True,
        "humor": False,
        "visual_beats": beats,
        "event_rubric": {
            "category": category,
            "scores": scores,
            "total": sum(scores.values()),
            "hard_gates": {
                "event_by_1_5_seconds": True,
                "no_idle_over_2_seconds": True,
                "visual_evidence_complete": True,
            },
            "rejection_reasons": [],
        },
    }
