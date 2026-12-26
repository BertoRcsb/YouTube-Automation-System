"""Deterministic pre-render narrative gate for reviewed Shorts edit plans.

Checks only the structure and internal consistency of an externally reviewed
plan. It does not watch media, authenticate a reviewer, validate artifact bytes
or infer a narrative from discovery signals. Callers must bind the plan to the
actual source and preserve the spec 032 publication block.
"""

from __future__ import annotations

import math
import re
from typing import Any

RUBRIC_VERSION = "034-v1"
_FLAGS = (
    "coherent",
    "non_truncated",
    "truthful",
    "meaningful_event",
    "no_menu_or_empty",
    "continuity_preserved",
)
_KIND_PHASE = {
    "setup": 0,
    "opening": 0,
    "context": 0,
    "event": 1,
    "development": 1,
    "consequence": 2,
    "reaction": 2,
    "payoff": 2,
}


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _sha256(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _interval(value: Any) -> tuple[float, float] | None:
    if not isinstance(value, dict):
        return None
    start, end = value.get("start"), value.get("end")
    if (
        not isinstance(start, (int, float))
        or not isinstance(end, (int, float))
        or type(start) not in (int, float)
        or type(end) not in (int, float)
        or (type(start) is float and not math.isfinite(start))
        or (type(end) is float and not math.isfinite(end))
    ):
        return None
    if start < 0 or end <= start:
        return None
    return start, end


def evaluate_narrative_gate(candidate: dict[str, Any]) -> dict[str, Any]:
    """Validate source identity, review claims, evidence and final source intervals.

    Contract:
      mode="episode"; sources=[{source_id, sha256}];
      segments=[{source_id, sha256, episode_id, start, end}];
      beats=[{same identity/interval, kind, modality, description,
              evidence_ref, evidence_sha256, reviewer_id}];
      reviewer={reviewer_id, attested, reviewed_full_source_intervals,
                coherent, non_truncated, truthful, meaningful_event,
                no_menu_or_empty, continuity_preserved}.

    Times are seconds on the source. The list order is the final edit order, and
    every beat must be fully contained by one retained interval. A reviewed
    interval can contain audio OR visual evidence; discovery signals are ignored.
    A THEMATIC montage across distinct episodes is intentionally deferred:
    it requires a separate labeling/continuity contract, so this milestone
    rejects mixed episodes rather than inventing chronological relationships.
    No result authorizes a render without source binding by the caller, upload,
    or promotion; EDIT_PLAN_VERIFIED describes a structurally eligible plan.
    """
    reject: list[str] = []
    missing: list[str] = []
    duration = None

    def result() -> dict[str, Any]:
        decision = "REJECTED" if reject else "REVIEW_REQUIRED" if missing else "EDIT_PLAN_VERIFIED"
        return {
            "rubric_version": RUBRIC_VERSION,
            "decision": decision,
            "passed": decision == "EDIT_PLAN_VERIFIED",
            "errors": reject + missing,
            "duration_seconds": duration,
            "preferred_duration": duration is not None and 7 <= duration <= 25,
        }

    if not isinstance(candidate, dict):
        missing.append("Narrative review contract absent.")
        return result()

    if candidate.get("mode") != "episode":
        missing.append("Explicit single-episode edit mode required; thematic montage deferred.")

    reviewer = candidate.get("reviewer")
    reviewer_id = None
    if not isinstance(reviewer, dict):
        missing.append("Externally reviewed attestation absent.")
    else:
        reviewer_id = reviewer.get("reviewer_id")
        if not _nonempty(reviewer_id):
            missing.append("Reviewer identity absent.")
        for flag in ("attested", "reviewed_full_source_intervals"):
            if reviewer.get(flag) is not True:
                missing.append(f"Reviewer must affirm {flag}.")
        for flag in _FLAGS:
            if reviewer.get(flag) is False:
                reject.append(f"Reviewer explicitly denies {flag}.")
            elif reviewer.get(flag) is not True:
                missing.append(f"Reviewer must affirm {flag}.")

    sources = candidate.get("sources")
    source_identity = None
    if not isinstance(sources, list) or len(sources) != 1:
        missing.append("Exactly one source required for an episode plan.")
    elif not isinstance(sources[0], dict):
        missing.append("Source identity absent.")
    else:
        source = sources[0]
        if _nonempty(source.get("source_id")) and _sha256(source.get("sha256")):
            source_identity = (source["source_id"], source["sha256"])
        else:
            missing.append("Source ID and exact SHA-256 required.")

    segments = candidate.get("segments")
    intervals: list[tuple[float, float]] = []
    episode_id = None
    if not isinstance(segments, list) or not segments:
        missing.append("Final edit segments absent.")
    else:
        for index, segment in enumerate(segments):
            span = _interval(segment)
            if span is None:
                reject.append(f"Invalid edit interval {index}.")
                continue
            if (
                source_identity is None
                or (segment.get("source_id"), segment.get("sha256")) != source_identity
            ):
                reject.append(f"Edit interval {index} does not bind to the source.")
            if not _nonempty(segment.get("episode_id")):
                missing.append(f"Episode ID absent in edit interval {index}.")
            elif episode_id is None:
                episode_id = segment["episode_id"]
            elif segment["episode_id"] != episode_id:
                reject.append(f"Mixed episodes in edit interval {index}.")
            if intervals and span[0] < intervals[-1][1]:
                reject.append(f"Edit intervals overlap or are out of source order at {index}.")
            intervals.append(span)
        if len(intervals) == len(segments):
            try:
                duration = sum(end - start for start, end in intervals)
            except OverflowError:
                reject.append("Edit duration overflows.")
            if duration is not None and duration > 60:
                reject.append("Effective edit duration exceeds 60 seconds.")
            if duration is not None and type(duration) is float and not math.isfinite(duration):
                duration = None
                reject.append("Edit duration is not finite.")

    beats = candidate.get("beats")
    phases: list[tuple[int, float, float]] = []
    if not isinstance(beats, list) or not beats:
        missing.append("Observed narrative beats absent.")
    else:
        previous_start = None
        for index, beat in enumerate(beats):
            span = _interval(beat)
            if span is None:
                reject.append(f"Invalid observed beat interval {index}.")
                continue
            kind = beat.get("kind")
            phase = _KIND_PHASE.get(kind) if isinstance(kind, str) else None
            if phase is None:
                missing.append(f"Beat {index} lacks an opening/context, event, or payoff role.")
            else:
                phases.append((phase, span[0], span[1]))
            if previous_start is not None and span[0] < previous_start:
                reject.append(f"Observed beats out of source order at {index}.")
            previous_start = span[0]
            if (
                source_identity is None
                or (beat.get("source_id"), beat.get("sha256")) != source_identity
            ):
                reject.append(f"Observed beat {index} does not bind to the source.")
            if episode_id is None or beat.get("episode_id") != episode_id:
                reject.append(f"Observed beat {index} does not bind to the episode.")
            if not any(start <= span[0] and span[1] <= end for start, end in intervals):
                reject.append(f"Observed beat {index} not fully contained in final edit.")
            if beat.get("modality") not in ("audio", "visual"):
                missing.append(f"Beat {index} needs observed audio or visual evidence.")
            if not all(_nonempty(beat.get(key)) for key in ("description", "evidence_ref")):
                missing.append(f"Beat {index} needs an observed fact and evidence reference.")
            if not _sha256(beat.get("evidence_sha256")):
                missing.append(f"Beat {index} needs exact evidence SHA-256.")
            if not _nonempty(reviewer_id) or beat.get("reviewer_id") != reviewer_id:
                missing.append(f"Beat {index} needs attribution to the plan reviewer.")

    if {phase for phase, _, _ in phases} != {0, 1, 2}:
        missing.append("Require observed setup/context, meaningful event and consequence/reaction.")
    else:
        if [phase for phase, _, _ in phases] != sorted(phase for phase, _, _ in phases):
            reject.append("Narrative roles not in setup/event/payoff order.")
        first = {phase: min(start for p, start, _ in phases if p == phase) for phase in (0, 1, 2)}
        if not first[0] < first[1] < first[2]:
            reject.append("Narrative phases do not show distinct chronological development.")
        # Brief overlaps can be legitimate (e.g. an immediate reaction while
        # an event unfolds), but a later phase must extend beyond the previous
        # phase. A payoff enclosed within earlier events is ambiguous.
        last = {phase: max(end for p, _, end in phases if p == phase) for phase in (0, 1, 2)}
        if not last[0] < last[1] < last[2]:
            reject.append("Narrative phase ends do not progress from setup to event to payoff.")
    return result()
