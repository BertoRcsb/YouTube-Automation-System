"""LangGraph nodes for the live→shorts automation pipeline.

Each node is an async function that wraps a service method. Nodes are idempotent:
they check if the output artifact already exists with the expected hash and skip
if so. No frames, bytes, or large JSON payloads are stored in state — only
paths and hashes.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from src.application.graphs.state import RunState
from src.application.ports.ai_provider import AiProvider
from src.application.services.live_moment_detection import (
    GroundedFrame,
    audio_transient_times,
    detect_candidate_markers,
    extract_frame_at,
    refine_action_markers,
)
from src.application.services.live_shorts_pipeline import (
    LiveShortsPipeline,
    PipelineGateError,
    _research_evidence_ids,
)
from src.application.services.shorts_perceptual_qc import measure_audio, measure_sharpness
from src.application.services.shorts_renderer import ShortsRenderer
from src.application.services.shorts_visual_evidence import (
    ShortsVisualEvidence,
)


def _pipeline_for(live_id: str | None, state: RunState) -> LiveShortsPipeline:
    """Build the LiveShortsPipeline for this run, honoring state["workspace"]
    when present (workspace is storage_root/live_id/shorts_pipeline) instead
    of silently defaulting to the hardcoded storage/live_capture root. Every
    node must use this instead of instantiating LiveShortsPipeline directly,
    so a non-default storage root (e.g. in tests, or multi-environment runs)
    is honored consistently across the whole graph.
    """
    if not live_id:
        raise PipelineGateError("Live workflow requires a valid live_id")
    workspace = state.get("workspace")
    if workspace:
        storage_root = Path(workspace).parent.parent
        return LiveShortsPipeline(live_id, storage_root=storage_root)
    return LiveShortsPipeline(live_id)


def _make_renderer() -> ShortsRenderer:
    """Factory for the node's ShortsRenderer, overridable in tests via
    monkeypatch.setattr(live_nodes, "_make_renderer", ...) to inject a fake
    ffmpeg runner/probe instead of invoking real binaries.
    """
    return ShortsRenderer()


def _sha256_file(path: Path) -> str:
    """Compute SHA256 hash of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


async def node_capture(state: RunState) -> dict[str, Any]:
    """Capture and fingerprint the source recording.

    Probes the video and stores source metadata (SHA256, dimensions, fps, audio).
    Idempotent: returns existing record if source bytes haven't changed.

    Returns:
        Partial state dict with:
        - source_path: str
        - source_sha256: str
    """
    live_id = state["live_id"]
    source_path = state["source_path"]

    pipeline = _pipeline_for(live_id, state)
    source_doc = pipeline.capture(source_path)

    return {
        "source_path": str(source_doc["path"]),
        "source_sha256": str(source_doc["sha256"]),
    }


def _make_frame_extractor():
    """Factory for the frame extractor, overridable in tests via
    monkeypatch.setattr(live_nodes, "_make_frame_extractor", ...).
    """
    from src.infrastructure.video.ffmpeg_processor import FFMpegProcessor

    return FFMpegProcessor


def _make_transcriber():
    """Factory for the transcription service, overridable in tests."""
    from src.infrastructure.audio.whisper_transcription_service import (
        WhisperTranscriptionService,
    )

    return WhisperTranscriptionService()


def _make_ai_provider() -> AiProvider:
    """Factory for the moment-detection AI provider, overridable in tests.

    Defaults to Gemini (via GeminiMomentProvider, an AiProvider adapter built
    specifically as the fallback moment-detection provider "when no valid
    Anthropic API key is available" -- see its module docstring). Set
    LIVE_GRAPH_AI_PROVIDER=anthropic to use Claude instead once a valid
    anthropic_api_key secret is configured again.
    """
    import os

    from src.infrastructure.secrets import get_secret_provider

    provider_name = os.getenv("LIVE_GRAPH_AI_PROVIDER", "gemini").strip().lower()
    if provider_name in ("anthropic", "claude"):
        from src.infrastructure.ai.claude_vision_provider import ClaudeVisionProvider

        return ClaudeVisionProvider(get_secret_provider())

    from src.infrastructure.ai.gemini_moment_provider import GeminiMomentProvider
    from src.infrastructure.ai.gemini_providers import GeminiVisionProvider

    return GeminiMomentProvider(GeminiVisionProvider(get_secret_provider()))


def _make_frame_runner():
    """Factory for the subprocess runner used to extract real beat frames in
    live_moment_detection.extract_frame_at. Overridable in tests; a default
    parameter bound at import time cannot be monkeypatched via
    `subprocess.run` directly, so this indirection is required.
    """
    import subprocess

    return subprocess.run


async def node_detect_markers(state: RunState) -> dict[str, Any]:
    """Auto-detect candidate markers from real frames, audio and transcript
    when markers.json hasn't already been supplied by a human/analyst.

    Manual authoring always wins: if markers.json already exists in the
    workspace (e.g. written via `live-shorts analyze --markers ...` ahead of
    the graph run), this node is a no-op and leaves it untouched.

    If detection finds zero grounded candidates, markers.json is
    deliberately NOT written (LiveShortsPipeline.analyze() requires at least
    one marker and would otherwise raise) — instead `detected_marker_count`
    is set to 0 so the graph routes straight to recording_brief.

    Returns:
        Partial state dict with:
        - detected_marker_count: int (absent when markers.json was already
          present, i.e. manual markers — routes to evidence as before)
    """
    live_id = state["live_id"]
    source_path = Path(state["source_path"]).resolve()
    pipeline = _pipeline_for(live_id, state)
    markers_path = pipeline.workspace / "markers.json"

    if markers_path.exists():
        return {}

    source_document = pipeline._read_json(pipeline.workspace / "source.json", required=True)
    duration = float(source_document["probe"]["duration_seconds"])

    extractor = _make_frame_extractor()
    frame_dir = pipeline.workspace / "sampling_frames"
    samples, _interval = extractor.extract_frames(
        str(source_path), str(frame_dir), max_frames=20, video_duration=duration
    )
    sampled_frames = [
        GroundedFrame(
            timestamp_seconds=sample.timestamp_seconds,
            path=Path(sample.path),
            sha256=_sha256_file(Path(sample.path)),
        )
        for sample in samples
    ]

    audio_path = pipeline.workspace / "sampling_audio.wav"
    if not audio_path.is_file():
        extractor.extract_audio(str(source_path), str(audio_path))
    runner = _make_frame_runner()
    sampled_frames.extend(
        extract_frame_at(
            source_path, timestamp, frame_dir / f"audio-{timestamp:.3f}.jpg", runner=runner
        )
        for timestamp in audio_transient_times(audio_path)
        if timestamp < duration
        and not any(abs(timestamp - frame.timestamp_seconds) < 0.25 for frame in sampled_frames)
    )
    sampled_frames.sort(key=lambda frame: frame.timestamp_seconds)
    transcript_result = _make_transcriber().transcribe(str(audio_path))

    provider = _make_ai_provider()
    triage = await detect_candidate_markers(
        source_path=source_path,
        frame_output_dir=pipeline.workspace / "detected_frames",
        sampled_frames=sampled_frames,
        transcript=transcript_result.full_text,
        source_duration_seconds=duration,
        ai_provider=provider,
        metadata={},
        runner=_make_frame_runner(),
    )

    markers = await refine_action_markers(
        source_path=source_path,
        frame_output_dir=pipeline.workspace / "action_review_frames",
        triage_markers=triage,
        transcript=transcript_result.full_text,
        source_duration_seconds=duration,
        ai_provider=provider,
        runner=_make_frame_runner(),
    )
    if not markers:
        return {"detected_marker_count": 0}

    pipeline._write_json(
        markers_path,
        {
            "schema_version": pipeline.SCHEMA_VERSION,
            "live_id": live_id,
            "source_sha256": source_document["sha256"],
            "markers": markers,
        },
    )
    return {"detected_marker_count": len(markers)}


async def node_evidence_markers(state: RunState) -> dict[str, Any]:
    """Extract visual evidence frames from markers.

    Generates storyboard and frame evidence for each marker beat.
    Idempotent: checks if output storyboard exists with correct hash.

    Returns:
        Partial state dict with:
        - evidence_storyboard_path: str (relative to workspace)
        - evidence_storyboard_sha256: str
    """
    live_id = state["live_id"]
    source_path = Path(state["source_path"]).resolve()

    pipeline = _pipeline_for(live_id, state)
    markers_doc = pipeline._read_json(pipeline.workspace / "markers.json", required=True)

    evidence = ShortsVisualEvidence()
    result = evidence.evidence_markers(
        source=source_path,
        markers_document=markers_doc,
        workspace=pipeline.workspace,
    )

    storyboard_path = Path(result["storyboard_path"]).resolve()
    return {
        "evidence_storyboard_path": str(storyboard_path),
        "evidence_storyboard_sha256": result["storyboard_sha256"],
    }


async def node_analyze(state: RunState) -> dict[str, Any]:
    """Rank markers and create visual review template.

    Loads markers from the workspace, validates visual beats and rubrics,
    and generates the review template for manual approval.

    Returns:
        Partial state dict with:
        - candidates_sha256: str (from candidates.json)
        - eligible_count: int
        - eligible_candidate_ids: list[str]
    """
    live_id = state["live_id"]

    pipeline = _pipeline_for(live_id, state)
    markers_path = pipeline.workspace / "markers.json"
    if not markers_path.exists():
        raise PipelineGateError("markers.json not found; run evidence step first")

    markers_doc = pipeline._read_json(markers_path, required=True)
    pipeline.analyze(markers_doc)

    candidates_doc = pipeline._read_json(pipeline.workspace / "candidates.json", required=True)
    candidates = candidates_doc.get("candidates", [])
    media_game = str(state.get("game", "")).strip()
    if media_game:
        for candidate in candidates:
            candidate["game"] = media_game
        pipeline._write_json(pipeline.workspace / "candidates.json", candidates_doc)
    eligible = [c for c in candidates if c.get("eligible")]

    candidates_sha = _sha256_file(pipeline.workspace / "candidates.json")

    return {
        "candidates_sha256": candidates_sha,
        "eligible_count": len(eligible),
        "eligible_candidate_ids": [c["candidate_id"] for c in eligible],
    }


async def node_review(state: RunState) -> dict[str, Any]:
    """Audit machine-checkable media evidence, then require human decisions.

    This is a human-in-the-loop gate: a person runs
    `live-shorts review LIVE_ID --decisions <file>` (which persists
    review_decisions.json via LiveShortsPipeline.record_visual_review)
    before the graph may continue. This node only ever reads that real
    artifact back; it never fabricates or waives a review. If no decisions
    file exists yet for this live, it populates state["blockers"] instead
    of silently letting an un-reviewed candidate proceed as though a human
    had reviewed it.

    Returns:
        Partial state dict with:
        - reviewed_candidate_ids: list[str] (candidate_ids with a recorded
          decision), only set when a decisions file was found
        - review_decisions_sha256: str (hash of review_decisions.json),
          only set when a decisions file was found
        - blockers: list[str] (non-empty only when the decisions file is
          missing)
    """
    live_id = state["live_id"]
    pipeline = _pipeline_for(live_id, state)
    source = pipeline._read_json(pipeline.workspace / "source.json", required=True)
    candidates_doc = (
        pipeline._read_json(pipeline.workspace / "candidates.json", required=False) or {}
    )
    machine_results = []
    blockers = []
    source_path = Path(str(source.get("path", ""))).expanduser().resolve()
    if not source_path.is_file() or _sha256_file(source_path) != source.get("sha256"):
        blockers.append(f"AUTOMATED_SOURCE_EVIDENCE_INVALID:{live_id}")
    for candidate in candidates_doc.get("candidates", []):
        candidate_id = str(candidate.get("candidate_id", ""))
        duration = float(source.get("probe", {}).get("duration_seconds", 0))
        timestamps_ok = 0 <= float(candidate.get("start", -1)) < float(
            candidate.get("end", -1)
        ) <= duration and all(
            float(beat.get("timestamp", -1)) >= float(candidate["start"])
            and float(beat.get("timestamp", duration + 1)) <= float(candidate["end"])
            for beat in candidate.get("visual_beats", [])
        )
        frame_checks = []
        for index, beat in enumerate(candidate.get("visual_beats", [])):
            stored_frame = Path(str(beat.get("frame_path", ""))).expanduser()
            timestamp = float(beat.get("timestamp", -1))
            stored_frame_ok = (
                stored_frame.is_file()
                and _sha256_file(stored_frame) == beat.get("frame_sha256")
                and beat.get("source_sha256") == source.get("sha256")
            )
            extracted_frame_ok = False
            if stored_frame_ok and 0 <= timestamp <= duration and source_path.is_file():
                check_path = (
                    pipeline.workspace
                    / "automated_review_frames"
                    / f"{candidate_id}-{index:02d}.jpg"
                )
                try:
                    extracted = extract_frame_at(source_path, timestamp, check_path)
                    extracted_frame_ok = extracted.sha256 == beat.get("frame_sha256")
                except Exception:  # surfaced as a failed evidence gate
                    extracted_frame_ok = False
            frame_checks.append(stored_frame_ok and extracted_frame_ok)
        frames_ok = bool(frame_checks) and all(frame_checks)
        passed = bool(source_path.is_file()) and timestamps_ok and frames_ok
        machine_results.append(
            {
                "candidate_id": candidate_id,
                "source_sha256": source.get("sha256"),
                "candidate_interval_seconds": {
                    "start": candidate.get("start"),
                    "end": candidate.get("end"),
                },
                "visual_beats": [
                    {
                        "type": beat.get("type"),
                        "timestamp_seconds": beat.get("timestamp"),
                        "frame_path": beat.get("frame_path"),
                        "frame_sha256": beat.get("frame_sha256"),
                        "source_sha256": beat.get("source_sha256"),
                    }
                    for beat in candidate.get("visual_beats", [])
                ],
                "source_hash_verified": bool(source_path.is_file())
                and _sha256_file(source_path) == source.get("sha256"),
                "timestamps_within_source_and_candidate": timestamps_ok,
                "source_frames_reextracted_at_timestamps": frames_ok,
                "uncertainty": {
                    "semantic_event_and_payoff": "REQUIRES_HUMAN_REVIEW",
                    "audio_clarity_and_context": "REQUIRES_HUMAN_REVIEW",
                    "timestamp_precision": "SECONDS_FROM_SOURCE; frame identity verified by SHA-256",
                    "machine_evidence_limitations": [
                        "Frame hashes establish file identity, not interpretation.",
                        "Automated checks do not establish that the event is understandable or valuable.",
                    ],
                },
                "render_qc": "PENDING_RENDER"
                if not (pipeline.workspace / "renders" / f"{candidate_id}.mp4").is_file()
                else "REQUIRES_RENDER_AUDIT",
                "passed": passed,
            }
        )
        if not passed:
            blockers.append(f"AUTOMATED_MEDIA_EVIDENCE_FAILED:{candidate_id}")
    pipeline._write_json(
        pipeline.workspace / "automated_media_review.json",
        {
            "schema_version": 1,
            "live_id": live_id,
            "review_type": "machine_verification_only",
            "human_review_performed": False,
            "remote_writes": 0,
            "candidates": machine_results,
        },
    )
    decisions_path = pipeline.workspace / "review_decisions.json"

    if not decisions_path.exists():
        return {
            "automated_review_path": str(
                (pipeline.workspace / "automated_media_review.json").resolve()
            ),
            "blockers": blockers
            + [
                f"REVIEW_DECISIONS_MISSING:{live_id}: run `live-shorts review "
                f"{live_id} --decisions <file>` before continuing; the graph "
                "never treats an un-reviewed candidate as reviewed."
            ],
        }

    decisions_doc = pipeline._read_json(decisions_path, required=True)
    if decisions_doc.get("live_id") not in (None, live_id):
        return {
            "automated_review_path": str(
                (pipeline.workspace / "automated_media_review.json").resolve()
            ),
            "blockers": blockers + [f"REVIEW_DECISIONS_LIVE_ID_MISMATCH:{live_id}"],
        }
    reviews = decisions_doc.get("reviews", [])
    reviewed_ids = [str(item["candidate_id"]) for item in reviews if item.get("candidate_id")]

    return {
        "automated_review_path": str(
            (pipeline.workspace / "automated_media_review.json").resolve()
        ),
        "review_decisions_sha256": _sha256_file(decisions_path),
        "reviewed_candidate_ids": reviewed_ids,
        "blockers": blockers,
    }


def _real_render_qc_record(
    *,
    candidate: dict[str, Any],
    review: dict[str, Any],
    probe: dict[str, Any],
    source_probe: dict[str, Any],
    output_path: Path,
    source_sha256: str,
) -> dict[str, Any]:
    """Build a render QC record from REAL measured values (mirrors the CLI's
    render_command checks in live_shorts_commands.py). Raises ValueError on
    any measurement that fails a hard quality gate; callers must treat that
    as a blocker, never as a passing record.
    """
    width = int(probe["width"])
    height = int(probe["height"])
    source_short_edge = min(int(source_probe["width"]), int(source_probe["height"]))
    output_short_edge = min(width, height)
    if width <= 0 or height <= width or abs((width / height) - (9 / 16)) > 0.01:
        raise ValueError(f"rendered dimensions are not portrait 9:16: {width}x{height}")
    if output_short_edge < 720:
        raise ValueError("rendered Short is below the 720px minimum")
    if output_short_edge > source_short_edge:
        raise ValueError(
            f"render would falsely upscale: source {source_short_edge}px, output {output_short_edge}px"
        )
    if probe.get("has_audio") is not True:
        raise ValueError("rendered Short has no audio")
    output_fps = float(probe["fps"])
    source_fps = float(source_probe.get("fps", output_fps))
    expected_fps = min(source_fps, 60.0)
    fps_tolerance = max(0.5, expected_fps * 0.01)
    if output_fps <= 0 or abs(output_fps - expected_fps) > fps_tolerance:
        raise ValueError("rendered FPS does not preserve the native cadence")
    output_duration = float(probe["duration_seconds"])
    expected_duration = float(candidate["end"]) - float(candidate["start"])
    if output_duration <= 0 or abs(output_duration - expected_duration) > 1.0:
        raise ValueError("rendered duration does not match the selected marker")

    first_frame_verified = review.get("first_frame_hook_verified") is True
    critical_hud_clear = review.get("critical_hud_clear") is True
    native_audio_clear = review.get("native_audio_clear") is True
    gameplay_height = round(width * int(source_probe["height"]) / int(source_probe["width"]))
    gameplay_height -= gameplay_height % 2

    return {
        "candidate_id": candidate["candidate_id"],
        "passed": first_frame_verified and critical_hud_clear and native_audio_clear,
        "upscaled": False,
        "layout_mode": "honest_graphic",
        "no_crop": True,
        "retained_fov_percent": 100.0,
        "gameplay_rect": {
            "x": 0,
            "y": (height - gameplay_height) // 2,
            "width": width,
            "height": gameplay_height,
        },
        "source_sha256": source_sha256,
        "candidate_interval_seconds": {
            "start": candidate.get("start"),
            "end": candidate.get("end"),
        },
        "output_path": str(output_path),
        "render_sha256": _sha256_file(output_path),
        "width": width,
        "height": height,
        "duration_seconds": output_duration,
        "fps": output_fps,
        "has_audio": True,
        "first_frame_hook_verified": first_frame_verified,
        "critical_hud_clear": critical_hud_clear,
        "native_audio_clear": native_audio_clear,
        "comparison_frames": [],
        "probe": dict(probe),
    }


async def node_render(state: RunState) -> dict[str, Any]:
    """Render approved candidates to vertical 1080x1920 format for real.

    Renders each approved, eligible candidate with real ffmpeg (no remote
    write; this stays entirely local). Quality gates (dimensions, fps,
    audio, no upscale) are checked against the REAL measured probe of the
    rendered file, matching live_shorts_commands.py's render_command
    --execute path. Results are written to render_qc.generated.json so
    node_finalize loads real QC instead of any node fabricating it.
    Idempotent on output path + hash.

    Returns:
        Partial state dict with:
        - rendered_candidate_ids: list[str]
        - blockers: list[str] (render/QC failures, never silently dropped)
    """
    live_id = state["live_id"]
    source_path = Path(state["source_path"]).resolve()

    pipeline = _pipeline_for(live_id, state)
    candidates_doc = pipeline._read_json(pipeline.workspace / "candidates.json", required=True)
    candidates = {c["candidate_id"]: c for c in candidates_doc.get("candidates", [])}

    # Load real human review decisions from review_decisions.json
    decisions_path = pipeline.workspace / "review_decisions.json"
    if not decisions_path.exists():
        return {
            "blockers": [
                f"REVIEW_DECISIONS_MISSING:{live_id}: run `live-shorts review "
                f"{live_id} --decisions <file>` before rendering; real review "
                "decisions must be recorded."
            ]
        }

    decisions_doc = pipeline._read_json(decisions_path, required=True)
    if decisions_doc.get("live_id") not in (None, live_id):
        return {"blockers": [f"REVIEW_DECISIONS_LIVE_ID_MISMATCH:{live_id}"]}
    decisions_by_id = {
        review["candidate_id"]: review
        for review in decisions_doc.get("reviews", [])
        if review.get("candidate_id")
    }

    source_document = pipeline._read_json(pipeline.workspace / "source.json", required=True)
    source_probe = source_document.get("probe", {})
    source_sha256 = str(source_document.get("sha256", ""))

    render_qc_path = pipeline.workspace / "render_qc.generated.json"
    existing_qc_doc = pipeline._read_json(render_qc_path, required=False) or {}
    render_qc_by_id = {item["candidate_id"]: item for item in existing_qc_doc.get("render_qc", [])}

    renderer = _make_renderer()
    rendered_ids = []
    blockers: list[str] = []

    for candidate_id, candidate in candidates.items():
        if not candidate.get("eligible"):
            continue
        # Use real review from review_decisions.json, not the placeholder
        review = decisions_by_id.get(candidate_id, {})
        if not (review.get("approved") is True and review.get("visual_reviewed") is True):
            continue

        output_dir = pipeline.workspace / "renders"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{candidate_id}.mp4"

        # Idempotency: if the output and its QC record already exist, skip
        # re-rendering (and re-measuring) this candidate.
        prior_qc = render_qc_by_id.get(candidate_id, {})
        if (
            output_path.is_file()
            and candidate_id in render_qc_by_id
            and prior_qc.get("render_sha256") == _sha256_file(output_path)
            and prior_qc.get("source_sha256") == source_sha256
            and prior_qc.get("candidate_interval_seconds")
            == {
                "start": candidate.get("start"),
                "end": candidate.get("end"),
            }
        ):
            rendered_ids.append(candidate_id)
            continue

        try:
            result = renderer.render(
                source_path,
                output_path,
                start_seconds=float(candidate["start"]),
                end_seconds=float(candidate["end"]),
                dry_run=False,
                layout_mode="honest_graphic",
            )
            probe = result.probe
            if not isinstance(probe, dict):
                raise ValueError("renderer did not return probe data")
            render_qc_by_id[candidate_id] = _real_render_qc_record(
                candidate=candidate,
                review=review,
                probe=probe,
                source_probe=source_probe,
                output_path=output_path,
                source_sha256=source_sha256,
            )
            rendered_ids.append(candidate_id)
        except Exception as exc:  # noqa: BLE001 - surfaced as a blocker, not swallowed
            blockers.append(f"RENDER_FAILED:{candidate_id}:{exc}")
            # Never leave a half-rendered or unmeasured file claiming success.
            output_path.unlink(missing_ok=True)
            render_qc_by_id.pop(candidate_id, None)

    pipeline._write_json(
        render_qc_path,
        {
            "schema_version": 2,
            "live_id": live_id,
            "render_qc": list(render_qc_by_id.values()),
            "remote_writes": 0,
        },
    )

    return {"rendered_candidate_ids": rendered_ids, "blockers": blockers}


async def node_audit_render(state: RunState) -> dict[str, Any]:
    """Create comparison frames and verify render quality.

    Generates hook/climax/payoff comparison frames between source and render,
    and binds perceptual attestations from the review.

    Returns:
        Partial state dict with:
        - audited_candidate_ids: list[str]
    """
    live_id = state["live_id"]
    source_path = Path(state["source_path"]).resolve()

    pipeline = _pipeline_for(live_id, state)
    candidates_doc = pipeline._read_json(pipeline.workspace / "candidates.json", required=True)
    candidates = {c["candidate_id"]: c for c in candidates_doc.get("candidates", [])}

    # Decisions must come from the persisted human-review artifact.  The
    # review template contains candidate facts, but its embedded decision
    # field is only a placeholder and must never authorize an audit.
    decisions_path = pipeline.workspace / "review_decisions.json"
    if not decisions_path.exists():
        return {
            "audited_candidate_ids": [],
            "blockers": [
                f"REVIEW_DECISIONS_MISSING:{live_id}: run `live-shorts review "
                f"{live_id} --decisions <file>` before auditing; real review "
                "decisions must be recorded."
            ],
        }
    decisions_doc = pipeline._read_json(decisions_path, required=True)
    if decisions_doc.get("live_id") not in (None, live_id):
        return {
            "audited_candidate_ids": [],
            "blockers": [f"REVIEW_DECISIONS_LIVE_ID_MISMATCH:{live_id}"],
        }
    decisions_by_id = {
        item["candidate_id"]: item
        for item in decisions_doc.get("reviews", [])
        if item.get("candidate_id")
    }

    evidence = ShortsVisualEvidence()
    audited_ids = []
    blockers: list[str] = []
    audit_errors: list[dict[str, str]] = []
    generated_qc_path = pipeline.workspace / "render_qc.generated.json"
    audited_path = pipeline.workspace / "render_qc.audited.v2.json"
    generated_doc = pipeline._read_json(generated_qc_path, required=False) or {}
    prior_audit_doc = pipeline._read_json(audited_path, required=False) or {}
    source_doc = pipeline._read_json(pipeline.workspace / "source.json", required=True)
    qc_by_id = {
        item["candidate_id"]: item
        for item in generated_doc.get("render_qc", [])
        if item.get("candidate_id")
    }
    qc_by_id.update(
        {
            item["candidate_id"]: item
            for item in prior_audit_doc.get("render_qc", [])
            if item.get("candidate_id")
        }
    )

    for candidate_id, candidate in candidates.items():
        if not candidate.get("eligible"):
            continue
        review = decisions_by_id.get(candidate_id, {})
        if not (review.get("approved") is True and review.get("visual_reviewed") is True):
            continue

        render_path = pipeline.workspace / "renders" / f"{candidate_id}.mp4"
        if not render_path.exists():
            reason = "render file is missing"
            blockers.append(f"AUDIT_RENDER_MISSING:{candidate_id}")
            audit_errors.append(
                {"candidate_id": candidate_id, "status": "FAILED", "reason": reason}
            )
            continue

        output_dir = pipeline.workspace / "render_comparisons" / candidate_id
        output_dir.mkdir(parents=True, exist_ok=True)
        qc = qc_by_id.get(candidate_id)

        try:
            if qc is None:
                raise ValueError("measured render QC is missing")
            if qc.get("render_sha256") != _sha256_file(render_path):
                raise ValueError("render hash does not match measured QC")
            if qc.get("source_sha256") != source_doc.get("sha256"):
                raise ValueError("render QC refers to a different source hash")
            if qc.get("candidate_interval_seconds") != {
                "start": candidate.get("start"),
                "end": candidate.get("end"),
            }:
                raise ValueError("render QC refers to a different candidate interval")
            comparisons = evidence.compare_candidate(
                source=source_path,
                render=render_path,
                candidate=candidate,
                output_dir=output_dir,
            )
            hook_frames = next(item for item in comparisons if item["type"] == "hook")
            # These are human attestations captured in review_decisions.json.
            # Frame extraction/comparison alone cannot certify hook meaning,
            # HUD readability, or native audio clarity.
            required_review_checks = (
                "first_frame_hook_verified",
                "critical_hud_clear",
                "native_audio_clear",
            )
            missing_checks = [
                field for field in required_review_checks if not isinstance(review.get(field), bool)
            ]
            if missing_checks:
                raise ValueError(
                    "human review attestations are missing: " + ", ".join(missing_checks)
                )
            sharpness = measure_sharpness(
                hook_frames["source_frame_path"], hook_frames["render_frame_path"]
            )
            audio = measure_audio(render_path)
            overlay_applied = False
            hud_clear = review["critical_hud_clear"] is True
            text_clear = (
                review.get("text_clear_of_critical_action") is True if overlay_applied else True
            )
            structural_ok = (
                qc.get("upscaled") is False
                and qc.get("no_crop") is True
                and qc.get("has_audio") is True
                and qc.get("layout_mode") == "honest_graphic"
            )
            qc_by_id[candidate_id] = {
                **qc,
                "apparent_zoom_absent": qc.get("no_crop") is True,
                "first_frame_hook_verified": review["first_frame_hook_verified"],
                "critical_hud_clear": hud_clear,
                "text_clear_of_critical_action": text_clear,
                "native_audio_clear": review["native_audio_clear"] is True and audio.acceptable,
                "sharpness_acceptable": sharpness.acceptable,
                "passed": bool(
                    structural_ok
                    and review["first_frame_hook_verified"] is True
                    and hud_clear
                    and text_clear
                    and review["native_audio_clear"] is True
                    and sharpness.acceptable
                    and audio.acceptable
                ),
                "comparison_frames": comparisons,
                "overlay_text_applied": overlay_applied,
                "sharpness_measurement": sharpness.as_dict(),
                "audio_measurement": audio.as_dict(),
            }
            audited_ids.append(candidate_id)
        except Exception as exc:  # noqa: BLE001 - surfaced as a blocker, not swallowed
            blockers.append(f"AUDIT_COMPARISON_FAILED:{candidate_id}:{exc}")
            audit_errors.append(
                {
                    "candidate_id": candidate_id,
                    "status": "FAILED",
                    "reason": str(exc),
                }
            )

    pipeline._write_json(
        audited_path,
        {
            "schema_version": 2,
            "live_id": live_id,
            "review_decisions_sha256": _sha256_file(decisions_path),
            "render_qc": list(qc_by_id.values()),
            "audit_errors": audit_errors,
            "remote_writes": 0,
        },
    )

    return {"audited_candidate_ids": audited_ids, "blockers": blockers}


def _load_json_from_path(path: Path) -> dict[str, Any] | None:
    """Load JSON from a file path, returning None if not found or on parse error.

    Args:
        path: Path to JSON file

    Returns:
        Parsed JSON dict, or None if file doesn't exist

    Raises:
        ValueError: If file exists but cannot be parsed as JSON
    """
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            document = json.load(f)
        if not isinstance(document, dict):
            raise ValueError(f"Expected a JSON object in {path}")
        return document
    except (json.JSONDecodeError, OSError) as e:
        raise ValueError(f"Failed to load JSON from {path}: {e}") from e


async def node_finalize(state: RunState) -> dict[str, Any]:
    """Build the final READY_FOR_REVIEW report with all gates applied.

    Validates metadata, render QC, music licenses, and emits the immutable
    ready_for_review.json package. This is the last local step; upload is
    external.

    Equivalence with CLI: This node must call build_ready_for_review() with
    the same arguments as src/interfaces/cli/live_shorts_commands.py:finalize_command().
    Both paths load research_evidence and music_license_manifest from workspace
    (or provided paths in state), ensuring feature parity.

    Returns:
        Partial state dict with:
        - ready_for_review_path: str
        - payload_sha256: str
    """
    live_id = state["live_id"]
    pipeline = _pipeline_for(live_id, state)

    # Load real human review decisions from review_decisions.json
    decisions_path = pipeline.workspace / "review_decisions.json"
    if not decisions_path.exists():
        return {
            "blockers": [
                f"REVIEW_DECISIONS_MISSING:{live_id}: run `live-shorts review "
                f"{live_id} --decisions <file>` before finalizing; real review "
                "decisions must be recorded."
            ]
        }

    decisions_doc = pipeline._read_json(decisions_path, required=True)
    if decisions_doc.get("live_id") not in (None, live_id):
        return {"blockers": [f"REVIEW_DECISIONS_LIVE_ID_MISMATCH:{live_id}"]}
    decisions_by_id = {
        review["candidate_id"]: review
        for review in decisions_doc.get("reviews", [])
        if review.get("candidate_id")
    }

    # reviews list comes directly from review_decisions.json, which already has
    # the right shape for build_ready_for_review
    reviews = decisions_doc.get("reviews", [])

    # Metadata is derived from the real observed facts on each candidate.
    # A human reviewer may supply a
    # full override (title/description/cta/related_video_id/tags) via
    # the metadata_override in review_decisions.json; fields this node cannot
    # independently derive from real evidence (related_video_id, tags) are
    # left absent rather than invented, so the existing fail-closed gate in
    # build_ready_for_review correctly rejects an incomplete candidate
    # instead of this node fabricating a value.
    research_evidence_doc = pipeline._read_json(
        pipeline.workspace / "research_evidence.json", required=False
    )
    research_ids = _research_evidence_ids(research_evidence_doc or {})

    # Load review_template for factual candidate data (not for review decisions)
    review_template = pipeline._read_json(
        pipeline.workspace / "review_template.json", required=True
    )

    metadata = []
    for candidate in review_template.get("candidates", []):
        candidate_id = candidate["candidate_id"]
        # Only build metadata for candidates that have a real review in review_decisions.json
        real_review = decisions_by_id.get(candidate_id)
        if not real_review:
            continue
        override = real_review.get("metadata_override", {}) or {}

        factual_summary = str(candidate.get("factual_summary", ""))
        game = candidate.get("game") or state.get("game")
        cta = str(override.get("cta", candidate.get("cta_suggestion", "")))
        description = override.get("description")
        if not description:
            description = f"{factual_summary}\n\n{cta}" if cta else factual_summary
        title = override.get("title") or factual_summary[:100]

        metadata_entry: dict[str, Any] = {
            "candidate_id": candidate_id,
            "game": game,
            "title": title,
            "description": description,
            "cta": cta,
            "layout_mode": "honest_graphic",
            "hook_text": None,
            "music": {"mode": "none"},
            "seo": {
                "primary_keyword": candidate.get("event_type", ""),
                "evidence_ids": sorted(research_ids),
                "metric_claims": [],
            },
            "metadata_factual": True,
            "factual_evidence_ids": [candidate.get("marker_evidence_id", "")],
            "packaging_promise_evidence_ids": [
                beat["evidence_id"]
                for beat in candidate.get("visual_beats", [])
                if beat.get("type") in {"climax", "payoff"} and beat.get("evidence_id")
            ],
        }
        if "related_video_id" in override:
            metadata_entry["related_video_id"] = override["related_video_id"]
        if "tags" in override:
            metadata_entry["tags"] = override["tags"]
        metadata.append(metadata_entry)

    # Render QC records must come from the completed audit artifact (actual
    # ffmpeg probe + measurements + human-verified review
    # flags). Never fabricated here — a candidate with no real QC record is
    # left out and will fail the gate in build_ready_for_review() below
    # ("Render QC is missing for ..."), consistent with the plan's rule that
    # missing evidence must never be silently treated as a passing score.
    render_qc_path = pipeline.workspace / "render_qc.audited.v2.json"
    if not render_qc_path.exists():
        return {
            "blockers": [f"RENDER_AUDIT_MISSING:{live_id}: audit approved renders before finalize."]
        }
    render_qc_doc = pipeline._read_json(render_qc_path, required=True)
    if render_qc_doc.get("review_decisions_sha256") != _sha256_file(decisions_path):
        return {
            "blockers": [f"RENDER_AUDIT_STALE:{live_id}: review decisions changed after audit."]
        }
    render_qc = list(render_qc_doc.get("render_qc", []))

    # Load optional research evidence and music license manifest from state or workspace.
    # State rule: state carries only paths, never content. Node loads the content.
    research_evidence = None
    music_license_manifest = None

    # Explicit paths take precedence; otherwise load the canonical workspace
    # artifacts produced by the graph/CLI pipeline when present.
    research_evidence_path = Path(
        state.get("research_evidence_path") or pipeline.workspace / "research_evidence.json"
    )
    research_evidence = _load_json_from_path(research_evidence_path)

    music_licenses_path = Path(
        state.get("music_licenses_path") or pipeline.workspace / "music_license_manifest.json"
    )
    music_license_manifest = _load_json_from_path(music_licenses_path)

    report = pipeline.build_ready_for_review(
        reviews=reviews,
        metadata=metadata,
        render_qc=render_qc,
        research_evidence=research_evidence,
        music_license_manifest=music_license_manifest,
    )

    report_path = pipeline.workspace / "ready_for_review.json"
    return {
        "ready_for_review_path": str(report_path),
        "payload_sha256": report.get("payload_sha256", ""),
    }


async def node_recording_brief(state: RunState) -> dict[str, Any]:
    """Generate a PS5 recording brief when no eligible candidate passes.

    This is the alternative path when eligible_count == 0. Produces a
    15-30s recording plan with specific shots and checklist.

    Returns:
        Partial state dict with:
        - recording_brief_path: str
    """
    live_id = state["live_id"]

    pipeline = _pipeline_for(live_id, state)
    pipeline.build_recording_brief(game=state.get("game"))

    brief_path = pipeline.workspace / "recording_brief.json"
    return {
        "recording_brief_path": str(brief_path),
    }
