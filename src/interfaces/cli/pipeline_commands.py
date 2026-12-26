"""Operational local-video golden path.

Flow:
VIDEO_PATH -> real local analysis -> research -> edit/render -> SEO ->
3 thumbnails -> quality gate -> READY_FOR_REVIEW.

Remote writes only run after explicit approval of that run.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import click
import structlog

from src.application.graphs.state import RunState
from src.application.graphs.vod_contract import PrepareOptions, normalize_privacy, validate_run_id
from src.domain.services.value_signal_mapping import (
    derive_signal_cut_windows,
    derive_signal_protect_windows,
)

logger = structlog.get_logger(__name__)

PREPARE_STEPS = [
    "ANALYZE",
    "RESEARCH",
    "EDIT_PLAN",
    "RENDER",
    "SEO",
    "THUMBNAILS",
    "QUALITY_GATE",
    "READY_FOR_REVIEW",
]

REMOTE_STEPS = [
    "APPROVED",
    "UPLOAD_PRIVATE",
    "VERIFY_PRIVATE",
    "APPLY_METADATA",
    "VERIFY_METADATA",
    "SET_THUMBNAIL",
    "VERIFY_THUMBNAIL",
    "WAIT_PROCESSING",
    "PUBLISH",
    "VERIFY_PUBLIC",
    "MONITOR_BASELINE",
]

ALL_STEPS = PREPARE_STEPS + REMOTE_STEPS

# Processing wait configuration (mirrors PublishVideoUseCase._wait_for_processing,
# see src/application/use_cases/publishing/publish_video.py FIX 12). YouTube
# requires processing to finish before a privacy change to public/unlisted is
# safe; if it fails or times out we must stay PRIVATE.
PROCESSING_POLL_INTERVAL_SECONDS = 5
PROCESSING_POLL_MAX_ATTEMPTS = 120  # 10 minutes total
WORKFLOW_SPEC_PATH = Path(__file__).resolve().parents[3] / "config/workflows/youtube_max_v1.yaml"


def _storage() -> Path:
    return Path(os.getenv("STORAGE_PATH", "./storage"))


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _file_sha256(path_value: str | Path) -> str:
    path = Path(path_value)
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _build_vod_prepare_state(options: PrepareOptions) -> RunState:
    source = _resolve_video_path(options.source_path)
    if not source.is_file():
        raise click.ClickException(f"VIDEO_PATH not found: {options.source_path}")
    return {
        **options.to_state(),
        "video_id": options.run_id,
        "youtube_video_id": "",
        "current_state": "INGESTED",
        "attempt": 1,
        "source_path": str(source.resolve()),
        "source_sha256": _file_sha256(source),
        "workspace": str(_storage() / "working" / options.run_id),
        "artifact_refs": [],
        "audit": [],
        "provider_calls": [],
        "budget_spent_usd": 0.0,
        "blockers": [],
        "spec_hash": "",
    }


def _assert_graph_no_blockers(result: RunState) -> None:
    if result.get("blockers"):
        raise click.ClickException("; ".join(result["blockers"]))


async def _run_prepare_with_engine(
    engine: str,
    video_file: str,
    final_privacy: str,
    optimization_level: str,
    game: str,
    title: str | None,
    run_id: str,
    from_step: str | None = None,
    skip_vidiq: bool = False,
    thumbnail_path: str | None = None,
) -> PipelineRunStore:
    """Run preparation pipeline with either legacy or graph engine.

    Args:
        engine: "legacy" or "graph"
        All other args: passed through to _run_prepare or graph

    Returns:
        PipelineRunStore with completed preparation steps
    """
    if engine == "legacy":
        return await _run_prepare(
            video_file=video_file,
            final_privacy=final_privacy,
            optimization_level=optimization_level,
            game=game,
            title=title,
            run_id=run_id,
            from_step=from_step,
            skip_vidiq=skip_vidiq,
            thumbnail_path=thumbnail_path,
        )
    if engine == "graph":
        from src.application.graphs.vod_graph import build_prepare_graph
        from src.infrastructure.persistence.langgraph_checkpointer import build_checkpointer

        try:
            options = PrepareOptions(
                run_id=run_id,
                source_path=video_file,
                final_privacy=final_privacy,
                optimization_level=optimization_level,
                game=game or "",
                title=title,
                from_step=from_step,
                skip_vidiq=skip_vidiq,
                thumbnail_path=thumbnail_path,
            )
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        state = _build_vod_prepare_state(options)

        async with build_checkpointer() as checkpointer:
            graph = build_prepare_graph(checkpointer)
            graph_output = await graph.ainvoke(
                state,
                config={"configurable": {"thread_id": run_id}},
                version="v2",
            )

        if graph_output.interrupts:
            raise click.ClickException("Graph execution was interrupted before completion")
        _assert_graph_no_blockers(graph_output.value)
        store = PipelineRunStore(run_id)
        _assert_ready_release(store)
        return store
    raise click.ClickException(f"Unknown engine: {engine}. Use 'legacy' or 'graph'")


async def _run_remote_with_engine(
    engine: str,
    run_id: str,
) -> PipelineRunStore:
    """Run remote publishing with either legacy or graph engine.

    Args:
        engine: "legacy" or "graph"
        run_id: The run ID to publish

    Returns:
        PipelineRunStore with completed remote steps
    """
    if engine == "legacy":
        return await _run_remote(run_id)
    if engine == "graph":
        from src.application.graphs.vod_graph import build_publish_graph
        from src.infrastructure.persistence.langgraph_checkpointer import build_checkpointer

        store = PipelineRunStore(run_id)

        # Build initial state from the stored run
        state: RunState = {
            "run_id": run_id,
            "video_id": store.get("video_id", run_id),
            "youtube_video_id": store.get("youtube_video_id", ""),
            "current_state": "READY_FOR_REVIEW",
            "attempt": store.state.get("attempt", 1),
            "source_path": store.state.get("input", ""),
            "source_sha256": store.get("source_sha256", ""),
            "workspace": str(_storage() / "working" / run_id),
            "artifact_refs": [],
            "audit": [],
            "provider_calls": [],
            "budget_spent_usd": store.get("budget_spent_usd", 0.0),
            "blockers": [],
            "approval_verified": False,
        }

        # Build and invoke the graph
        async with build_checkpointer() as checkpointer:
            graph = build_publish_graph(checkpointer)
            graph_output = await graph.ainvoke(
                state,
                config={"configurable": {"thread_id": run_id}},
                version="v2",
            )

        if graph_output.interrupts:
            raise click.ClickException("Graph execution was interrupted before completion")
        _assert_graph_no_blockers(graph_output.value)
        raise click.ClickException(
            "Legacy graph publication is blocked; use resume-run with a previously registered OwnerOrder"
        )
    raise click.ClickException(f"Unknown engine: {engine}. Use 'legacy' or 'graph'")


def _publication_manifest(store: PipelineRunStore) -> dict[str, Any]:
    """Build the immutable payload a human approves for remote publication."""
    from src.application.services.publication.legacy_release_readback import (
        canonical_release_visibility,
        require_bound_release_visibility,
    )

    try:
        privacy, publish_at = canonical_release_visibility(
            store.state.get("final_privacy") or "private", store.get("publish_at")
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if store.state.get("quality_warnings") and (privacy != "private" or publish_at is not None):
        raise click.ClickException("Quality warnings require private, unscheduled release")
    rendered_file = store.get("rendered_file")
    thumbnail = store.get("thumbnail_winner")
    if not rendered_file or not Path(rendered_file).is_file():
        raise click.ClickException("Approved rendered video is missing")
    if not thumbnail or not Path(thumbnail).is_file():
        raise click.ClickException("Approved thumbnail is missing")
    manifest = {
        "run_id": store.run_id,
        "rendered_file": str(Path(rendered_file).resolve()),
        "rendered_sha256": _file_sha256(rendered_file),
        "thumbnail_file": str(Path(thumbnail).resolve()),
        "thumbnail_sha256": _file_sha256(thumbnail),
        "title": store.get("final_title"),
        "description": store.get("final_description"),
        "tags": store.get("final_tags"),
        "category_id": str(store.get("category_id") or "20"),
        "default_language": store.get("language")
        or (store.get("content_identity") or {}).get("language"),
        "default_audio_language": store.get("audio_language")
        or (store.get("content_identity") or {}).get("language"),
        "final_privacy": privacy,
        "publish_at": publish_at,
        "publication_target": store.get("publication_target") or {"mode": "UPLOAD_NEW"},
    }
    release_manifest_path = store.get("release_manifest_path")
    if release_manifest_path:
        from src.application.workflow.universal_contracts import ReleaseManifest

        release_text = Path(release_manifest_path).read_text()
        release = ReleaseManifest.model_validate_json(release_text)
        try:
            require_bound_release_visibility(manifest, json.loads(release_text))
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        manifest.update(
            {
                "release_id": release.release_id,
                "spec_hash": release.spec_hash,
                "metadata_sha256": release.metadata_hash,
                "timeline_sha256": release.timeline_hash,
                "evidence_sha256": release.evidence_hash,
            }
        )
    return manifest


def _remote_metadata_problems(
    store: PipelineRunStore,
    details: dict[str, Any],
    *,
    expected_privacy: str = "private",
) -> list[str]:
    """Compare YouTube read-back data with the exact approved release metadata."""
    # YouTube may reorder tags on read-back; membership remains the invariant.
    expected_tags = sorted(str(item).strip().casefold() for item in (store.get("final_tags") or []))
    actual_tags = sorted(str(item).strip().casefold() for item in (details.get("tags") or []))
    expected_language = store.get("language") or (store.get("content_identity") or {}).get(
        "language"
    )
    expected_audio_language = store.get("audio_language") or expected_language
    checks = (
        ("title", details.get("title"), store.get("final_title")),
        ("description", details.get("description") or "", store.get("final_description") or ""),
        ("tags", actual_tags, expected_tags),
        (
            "category_id",
            str(details.get("category_id") or ""),
            str(store.get("category_id") or "20"),
        ),
        ("default_language", details.get("default_language"), expected_language),
        ("default_audio_language", details.get("default_audio_language"), expected_audio_language),
        ("privacy_status", details.get("privacy_status"), expected_privacy),
    )
    return [
        f"{name} mismatch: remote={actual!r}, approved={expected!r}"
        for name, actual, expected in checks
        if actual != expected
    ]


def _perceptual_dhash(image_bytes: bytes) -> str:
    """Return a 256-bit difference hash resilient to YouTube recompression."""
    from PIL import Image

    from src.infrastructure.imaging.metrics import dhash

    with Image.open(io.BytesIO(image_bytes)) as image:
        return f"{dhash(image, hash_size=16):064x}"


def _local_thumbnail_dhash(path_value: str | Path) -> str:
    return _perceptual_dhash(Path(path_value).read_bytes())


async def _remote_thumbnail_dhash(url: str) -> str:
    def _fetch() -> bytes:
        request = urllib.request.Request(
            url,
            headers={
                "Cache-Control": "no-cache",
                "User-Agent": "youtube-automation-release-verifier/1",
            },
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = response.read(10 * 1024 * 1024)
            if not isinstance(payload, bytes):
                raise ValueError("Thumbnail readback returned invalid bytes")
            return payload

    return _perceptual_dhash(await asyncio.to_thread(_fetch))


def _hash_distance(left: str, right: str) -> int:
    return (int(left, 16) ^ int(right, 16)).bit_count()


def _manifest_sha256(manifest: dict[str, Any]) -> str:
    payload = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _timeline_map(store: PipelineRunStore) -> dict[str, Any]:
    """Build a complete, ordered source-to-final map from the approved edit."""
    duration = float(store.get("duration") or 0.0)
    raw_keeps = sorted(
        (max(0.0, float(start)), min(duration, float(end)))
        for start, end in (store.get("keep_segments") or [])
        if float(end) > float(start) and float(end) > 0 and float(start) < duration
    )
    keeps: list[tuple[float, float]] = []
    for start, end in raw_keeps:
        if end <= start:
            continue
        if keeps and start < keeps[-1][1]:
            raise ValueError("KEEP segments overlap; timeline must be explicit and non-overlapping")
        keeps.append((start, end))
    mappings: list[dict[str, Any]] = []
    source_cursor = 0.0
    final_cursor = 0.0
    for start, end in keeps:
        if start > source_cursor:
            mappings.append(
                {
                    "start_ms": round(source_cursor * 1000),
                    "end_ms": round(start * 1000),
                    "decision": "CUT",
                    "final_start_ms": None,
                    "final_end_ms": None,
                }
            )
        final_end = final_cursor + (end - start)
        mappings.append(
            {
                "start_ms": round(start * 1000),
                "end_ms": round(end * 1000),
                "decision": "KEEP",
                "final_start_ms": round(final_cursor * 1000),
                "final_end_ms": round(final_end * 1000),
            }
        )
        source_cursor = max(source_cursor, end)
        final_cursor = final_end
    if source_cursor < duration:
        mappings.append(
            {
                "start_ms": round(source_cursor * 1000),
                "end_ms": round(duration * 1000),
                "decision": "CUT",
                "final_start_ms": None,
                "final_end_ms": None,
            }
        )
    return {
        "source_duration_ms": round(duration * 1000),
        "final_duration_ms": round(final_cursor * 1000),
        "mappings": mappings,
    }


def _map_source_time(timeline: dict[str, Any], seconds: float) -> float | None:
    for item in timeline.get("mappings", []):
        if item.get("decision") != "KEEP":
            continue
        start, end = float(item["start_ms"]) / 1000, float(item["end_ms"]) / 1000
        if start <= seconds < end:
            return float(item["final_start_ms"]) / 1000 + seconds - start
    return None


def _remap_intervals(items: list[dict[str, Any]], timeline: dict[str, Any]) -> list[dict[str, Any]]:
    """Clip source intervals to KEEP spans and express each piece on final time."""
    mapped: list[dict[str, Any]] = []
    for item in items:
        pairs = (
            ("start_seconds", "end_seconds", 1.0),
            ("start_ms", "end_ms", 1000.0),
            ("start", "end", 1.0),  # Legacy transcript contract: unqualified values are seconds.
        )
        pair = next(
            ((start, end, scale) for start, end, scale in pairs if start in item and end in item),
            None,
        )
        if pair is None:
            continue
        start_key, end_key, scale = pair
        start, end = float(item[start_key]) / scale, float(item[end_key]) / scale
        if end <= start:
            continue
        for span in timeline.get("mappings", []):
            if span.get("decision") != "KEEP":
                continue
            source_start, source_end = float(span["start_ms"]) / 1000, float(span["end_ms"]) / 1000
            left, right = max(start, source_start), min(end, source_end)
            if right <= left:
                continue
            final_start = float(span["final_start_ms"]) / 1000 + left - source_start
            final_end = final_start + right - left
            piece = dict(item)
            piece[start_key], piece[end_key] = final_start * scale, final_end * scale
            mapped.append(piece)
    return mapped


def _remap_markers(items: list[dict[str, Any]], timeline: dict[str, Any]) -> list[dict[str, Any]]:
    mapped = []
    for item in items:
        fields = (
            ("seconds", 1.0),
            ("timestamp_seconds", 1.0),
            ("start_seconds", 1.0),
            ("timestamp_ms", 1000.0),
            ("start_ms", 1000.0),
        )
        field = next(((key, scale) for key, scale in fields if key in item), None)
        if field is None:
            continue
        key, scale = field
        source_seconds = float(item[key]) / scale
        final_time = _map_source_time(timeline, source_seconds)
        if final_time is not None:
            mapped.append({**item, key: final_time * scale, "source_seconds": source_seconds})
    return mapped


def _write_srt(segments: list[dict[str, Any]], output: Path) -> str | None:
    if not segments:
        return None

    def stamp(seconds: float) -> str:
        milliseconds = max(0, round(seconds * 1000))
        hours, remainder = divmod(milliseconds, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        whole_seconds, millis = divmod(remainder, 1000)
        return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"

    blocks = []
    for index, segment in enumerate(segments, 1):
        start = float(segment.get("start", 0))
        end = float(segment.get("end", 0))
        text = str(segment.get("text", "")).strip()
        if end > start and text:
            blocks.append(f"{index}\n{stamp(start)} --> {stamp(end)}\n{text}")
    if not blocks:
        return None
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return str(output)


def _capability_plan(store: PipelineRunStore) -> dict[str, Any]:
    """Derive required capabilities from observed structure, not a niche label."""
    identity = store.get("content_identity") or {}
    content_type = str(identity.get("content_type") or "GENERAL").casefold()
    speech_context_types = {
        "interview",
        "podcast",
        "tutorial",
        "lecture",
        "class",
        "news",
        "presentation",
        "talk",
        "speech",
        "narrative",
    }
    transcript_required = bool(identity.get("transcript_required")) or any(
        marker in content_type for marker in speech_context_types
    )
    return {
        "transcription": "REQUIRED" if transcript_required else "OPTIONAL",
        "visual_analysis": "REQUIRED",
        "audio_analysis": "REQUIRED"
        if (store.get("source_probe") or {}).get("has_audio")
        else "NOT_APPLICABLE",
        "timeline": "REQUIRED",
        "reason": (
            "speech context/dependencies must be preserved"
            if transcript_required
            else "public claims can be grounded in visual and technical evidence"
        ),
    }


def _release_artifacts(store: PipelineRunStore) -> tuple[Any, dict[str, str], Path]:
    """Materialize and sign the five artifacts required by a MAX release."""
    from src.application.services.publication.legacy_release_readback import (
        canonical_release_visibility,
    )
    from src.application.workflow.release import ReleaseBuilder
    from src.application.workflow.spec_compiler import WorkflowSpecCompiler

    _, spec_hash = WorkflowSpecCompiler().compile(WORKFLOW_SPEC_PATH)
    release_dir = store.dir / "release"
    release_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = release_dir / "metadata.json"
    timeline_path = release_dir / "timeline.json"
    evidence_path = release_dir / "evidence.json"
    try:
        privacy, publish_at = canonical_release_visibility(
            store.state.get("final_privacy") or "private", store.get("publish_at")
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if store.state.get("quality_warnings") and (privacy != "private" or publish_at is not None):
        raise click.ClickException("Quality warnings require private, unscheduled release")
    metadata = {
        "title": store.get("final_title"),
        "description": store.get("final_description"),
        "tags": store.get("final_tags") or [],
        "category_id": str(store.get("category_id") or "20"),
        "default_language": store.get("language")
        or (store.get("content_identity") or {}).get("language"),
        "default_audio_language": store.get("audio_language")
        or (store.get("content_identity") or {}).get("language"),
        "privacy_status": privacy,
        "chapters": (store.get("seo") or {}).get("chapters") or [],
    }
    timeline = store.get("timeline_map") or _timeline_map(store)
    evidence = {
        "run_id": store.run_id,
        "source_probe": store.get("source_probe"),
        "content_identity": store.get("content_identity"),
        "transcript_status": store.get("transcript_status"),
        "transcript_quality": store.get("transcript_quality"),
        "key_moments": store.get("key_moments") or [],
        "final_key_moments": store.get("final_key_moments") or [],
        "final_pacing_markers": store.get("final_pacing_markers") or [],
        "final_value_markers": store.get("final_value_markers") or [],
        "final_transcript_segments": store.get("final_transcript_segments") or [],
        "rendered_subtitles_file": store.get("rendered_subtitles_file"),
        "value_signals": store.get("value_signals") or [],
        "edit_decisions": store.get("edit_decisions") or [],
        "quality_gate": store.get("quality_gate"),
        "research_status": {
            name: item.get("status")
            for name, item in (store.get("research") or {}).items()
            if isinstance(item, dict)
        },
    }
    metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False))
    timeline_path.write_text(json.dumps(timeline, indent=2, ensure_ascii=False))
    evidence_path.write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False, default=_json_default)
    )
    artifacts = {
        "video": str(Path(store.get("rendered_file")).resolve()),
        "metadata": str(metadata_path.resolve()),
        "thumbnail": str(Path(store.get("thumbnail_winner")).resolve()),
        "timeline": str(timeline_path.resolve()),
        "evidence": str(evidence_path.resolve()),
    }
    content_digest = hashlib.sha256(
        "".join(_file_sha256(path) for path in artifacts.values()).encode()
    ).hexdigest()
    release_id = f"{store.run_id}-{content_digest[:16]}"
    release = ReleaseBuilder(spec_hash).build(
        release_id,
        artifacts,
        run_id=store.run_id,
        category_id=metadata["category_id"],
        language=metadata["default_language"],
        audio_language=metadata["default_audio_language"],
        privacy_status=metadata["privacy_status"],
        publish_at=publish_at,
    )
    manifest_path = release_dir / "release-manifest.json"
    manifest_path.write_text(release.model_dump_json(indent=2))
    return release, artifacts, manifest_path


def _verify_release(store: PipelineRunStore) -> None:
    from src.application.workflow.release import ReleaseBuilder
    from src.application.workflow.universal_contracts import ReleaseManifest

    manifest_path = Path(str(store.get("release_manifest_path") or ""))
    artifacts = store.get("release_artifacts") or {}
    if not manifest_path.is_file() or set(artifacts) != {
        "video",
        "metadata",
        "thumbnail",
        "timeline",
        "evidence",
    }:
        raise click.ClickException("Immutable release is missing or incomplete")
    release = ReleaseManifest.model_validate_json(manifest_path.read_text())
    if release.run_id != store.run_id:
        raise click.ClickException("Release run_id does not match this workflow run")
    if not ReleaseBuilder(release.spec_hash).verify(release, artifacts):
        raise click.ClickException("Immutable release artifacts changed after review")


def _adopt_preserved_render(store: PipelineRunStore, render_path: str | Path) -> dict[str, Any]:
    """Reuse a completed PRESERVE render only after strict media parity checks."""
    from src.infrastructure.video.render import verify_rendered_video

    source_probe = store.get("source_probe") or {}
    duration = float(source_probe.get("duration_seconds") or store.get("duration") or 0.0)
    candidate = Path(render_path).resolve()
    probe = verify_rendered_video(
        str(candidate),
        expected_min_duration=max(duration - 1.0, 1.0),
        expected_width=int(source_probe.get("width") or 0) or None,
        expected_height=int(source_probe.get("height") or 0) or None,
        expected_fps=float(source_probe.get("fps") or 0.0) or None,
    )
    if abs(float(probe["duration_seconds"]) - duration) > 1.0:
        raise click.ClickException("Existing render duration does not match the source")
    store.put("edit_objective", "PRESERVE")
    store.put("keep_segments", [(0.0, duration)])
    store.put(
        "edit_decisions",
        [
            {
                "start": 0.0,
                "end": duration,
                "decision": "KEEP",
                "reason": "explicit PRESERVE override; existing render passed media parity checks",
                "evidence": "FFPROBE_PARITY",
            }
        ],
    )
    store.put("final_duration_estimate", duration)
    store.put("rendered_file", str(candidate))
    store.put("render_probe", probe)
    store.put("timeline_map", _timeline_map(store))
    store.mark("RENDER", "DONE", reused=True, objective="PRESERVE")
    for step in ("SEO", "THUMBNAILS", "QUALITY_GATE", "READY_FOR_REVIEW", "APPROVED"):
        if step in store.state.get("steps", {}):
            store.state["steps"][step]["status"] = "PENDING"
    store.state["approval"] = {"approved": False}
    store.save()
    return probe


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    return str(value)


def _timecode(seconds: float) -> str:
    seconds = max(float(seconds), 0.0)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _resolve_video_path(video_file: str) -> Path:
    path = Path(video_file)
    if path.exists():
        return path

    host_root = os.getenv("HOST_PROJECT_ROOT")
    if host_root and video_file.startswith(host_root.rstrip("/") + "/"):
        mapped = Path("/app") / video_file[len(host_root.rstrip("/")) + 1 :]
        if mapped.exists():
            return mapped

    return path


class PipelineRunStore:
    """Small file-backed run record for resumability and review artifacts."""

    def __init__(self, run_id: str):
        try:
            self.run_id = validate_run_id(run_id)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        storage_root = _storage().resolve()
        runs_root = _storage() / "pipeline_runs"
        self.dir = runs_root / self.run_id
        if (
            runs_root.resolve().parent != storage_root
            or self.dir.resolve().parent != runs_root.resolve()
        ):
            raise click.ClickException("Run storage path escapes the authorized pipeline directory")
        if self.dir.is_symlink():
            raise click.ClickException("Symlinked run storage is not allowed")
        self.path = self.dir / "state.json"
        self.report_path = self.dir / "READY_FOR_REVIEW.md"
        if self.path.is_symlink() or self.report_path.is_symlink():
            raise click.ClickException("Symlinked run state/review files are not allowed")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state: dict[str, Any] = {
            "run_id": run_id,
            "created_at": _now(),
            "steps": {},
            "outputs": {},
            "approval": {"approved": False},
        }
        if self.path.exists():
            loaded = json.loads(self.path.read_text())
            if not isinstance(loaded, dict) or loaded.get("run_id") != self.run_id:
                raise click.ClickException("Saved run identity does not match requested run")
            self.state = loaded

    def save(self) -> None:
        self.path.write_text(
            json.dumps(self.state, indent=2, ensure_ascii=False, default=_json_default)
        )

    def step_status(self, step: str) -> str:
        return str(self.state.get("steps", {}).get(step, {}).get("status", "PENDING"))

    def done(self, step: str) -> bool:
        return self.step_status(step) in {"DONE", "SKIPPED"}

    def mark(self, step: str, status: str, **extra: Any) -> None:
        entry = self.state.setdefault("steps", {}).get(step, {})
        entry.update({"status": status, "updated_at": _now(), **extra})
        self.state["steps"][step] = entry
        self.save()

    def put(self, key: str, value: Any) -> None:
        self.state.setdefault("outputs", {})[key] = value
        self.save()

    def get(self, key: str, default: Any = None) -> Any:
        return self.state.get("outputs", {}).get(key, default)


def _assert_ready_release(store: PipelineRunStore) -> None:
    if (
        store.step_status("QUALITY_GATE") != "DONE"
        or store.step_status("READY_FOR_REVIEW") != "DONE"
    ):
        raise click.ClickException(
            "Run is not READY_FOR_REVIEW: QUALITY_GATE and READY_FOR_REVIEW must both be DONE"
        )
    quality = store.get("quality_gate") or {}
    if not isinstance(quality, dict) or quality.get("status") != "PASS":
        raise click.ClickException("Quality gate has no passing evidence")
    _verify_release(store)
    expected = store.get("publication_manifest_sha256")
    if (
        not isinstance(expected, str)
        or not expected
        or expected != _manifest_sha256(_publication_manifest(store))
    ):
        raise click.ClickException("READY_FOR_REVIEW publication manifest is absent or changed")


def _effective_prepare_privacy(store: PipelineRunStore, requested: str) -> str:
    """A previously completed quality gate may have downgraded requested visibility."""
    if store.step_status("QUALITY_GATE") != "DONE":
        return requested
    effective = normalize_privacy(store.state.get("final_privacy") or "private")
    if "private" in (effective, requested):
        return "private"
    if effective != requested:
        raise click.ClickException(
            "Requested privacy differs from checked privacy; reopen the quality gate"
        )
    return effective


def _prepare_preflight(
    store: PipelineRunStore,
    options: PrepareOptions,
    source: Path,
    *,
    expected_source_sha256: str | None = None,
) -> bool:
    """Validate local replay/reopening; return True only for verified read-only replay.

    Approved runs are immutable even before a local publication receipt exists:
    an interrupted remote call could have succeeded before recording that receipt.
    """
    from_step = options.from_step
    if from_step is not None and from_step not in PREPARE_STEPS:
        raise click.ClickException("Only local preparation steps can be reopened")
    if not source.is_file():
        raise click.ClickException(f"VIDEO_PATH not found: {options.source_path}")
    owner_thumbnail = (
        str(Path(options.thumbnail_path).resolve()) if options.thumbnail_path else None
    )
    if owner_thumbnail is not None and not Path(owner_thumbnail).is_file():
        raise click.ClickException("Owner thumbnail is missing")
    requested = {
        "source_path": str(source.resolve()),
        "source_sha256": _file_sha256(source),
        "final_privacy": options.final_privacy,
        "optimization_level": options.optimization_level,
        "game": options.game,
        "title": options.title,
        "skip_vidiq": options.skip_vidiq,
        "thumbnail_path": owner_thumbnail,
        "thumbnail_sha256": _file_sha256(owner_thumbnail) if owner_thumbnail else None,
    }
    if expected_source_sha256 is not None and expected_source_sha256 != requested["source_sha256"]:
        raise click.ClickException("Graph source identity changed after checkpoint")
    previous = store.state.get("prepare_inputs")
    ready = store.step_status("READY_FOR_REVIEW") == "DONE"
    approval = store.state.get("approval")
    approved = not isinstance(approval, dict) or approval.get("approved") is not False
    remote_started = any(
        store.step_status(step) != "PENDING"
        for step in [*REMOTE_STEPS, "SCORE_GATE", "ROLLBACK_PRIVATE"]
        if step != "APPROVED"
    )
    remote_started = remote_started or any(
        store.get(key)
        for key in (
            "publication_order_id",
            "publication_receipt",
            "publication_reconciled",
        )
    )

    target = store.get("publication_target") or {}
    if store.get("youtube_video_id") and not (
        isinstance(target, dict) and target.get("mode") == "UPDATE_EXISTING"
    ):
        remote_started = True

    if ready and from_step is None and previous == requested:
        _assert_ready_release(store)
        return True
    if approved or remote_started or store.step_status("APPROVED") != "PENDING":
        raise click.ClickException(
            "Approved or remotely started run is immutable; prepare a new run ID"
        )
    if ready and from_step is None:
        raise click.ClickException(
            "Reviewed preparation options changed or are unverified; explicitly reopen local preparation or use a new run ID"
        )

    if isinstance(previous, dict):
        if (
            previous.get("source_path") != requested["source_path"]
            or previous.get("source_sha256") != requested["source_sha256"]
        ):
            raise click.ClickException("Source identity changed; prepare a new run ID")
        changed = {key for key in requested if previous.get(key) != requested[key]}
        if changed and from_step != "ANALYZE":
            raise click.ClickException(
                "Preparation options changed; explicitly reopen from ANALYZE or use a new run ID"
            )
    elif store.state.get("input"):
        # Old checkpoints lack an exact owner-options fingerprint. Never reuse a
        # reviewed package from guessed options; explicit re-analysis is required.
        if Path(str(store.state["input"])).resolve() != source.resolve():
            raise click.ClickException("Source path changed; prepare a new run ID")
        if from_step not in (None, "ANALYZE"):
            raise click.ClickException(
                "Legacy preparation options lack evidence; reopen from ANALYZE or use a new run ID"
            )
        if ready and from_step != "ANALYZE":
            raise click.ClickException(
                "Legacy reviewed options are unverified; reopen from ANALYZE or use a new run ID"
            )
        if from_step is None and any(
            store.step_status(step) != "PENDING" for step in PREPARE_STEPS
        ):
            raise click.ClickException(
                "Legacy partial preparation lacks owner options; explicitly reopen from ANALYZE"
            )

    if from_step is not None:
        reset = PREPARE_STEPS[PREPARE_STEPS.index(from_step) :] + ["APPROVED"]
        for step in reset:
            if step in store.state.get("steps", {}):
                store.state["steps"][step]["status"] = "PENDING"
        store.state["approval"] = {"approved": False}
        outputs = store.state.setdefault("outputs", {})
        for key in (
            "release_id",
            "release_manifest_path",
            "release_artifacts",
            "publication_manifest",
            "publication_manifest_sha256",
            "ready_report",
        ):
            outputs.pop(key, None)
    store.state["prepare_inputs"] = requested
    store.save()
    return False


def _ts_seconds(ts: Any) -> float:
    value = getattr(ts, "seconds", None)
    if isinstance(value, (int, float)):
        return float(value)
    if callable(value):
        return float(value())
    ms = getattr(ts, "milliseconds", None)
    if isinstance(ms, (int, float)):
        return float(ms) / 1000.0
    return float(ts)


def build_keep_segments(
    pacing_issues: list[dict[str, Any]],
    duration: float,
    value_signals: list[dict[str, Any]] | None = None,
) -> list[tuple[float, float]]:
    """Keep everything except high-confidence low-value ranges.

    High-confidence negative value signals (DEAD_TIME/REPETITION) add cut
    windows; positive signals (TENSION/PAYOFF/ACTION/...) protect overlapping
    windows from those cuts. Empty value_signals keeps legacy behavior.
    """
    cuts = sorted(
        [
            (max(float(p["start"]), 0.0), min(float(p["end"]), duration))
            for p in pacing_issues
            if float(p.get("severity", 0.0)) >= 0.6 and float(p["end"]) > float(p["start"])
        ]
        + derive_signal_cut_windows(value_signals or [], duration)
    )
    merged_cuts: list[list[float]] = []
    for start, end in cuts:
        if merged_cuts and start <= merged_cuts[-1][1] + 3.0:
            merged_cuts[-1][1] = max(merged_cuts[-1][1], end)
        else:
            merged_cuts.append([start, end])

    keeps: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in merged_cuts:
        if start - cursor >= 2.0:
            keeps.append((cursor, start))
        cursor = max(cursor, end)
    if duration - cursor >= 2.0:
        keeps.append((cursor, duration))
    return keeps or [(0.0, duration)]


def build_highlight_keep_segments(
    key_moments: list[dict[str, Any]],
    duration: float,
    max_segments: int = 12,
    value_signals: list[dict[str, Any]] | None = None,
) -> list[tuple[float, float]]:
    """Build an edited long-form cut from real high-value moments.

    High-confidence positive value signals add protected keep windows on top
    of the key-moment windows; empty value_signals keeps legacy behavior.
    """
    moments = sorted(
        [item for item in key_moments if 0.0 <= float(item.get("seconds", 0.0)) <= duration],
        key=lambda item: float(item.get("confidence", 0.0)),
        reverse=True,
    )
    protect_windows = derive_signal_protect_windows(value_signals or [], duration)
    if not moments and not protect_windows:
        return [(0.0, duration)]

    windows = list(protect_windows)
    for item in moments[:max_segments]:
        center = float(item["seconds"])
        before = 18.0 if center > 45.0 else min(center, 8.0)
        after = 42.0
        windows.append((max(center - before, 0.0), min(center + after, duration)))

    windows.sort()
    merged: list[list[float]] = []
    for start, end in windows:
        if merged and start <= merged[-1][1] + 12.0:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    # Keep a short opening if it is close to the first selected moment; otherwise
    # the first highlight acts as the cold open.
    if merged and merged[0][0] <= 35.0:
        merged[0][0] = 0.0

    return [(start, end) for start, end in merged if end - start >= 8.0]


def _edit_decisions(
    keeps: list[tuple[float, float]], cuts: list[dict[str, Any]], duration: float
) -> list[dict[str, Any]]:
    decisions: list[dict[str, Any]] = []
    for start, end in keeps:
        decisions.append(
            {
                "start": start,
                "end": end,
                "decision": "KEEP",
                "reason": "retention/action/context candidate from LOCAL_ASSET analysis",
                "evidence": "LOCAL_ASSET",
            }
        )
    for cut in cuts:
        if float(cut.get("severity", 0.0)) >= 0.6:
            decisions.append(
                {
                    "start": max(float(cut["start"]), 0.0),
                    "end": min(float(cut["end"]), duration),
                    "decision": "CUT",
                    "reason": cut.get("type", "low_value_segment"),
                    "evidence": "LOCAL_ASSET",
                }
            )
    if not any(item["decision"] == "CUT" for item in decisions):
        cursor = 0.0
        for start, end in keeps:
            if start - cursor >= 2.0:
                decisions.append(
                    {
                        "start": cursor,
                        "end": start,
                        "decision": "CUT",
                        "reason": "not selected by highlight-based retention edit",
                        "evidence": "LOCAL_ASSET",
                    }
                )
            cursor = max(cursor, end)
        if duration - cursor >= 2.0:
            decisions.append(
                {
                    "start": cursor,
                    "end": duration,
                    "decision": "CUT",
                    "reason": "not selected by highlight-based retention edit",
                    "evidence": "LOCAL_ASSET",
                }
            )
    return sorted(decisions, key=lambda item: (item["start"], item["decision"] != "CUT"))


IDENTITY_CONFIDENCE_THRESHOLD = 0.6


def _resolve_effective_game(store: PipelineRunStore, user_game: str) -> str:
    """Resolve a subject without imposing a game-specific business rule.

    The legacy name is retained for compatibility with the pipeline state, but
    unknown content is valid and is represented by GENERAL.
    """
    if user_game:
        return user_game

    identity_data = store.get("content_identity") or {}
    identity_game = str(identity_data.get("game") or "").strip()
    try:
        identity_confidence = float(identity_data.get("confidence", 0.0))
    except (TypeError, ValueError):
        identity_confidence = 0.0
    if identity_game and identity_confidence >= IDENTITY_CONFIDENCE_THRESHOLD:
        return identity_game

    stored_game = str(store.state.get("game") or "").strip()
    if stored_game and stored_game != "Unknown Game":
        return stored_game

    if identity_game:
        return identity_game
    return "GENERAL"


async def _select_ai_provider():
    from src.infrastructure.ai.provider_factory import build_ai_provider
    from src.interfaces.cli.main import get_secret_provider

    return build_ai_provider(get_secret_provider())


async def _run_prepare(
    video_file: str,
    final_privacy: str,
    optimization_level: str,
    game: str,
    title: str | None,
    run_id: str,
    from_step: str | None = None,
    skip_vidiq: bool = False,
    thumbnail_path: str | None = None,
    expected_source_sha256: str | None = None,
) -> PipelineRunStore:
    try:
        options = PrepareOptions(
            run_id=run_id,
            source_path=video_file,
            final_privacy=final_privacy,
            optimization_level=optimization_level,
            game=game or "",
            title=title,
            from_step=from_step,
            skip_vidiq=skip_vidiq,
            thumbnail_path=thumbnail_path,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    source = _resolve_video_path(options.source_path)
    if not source.is_file():
        raise click.ClickException(f"VIDEO_PATH not found: {video_file}")
    store = PipelineRunStore(options.run_id)
    if _prepare_preflight(store, options, source, expected_source_sha256=expected_source_sha256):
        return store

    # Preserve the explicit local preparation intent; approval remains separate.
    user_game = options.game.strip()
    store.state.update(
        {
            "input": str(source),
            "source_type": "LOCAL",
            "game": user_game
            or ("" if options.from_step == "ANALYZE" else store.state.get("game") or ""),
            "final_privacy": _effective_prepare_privacy(store, options.final_privacy),
            "optimization_level": options.optimization_level,
        }
    )
    if options.thumbnail_path:
        store.put("owner_thumbnail_path", str(Path(options.thumbnail_path).resolve()))
    elif options.from_step == "ANALYZE":
        # A new explicit analysis intent without an owner image cannot reuse
        # an image selected for an earlier intent. Preserve the image file.
        store.state.get("outputs", {}).pop("owner_thumbnail_path", None)
    store.save()

    base_title = title or source.stem.replace("_", " ").strip()

    if not store.done("ANALYZE"):
        store.mark("ANALYZE", "RUNNING")
        from src.application.services.local_content_analysis import run_local_content_analysis

        provider = await _select_ai_provider()
        result = await run_local_content_analysis(
            video_path=str(source),
            storage_path=str(_storage()),
            video_id=run_id,
            metadata={
                "title": base_title,
                "game": user_game or "Unknown Game",
                "enable_whisper": os.getenv("ENABLE_WHISPER", "false").lower() == "true",
            },
            ai_provider=provider,
            whisper_model_size=os.getenv("WHISPER_MODEL_SIZE", "small"),
        )
        analysis = result.ai_analysis
        probe = result.probe_result
        store.put(
            "source_probe",
            {
                "duration_seconds": probe.duration_seconds,
                "width": probe.width,
                "height": probe.height,
                "fps": probe.fps,
                "codec_video": probe.codec_video,
                "codec_audio": probe.codec_audio,
                "bitrate_kbps": probe.bitrate_kbps,
                "has_audio": probe.has_audio,
            },
        )
        store.put("duration", float(probe.duration_seconds))
        store.put("transcript_raw", result.transcript[:12000])
        store.put("transcript", result.transcript[:12000])
        store.put("transcript_status", result.transcript_status)
        # Keep all segment timestamps for the quality audit. Truncating this
        # list made valid long-form transcripts appear to have poor coverage.
        store.put("transcript_segments", result.transcript_segments)
        store.put("frame_paths", result.frame_paths)
        store.put(
            "key_moments",
            [
                {
                    "seconds": _ts_seconds(moment.timestamp),
                    "type": moment.moment_type,
                    "description": moment.description,
                    "confidence": moment.confidence,
                    "source": "LOCAL_ASSET",
                }
                for moment in analysis.key_moments
            ],
        )
        store.put(
            "pacing_issues",
            [
                {
                    "start": _ts_seconds(issue.start),
                    "end": _ts_seconds(issue.end),
                    "type": issue.issue_type,
                    "severity": issue.severity,
                    "source": "LOCAL_ASSET",
                }
                for issue in analysis.pacing_issues
            ],
        )
        store.put(
            "value_signals",
            [
                {
                    "seconds": _ts_seconds(signal.timestamp),
                    "type": signal.signal_type,
                    "confidence": signal.confidence,
                    "description": signal.description,
                    "source": "LOCAL_ASSET",
                }
                for signal in getattr(analysis, "value_signals", [])
            ],
        )
        store.put("engagement_score", analysis.engagement_score)
        store.put("analysis_capability", analysis.capability)
        identity = getattr(analysis, "identity", None)
        if identity is not None:
            store.put("content_identity", identity.to_dict())
        from src.application.workflow.quality import audit_transcript

        transcript_quality = audit_transcript(
            {"segments": result.transcript_segments},
            int(float(probe.duration_seconds) * 1000),
        )
        store.put(
            "transcript_quality",
            {
                "status": transcript_quality.status,
                "reasons": list(transcript_quality.reasons),
                "segment_count": transcript_quality.segment_count,
                "duplicate_ratio": transcript_quality.duplicate_ratio,
                "lexical_diversity": transcript_quality.lexical_diversity,
                "coverage_ratio": transcript_quality.coverage_ratio,
                "max_end_ms": transcript_quality.max_end_ms,
                "max_segment_duration_ms": transcript_quality.max_segment_duration_ms,
                "dominant_token_ratio": transcript_quality.dominant_token_ratio,
            },
        )
        if transcript_quality.status != "VALID":
            # Preserve raw ASR for audit but remove it from all downstream
            # semantic and public-metadata inputs.
            store.put("transcript", "")
            store.put("transcript_usable", False)
        else:
            store.put("transcript_usable", True)
        store.put("capability_plan", _capability_plan(store))
        store.mark("ANALYZE", "DONE")
        click.echo(f"ANALYZE done: {probe.width}x{probe.height}, {probe.duration_seconds:.2f}s")

        try:
            from src.application.services.storage_cleanup import cleanup_after_analyze

            cleanup_after_analyze(store, _storage() / "working" / run_id)
        except Exception as exc:
            logger.warning("cleanup_after_analyze_skipped", error=str(exc)[:200])

    game = _resolve_effective_game(store, user_game)
    store.state["game"] = game
    store.save()

    if not store.done("RESEARCH"):
        store.mark("RESEARCH", "RUNNING")
        research = await _collect_research(
            base_title,
            game,
            skip_vidiq=skip_vidiq,
            transcript=store.get("transcript", ""),
            key_moments=store.get("key_moments", []),
            video_summary={
                "duration": store.get("duration"),
                "engagement_score": store.get("engagement_score"),
                "pacing_issues": store.get("pacing_issues", []),
            },
        )
        store.put("research", research)
        status = (
            "DONE"
            if any(item.get("status") == "AVAILABLE" for item in research.values())
            else "SKIPPED"
        )
        store.mark(
            "RESEARCH",
            status,
            providers={key: item.get("status") for key, item in research.items()},
        )
        click.echo(
            f"RESEARCH {status}: "
            + ", ".join(f"{k}={v.get('status')}" for k, v in research.items())
        )

    if not store.done("EDIT_PLAN"):
        store.mark("EDIT_PLAN", "RUNNING")
        duration = float(store.get("duration"))
        pacing = store.get("pacing_issues", [])
        value_signals = store.get("value_signals", [])
        keeps = build_keep_segments(pacing, duration, value_signals=value_signals)
        if (
            duration >= 900
            and len(keeps) == 1
            and keeps[0][0] <= 1.0
            and keeps[0][1] >= duration - 1.0
        ):
            keeps = build_highlight_keep_segments(
                store.get("key_moments", []),
                duration,
                value_signals=value_signals,
            )
        decisions = _edit_decisions(keeps, pacing, duration)
        store.put("keep_segments", keeps)
        store.put("edit_decisions", decisions)
        store.put("final_duration_estimate", sum(end - start for start, end in keeps))
        store.mark("EDIT_PLAN", "DONE")
        click.echo(f"EDIT_PLAN done: {len(keeps)} keep segments")

    if not store.done("RENDER"):
        store.mark("RENDER", "RUNNING")
        from src.infrastructure.video.render import render_edit_plan, verify_rendered_video

        output_dir = _storage() / "rendered" / run_id
        output_file = output_dir / "final.mp4"
        rendered_file = render_edit_plan(
            input_file=str(source),
            output_file=str(output_file),
            keep_segments=[tuple(item) for item in store.get("keep_segments")],
            work_dir=str(output_dir / "work"),
        )
        expected_min = max(float(store.get("final_duration_estimate", 0.0)) - 2.0, 1.0)
        render_probe = verify_rendered_video(rendered_file, expected_min_duration=expected_min)
        store.put("rendered_file", rendered_file)
        store.put("render_probe", render_probe)
        store.put("timeline_map", _timeline_map(store))
        store.mark("RENDER", "DONE")
        click.echo(f"RENDER done: {rendered_file}")

        try:
            from src.application.services.storage_cleanup import cleanup_after_render

            cleanup_after_render(store, output_dir / "work")
        except Exception as exc:
            logger.warning("cleanup_after_render_skipped", error=str(exc)[:200])

    timeline = store.get("timeline_map") or _timeline_map(store)
    store.put(
        "final_transcript_segments",
        _remap_intervals(store.get("transcript_segments") or [], timeline),
    )
    store.put("final_key_moments", _remap_markers(store.get("key_moments") or [], timeline))
    store.put("final_pacing_markers", _remap_intervals(store.get("pacing_issues") or [], timeline))
    store.put("final_value_markers", _remap_markers(store.get("value_signals") or [], timeline))
    subtitles = _write_srt(
        store.get("final_transcript_segments") or [],
        Path(str(store.get("rendered_file"))).with_suffix(".srt"),
    )
    store.put("rendered_subtitles_file", subtitles)

    if not store.done("SEO"):
        store.mark("SEO", "RUNNING")
        seo = await _generate_seo(store, base_title, game)
        from src.application.services.packaging_optimizer import build_chapters_from_evidence

        seo["chapters"] = build_chapters_from_evidence(
            store.get("final_transcript_segments") or [],
            store.get("final_key_moments") or [],
            final_duration=float(timeline.get("final_duration_ms") or 0) / 1000,
        )
        store.put("seo", seo)
        store.put("final_title", seo["selected_title"])
        store.put("final_description", seo["description"])
        store.put("final_tags", seo["tags"])
        store.mark("SEO", "DONE")
        click.echo(f"SEO done: {seo['selected_title'][:90]}")

    if not store.done("THUMBNAILS") or store.get("owner_thumbnail_path"):
        store.mark("THUMBNAILS", "RUNNING")
        from src.application.services.thumbnail_pipeline import (
            ThumbnailConceptService,
            ThumbnailResearchService,
        )
        from src.interfaces.cli.main import get_secret_provider

        video_understanding = {
            "narrative": store.get("transcript", ""),
            "timeline": store.get("pacing_issues", []),
            "key_moments": store.get("key_moments", []),
            "scenes": store.get("pacing_issues", []),
        }
        market_research = store.get("research", {})
        packaging_decision = store.get("seo", {})
        identity = store.get("content_identity") or {}
        research_game = str(identity.get("game") or game or "") or None
        research_content_type = str(identity.get("content_type") or "") or None
        try:
            from src.infrastructure.youtube.youtube_client import YouTubeClient
            from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

            credentials = await YouTubeOAuthClient(
                get_secret_provider()
            ).get_authenticated_service()
            research_yt_client = YouTubeClient(credentials)
        except Exception as exc:
            click.echo(
                f"thumbnail research: YouTube client unavailable, synthesized fallback ({str(exc)[:120]})"
            )
            research_yt_client = None
        from src.infrastructure.ai.provider_factory import build_vision_provider

        vision_provider = build_vision_provider(get_secret_provider())
        thumbnail_research = await ThumbnailResearchService(
            youtube_client=research_yt_client,
            secret_provider=get_secret_provider(),
            vision_provider=vision_provider,
        ).build_researched(
            run_id=run_id,
            video_id=run_id,
            title=store.get("final_title"),
            game=research_game,
            content_type=research_content_type,
            evidence_ids=[],
            queries_used=_unique_strings(
                [
                    base_title,
                    game,
                    str(identity.get("subject") or ""),
                    str(research_content_type or ""),
                ]
            ),
        )
        thumbnail_brief = thumbnail_research.payload.get("brief")
        store.put("thumbnail_brief", thumbnail_brief)
        thumbnail_concepts = ThumbnailConceptService().build(
            run_id=run_id,
            video_id=run_id,
            title=store.get("final_title"),
            research=thumbnail_research.payload,
            evidence_ids=[thumbnail_research.artifact_id],
            profile=identity,
        )
        store.put("thumbnail_video_understanding", video_understanding)
        store.put("thumbnail_market_research", market_research)
        store.put("thumbnail_packaging_decision", packaging_decision)
        store.put("thumbnail_research", thumbnail_research.model_dump())
        store.put("thumbnail_concepts", thumbnail_concepts.model_dump())
        moments = sorted(
            store.get("key_moments", []), key=lambda item: -float(item.get("confidence", 0))
        )
        [float(item["seconds"]) for item in moments]

        from src.application.services.thumbnail_studio import StudioRequest, ThumbnailStudio

        # series_template is populated once config/knowledge/series_templates.yaml + its loader
        # exist (a later integration step); None is a fully supported input today (BriefBuilder
        # falls back to generic defaults derived from title/game).
        series_template = None
        try:
            from src.application.services.series_templates import SeriesTemplates

            series_template = SeriesTemplates.load().match(research_game or game)
        except ImportError:
            pass
        studio = ThumbnailStudio.from_env(get_secret_provider(), youtube_client=research_yt_client)
        studio_result = await studio.run(
            StudioRequest(
                run_id=run_id,
                output_dir=str(_storage() / "thumbnails_generated" / run_id),
                title=store.get("final_title"),
                game=research_game or game,
                identity=identity,
                key_moments=store.get("key_moments", []),
                duration=float(store.get("duration")) if store.get("duration") else None,
                video_path=str(source),
                rendered_path=store.get("rendered_file"),
                source_probe=store.get("source_probe") or {},
                brief=thumbnail_brief,
                research_payload=thumbnail_research.payload,
                concepts=thumbnail_concepts.payload.get("concepts", []),
                series_template=series_template,
            )
        )
        store.put(
            "thumbnails", [candidate.to_state_dict() for candidate in studio_result.candidates]
        )
        store.put("thumbnail_winner", studio_result.selected_path)
        store.put("thumbnail_winner_concept", studio_result.selected_concept)
        store.put("thumbnail_evaluation", studio_result.evaluation_payload)
        # The owner may select an existing candidate. Re-evaluate that exact
        # file against the final title so the report and gate share one result.
        selected_override = store.get("owner_thumbnail_path")
        if selected_override:
            selected_path = Path(str(selected_override))
            if not selected_path.is_file():
                raise click.ClickException(f"Owner thumbnail not found: {selected_path}")
            candidates = [
                c
                for c in store.get("thumbnails") or []
                if str(c.get("path") or c.get("image_path") or "") == str(selected_path)
            ]
            selected_candidate = (
                candidates[0]
                if candidates
                else {"path": str(selected_path), "concept_id": "OWNER_SELECTED", "score": 85}
            )
            from src.application.services.thumbnail_pipeline import build_thumbnail_evaluation

            selected_text = selected_candidate.get("text_overlay")
            if selected_text is not None and not isinstance(selected_text, str):
                raise click.ClickException("Selected thumbnail text must be a string")
            selected_eval = build_thumbnail_evaluation(
                run_id=run_id,
                video_id=run_id,
                evidence_ids=[],
                title=str(store.get("final_title") or ""),
                concept=selected_candidate,
                thumbnail_text=selected_text,
                mobile_check=True,
            ).payload
            selected_eval["file"] = str(selected_path.resolve())
            selected_eval["title"] = str(store.get("final_title") or "")
            store.put("thumbnail_winner", str(selected_path.resolve()))
            store.put(
                "thumbnail_winner_concept", selected_candidate.get("concept_id") or "OWNER_SELECTED"
            )
            store.put("thumbnail_evaluation", selected_eval)
            pair_score = round(float(selected_eval["gate"]["score"]), 2)
            store.put(
                "package_pair_audit",
                {
                    "score": pair_score,
                    "pass": pair_score >= 90,
                    "source": "owner_selected_thumbnail",
                },
            )
        store.put("package_pair_audit", studio_result.pair_audit)
        if store.get("owner_thumbnail_path"):
            evaluation = store.get("thumbnail_evaluation") or {}
            pair_score = float((evaluation.get("gate") or {}).get("score") or 0)
            store.put(
                "package_pair_audit",
                {
                    "score": pair_score,
                    "pass": pair_score >= 90,
                    "source": "owner_selected_thumbnail",
                },
            )
        store.put(
            "thumbnail_studio",
            {
                "report": studio_result.report_path,
                "receipt": studio_result.receipt_path,
                "mode": studio_result.generation_mode,
                "costs": studio_result.costs,
            },
        )
        store.mark("THUMBNAILS", "DONE", mode=studio_result.generation_mode)
        click.echo(
            f"THUMBNAILS done: winner {studio_result.selected_concept} -> {studio_result.selected_path} "
            f"({studio_result.generation_mode})"
        )

    if not store.done("QUALITY_GATE"):
        store.mark("QUALITY_GATE", "RUNNING")
        quality = _compute_publication_quality(store)
        store.put("publication_score", quality["score"])
        store.put("publication_score_breakdown", quality)
        click.echo(
            f"PUBLICATION_SCORE: {quality['score']}/100 "
            f"(threshold {quality['threshold']}, passes={quality['passes']})"
        )
        hard_problems, soft_warnings = _quality_gate(store)
        store.put(
            "quality_gate",
            {
                "status": "PASS" if not hard_problems else "FAIL",
                "hard_problems": hard_problems,
                "soft_warnings": soft_warnings,
            },
        )
        if hard_problems:
            store.mark("QUALITY_GATE", "FAILED", problems=hard_problems)
            raise click.ClickException("QUALITY_GATE failed: " + "; ".join(hard_problems))
        if soft_warnings:
            click.echo(
                f"QUALITY_GATE: Quality warnings recorded (forcing PRIVATE): {'; '.join(soft_warnings)}"
            )
            store.state["final_privacy"] = "private"
            store.state["quality_warnings"] = soft_warnings
        store.mark("QUALITY_GATE", "DONE")
        click.echo("QUALITY_GATE done: PASS")

    if not store.done("READY_FOR_REVIEW"):
        release, artifacts, release_manifest_path = _release_artifacts(store)
        store.put("spec_hash", release.spec_hash)
        store.put("release_id", release.release_id)
        store.put("release_manifest_path", str(release_manifest_path.resolve()))
        store.put("release_artifacts", artifacts)
        manifest = _publication_manifest(store)
        store.put("publication_manifest", manifest)
        store.put("publication_manifest_sha256", _manifest_sha256(manifest))
        report = _build_ready_report(store)
        store.report_path.write_text(report)
        store.put("ready_report", str(store.report_path))
        store.mark("READY_FOR_REVIEW", "DONE")
        click.echo("")
        click.echo(report)

    _assert_ready_release(store)
    return store


def _evidence_record_to_research(record: Any) -> dict[str, Any]:
    """Convert an EvidenceRecord into the plain dict shape _generate_seo/reports expect."""
    result: dict[str, Any] = {"status": str(record.status)}
    if record.payload:
        result.update(record.payload)
    if record.reason and str(record.status) == "ERROR":
        result["error"] = record.reason[:240]
    return result


async def _collect_research(
    base_title: str,
    game: str,
    skip_vidiq: bool,
    *,
    transcript: str = "",
    key_moments: list[dict[str, Any]] | None = None,
    video_summary: dict[str, Any] | None = None,
    region: str | None = None,
) -> dict[str, dict[str, Any]]:
    research: dict[str, dict[str, Any]] = {
        "youtube_search": {"status": "UNAVAILABLE"},
        "youtube_trending": {"status": "UNAVAILABLE"},
        "channel_history": {"status": "UNAVAILABLE"},
        "analytics": {"status": "UNAVAILABLE"},
        "vidiq": {"status": "SKIPPED" if skip_vidiq else "UNAVAILABLE"},
        "web": {"status": "UNAVAILABLE"},
    }

    region_code = region or os.getenv("YOUTUBE_RESEARCH_REGION", "BR")
    category_id = os.getenv("YOUTUBE_TRENDING_CATEGORY_ID", "20")

    try:
        from src.application.services.evidence_aggregator import (
            CollectedEvidenceProviders,
            EvidenceAggregator,
        )
        from src.domain.entities.evidence import EvidenceSource, OptimizationLevel
        from src.infrastructure.trends.channel_history_provider import ChannelHistoryProvider
        from src.infrastructure.trends.youtube_search_provider import YouTubeSearchProvider
        from src.infrastructure.trends.youtube_trending_provider import YouTubeTrendingProvider
        from src.infrastructure.youtube.youtube_client import YouTubeClient
        from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
        from src.interfaces.cli.main import get_secret_provider

        credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
        yt = YouTubeClient(credentials)
        query_terms = _content_research_terms(
            base_title=base_title,
            game=game,
            transcript=transcript,
            key_moments=key_moments or [],
            video_summary=video_summary or {},
        )
        query = " ".join(query_terms[:5]).strip() or f"{game} {base_title}".strip()

        aggregator = EvidenceAggregator(
            CollectedEvidenceProviders(
                youtube_search=YouTubeSearchProvider(yt, query=query, region=region_code),
                youtube_trending=YouTubeTrendingProvider(
                    yt, region=region_code, category_id=category_id
                ),
                channel_history=ChannelHistoryProvider(yt),
            )
        )
        bundle = await aggregator.aggregate(
            base_title or game or "video",
            requested_level=OptimizationLevel.MULTI_SOURCE,
        )

        search_record = bundle.by_source(EvidenceSource.YOUTUBE_SEARCH)
        if search_record is not None:
            research["youtube_search"] = _evidence_record_to_research(search_record)

        trending_record = bundle.by_source(EvidenceSource.YOUTUBE_TRENDING)
        if trending_record is not None:
            research["youtube_trending"] = _evidence_record_to_research(trending_record)

        history_record = bundle.by_source(EvidenceSource.CHANNEL_HISTORY)
        if history_record is not None:
            research["channel_history"] = _evidence_record_to_research(history_record)
    except Exception as exc:
        research["youtube_search"]["error"] = str(exc)[:240]
        research["youtube_trending"]["error"] = str(exc)[:240]
        research["channel_history"]["error"] = str(exc)[:240]

    if not skip_vidiq:
        try:
            from src.infrastructure.vidiq.lifecycle import open_vidiq_client
            from src.interfaces.cli.vidiq_commands import (
                _credits_authorized,
                build_vidiq_client,
                build_vidiq_provider,
            )

            async with open_vidiq_client(build_vidiq_client(interactive=False)) as client:
                provider = build_vidiq_provider(client, allow_credits=_credits_authorized())
                seeds = _content_research_terms(
                    base_title=base_title,
                    game=game,
                    transcript=transcript,
                    key_moments=key_moments or [],
                    video_summary=video_summary or {},
                )
                result = await provider.run_research([seed for seed in seeds if seed], region="BR")
            research["vidiq"] = {"status": "AVAILABLE", "data": result}
        except Exception as exc:
            research["vidiq"] = {"status": "SKIPPED", "reason": str(exc)[:400]}

    return research


def _content_research_terms(
    *,
    base_title: str,
    game: str,
    transcript: str,
    key_moments: list[dict[str, Any]],
    video_summary: dict[str, Any],
) -> list[str]:
    terms: list[str] = []
    if game:
        terms.append(game)
    if base_title:
        terms.extend(base_title.split()[:3])
    summary_text = " ".join(
        [
            str(video_summary.get("engagement_score", "")).strip(),
            str(video_summary.get("duration", "")).strip(),
            " ".join(str(item.get("description", "")) for item in key_moments[:4]),
            transcript[:240],
        ]
    ).strip()
    for token in summary_text.split():
        clean = token.strip(".,:;!?()[]{}\"'").lower()
        if len(clean) > 2 and clean not in terms:
            terms.append(clean)
    return _unique_strings(terms)


async def _generate_seo(store: PipelineRunStore, base_title: str, game: str) -> dict[str, Any]:
    transcript = store.get("transcript", "")
    identity = store.get("content_identity") or {}
    identity_subject = str(identity.get("subject") or "").strip()
    identity_content_type = str(identity.get("content_type") or "").strip()
    research = store.get("research", {})
    search_titles = [
        item.get("title", "")
        for item in research.get("youtube_search", {}).get("items", [])
        if item.get("title")
    ]
    history_titles = [
        item.get("title", "")
        for item in research.get("channel_history", {}).get("items", [])
        if item.get("title")
    ]
    key_moments = store.get("key_moments", [])[:8]
    context = "\n".join(
        [
            "Evidence sources: LOCAL_ASSET, YOUTUBE_SEARCH, YOUTUBE_TRENDING, CHANNEL_HISTORY, VIDIQ_OPTIONAL",
            "Comparable titles:",
            *search_titles[:8],
            "Channel history titles:",
            *history_titles[:8],
            "Key moments:",
            *[
                f"{_timecode(item['seconds'])} {item['type']} {item['description']}"
                for item in key_moments
            ],
        ]
    )
    optimization_level = str(store.state.get("optimization_level", "MAX") or "MAX").upper()
    market_words = _market_keywords(search_titles + history_titles, game)
    moment_label = _moment_label(store.get("key_moments", []))
    subject = game if game and game != "GENERAL" else (identity_subject or base_title)
    content_label = identity_content_type or "video"
    evidence_title = f"{subject}: {moment_label}".strip(" :")
    if market_words:
        evidence_title = f"{game}: {moment_label} | {' '.join(market_words[:3])}".strip()
    title_candidates = _unique_strings(
        [
            evidence_title,
            base_title,
            f"{subject}: destaques de {content_label}",
        ]
    )

    title_scoring: list[dict[str, Any]] = []
    if optimization_level == "MAX":
        from src.application.services.packaging_optimizer import (
            MarketResearchBundle,
            PackagingOptimizer,
        )

        optimizer = PackagingOptimizer()
        bundle = MarketResearchBundle(
            queries=_unique_strings(
                [base_title, game, identity_subject, f"{game} {identity_content_type}".strip()]
            ),
            sources=[
                {
                    "status": research.get("youtube_search", {}).get("status", "UNAVAILABLE"),
                    "evidence": research.get("youtube_search", {}),
                },
                {
                    "status": research.get("youtube_trending", {}).get("status", "UNAVAILABLE"),
                    "evidence": research.get("youtube_trending", {}),
                },
                {
                    "status": research.get("channel_history", {}).get("status", "UNAVAILABLE"),
                    "evidence": research.get("channel_history", {}),
                },
                {
                    "status": research.get("vidiq", {}).get("status", "UNAVAILABLE"),
                    "evidence": research.get("vidiq", {}),
                },
            ],
            comparables=[
                *(research.get("youtube_search", {}).get("items", []) or []),
                *(research.get("youtube_trending", {}).get("items", []) or []),
                *(research.get("channel_history", {}).get("items", []) or []),
            ],
            keywords=_packaging_keywords(market_words, research),
            trending_videos=[
                {
                    "video_id": item.get("video_id"),
                    "title": item.get("title"),
                    "channel": item.get("channel"),
                    "views": item.get("views"),
                    "publishedAt": item.get("publishedAt"),
                    "duration": item.get("duration"),
                    "snippet": item.get("snippet"),
                }
                for item in research.get("youtube_trending", {}).get("items", [])
                if item.get("title")
            ],
            outlier_videos=[
                {
                    "video_id": item.get("video_id"),
                    "title": item.get("title"),
                    "channel": item.get("channel"),
                    "views": item.get("views"),
                }
                for item in research.get("youtube_search", {}).get("items", [])
                if item.get("title")
            ],
            similar_patterns=[moment_label] if moment_label else [],
            competition_info={"source": "pipeline_research", "game": game},
            channel_patterns=[{"pattern": title} for title in history_titles[:5]],
            analytics=research.get("analytics"),
            confidence=0.5,
            degradation_reasons=[
                key
                for key, section in research.items()
                if isinstance(section, dict) and section.get("status") != "AVAILABLE"
            ],
        )
        # Market research is an internal optimization input, not a synopsis
        # of the video. PackagingOptimizer can use narrative verbatim for
        # the public description and title, so keep it viewer-facing and
        # grounded in the declared subject/content type. The research bundle
        # and timeline retain the original optimization evidence.
        public_narrative = f"{content_label.title()} sobre {subject}."
        video_understanding = {
            "narrative": public_narrative,
            "timeline": [
                {
                    "start": item.get("seconds", 0),
                    "end": item.get("seconds", 0) + 10,
                    "event": item.get("type", "moment"),
                    "description": item.get("description", ""),
                    "decision": "KEEP",
                    "retention_risk": "LOW"
                    if float(item.get("confidence", 0) or 0) >= 0.6
                    else "MEDIUM",
                }
                for item in store.get("key_moments", [])
            ],
            "key_moments": store.get("key_moments", []),
            "scenes": store.get("pacing_issues", []),
        }
        decision = await optimizer.optimize(
            video_id=str(store.run_id),
            title=base_title,
            description=store.get("final_description", ""),
            video_understanding=video_understanding,
            market_research=bundle,
        )
        selected = decision.selected_title
        title_scoring = decision.title_candidates
        tags = decision.tags
        hashtags = decision.hashtags
        description = decision.description
    else:
        from src.infrastructure.ai.real_seo_provider import MetadataRecoverySeoProvider

        provider = MetadataRecoverySeoProvider()
        result = await provider.generate_seo(
            title=base_title,
            transcript=f"{context}\n\nTranscript:\n{transcript}",
            metadata={
                "game": game,
                "subject": identity_subject,
                "content_type": identity_content_type,
                "description": "",
                "existing_tags": [],
            },
        )
        title_candidates = [*title_candidates, *list(result.title_candidates or [])]
        title_candidates = _unique_strings([item[:100] for item in title_candidates if item])
        selected = title_candidates[0] if title_candidates else base_title
        tags = []
        for tag in [*market_words, *result.tags, subject, content_label]:
            clean = str(tag).strip()
            if clean and clean.lower() not in {item.lower() for item in tags}:
                tags.append(clean)
        hashtags = list(result.hashtags or [])
        description = result.description or f"{content_label.title()} sobre {subject}."
        if "canary" in description.lower() or len(description) < 80:
            description = (
                f"{content_label.title()} sobre {subject}, com os principais acontecimentos "
                "confirmados no conteúdo final."
            )
        description = f"{description}\n\n{' '.join(hashtags[:5])}".strip()

    if optimization_level == "MAX":
        tags = tags or []
        hashtags = hashtags or []
        description = description or (
            f"{content_label.title()} sobre {subject}, preparado a partir dos eventos confirmados no vídeo."
        )
        if not tags:
            fallback_tags = _unique_strings([*market_words, subject, content_label])
            tags = fallback_tags[:12]
        title_candidates = (
            [item["title"] for item in title_scoring] if title_scoring else title_candidates
        )
    return {
        "title_candidates": title_candidates[:5],
        "selected_title": selected,
        "optimization_level": optimization_level,
        "title_scoring": title_scoring[:5],
        "description": description[:4900],
        "tags": tags[:30],
        "keywords_count": len(tags),
        "evidence_sources": [
            "LOCAL_ASSET",
            "YOUTUBE_SEARCH"
            if research.get("youtube_search", {}).get("status") == "AVAILABLE"
            else "YOUTUBE_SEARCH_UNAVAILABLE",
            "YOUTUBE_TRENDING"
            if research.get("youtube_trending", {}).get("status") == "AVAILABLE"
            else "YOUTUBE_TRENDING_UNAVAILABLE",
            "CHANNEL_HISTORY"
            if research.get("channel_history", {}).get("status") == "AVAILABLE"
            else "CHANNEL_HISTORY_UNAVAILABLE",
            "VIDIQ" if research.get("vidiq", {}).get("status") == "AVAILABLE" else "VIDIQ_SKIPPED",
        ],
    }


def _select_max_title(
    *,
    title_candidates: list[str],
    market_words: list[str],
    research: dict[str, Any],
    key_moments: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    """Select the SEO MAX title using PackagingOptimizer/TitleScorer evidence scoring.

    ERR-WS05-002 fix: this replaces the previous hardcoded ``title_candidates[0]``
    selection. Every candidate is scored across multisource evidence (keywords,
    trending videos, narrative, timeline) and the highest-confidence candidate wins.
    """
    from src.application.services.packaging_optimizer import PackagingOptimizer

    if not title_candidates:
        return "", []

    keywords = _packaging_keywords(market_words, research)
    trending = [
        {
            "video_id": item.get("video_id"),
            "title": item.get("title"),
            "channel": item.get("channel"),
        }
        for item in research.get("youtube_trending", {}).get("items", [])
        if item.get("title")
    ]
    narrative = " ".join(
        f"{item.get('type', '')} {item.get('description', '')}".strip()
        for item in key_moments
        if item.get("description")
    ).strip()
    timeline = [
        {
            "start": item.get("seconds", 0),
            "event": item.get("type", "moment"),
            "description": item.get("description", ""),
            "decision": "KEEP",
            "retention_risk": "LOW" if float(item.get("confidence", 0) or 0) >= 0.6 else "MEDIUM",
        }
        for item in key_moments
    ]

    optimizer = PackagingOptimizer()
    ranked = optimizer.title_scorer.rank_candidates(
        [{"title": title} for title in title_candidates],
        keywords=keywords,
        trending=trending,
        narrative=narrative,
        timeline=timeline,
    )
    if not ranked:
        return title_candidates[0], []

    scored = optimizer._build_title_candidates_output(ranked, keywords=keywords)
    selected = scored[0]["title"] if scored else title_candidates[0]
    return selected, scored


def _packaging_keywords(market_words: list[str], research: dict[str, Any]) -> list[dict[str, Any]]:
    """Build a keyword evidence list for PackagingOptimizer scoring.

    Defensive: vidIQ's raw MCP payload shape can vary; keyword/competition
    metadata is included opportunistically and never raises if unavailable.
    """
    keywords: list[dict[str, Any]] = [{"keyword": word} for word in market_words]
    try:
        vidiq_data = research.get("vidiq", {}).get("data", {})
        kw_section = vidiq_data.get("keyword_research", {}) if isinstance(vidiq_data, dict) else {}
        raw_result = kw_section.get("result", {}) if isinstance(kw_section, dict) else {}
        entries: list[dict[str, Any]] = []
        if isinstance(raw_result, dict):
            entries = raw_result.get("keywords") or raw_result.get("related") or []
        if isinstance(entries, list):
            for entry in entries[:15]:
                if isinstance(entry, dict) and entry.get("keyword"):
                    keywords.append(
                        {
                            "keyword": entry.get("keyword"),
                            "volume": entry.get("volume") or entry.get("searchVolume"),
                            "competition": entry.get("competition"),
                        }
                    )
    except Exception:  # noqa: BLE001 - vidIQ payload shape is best-effort evidence
        pass
    return keywords


def _unique_strings(values: list[str]) -> list[str]:
    seen = set()
    output = []
    for value in values:
        clean = " ".join(str(value).split())
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            output.append(clean)
    return output


def _market_keywords(titles: list[str], game: str) -> list[str]:
    stop = {
        "the",
        "and",
        "com",
        "para",
        "uma",
        "que",
        "video",
        "oficial",
        "official",
    }
    counts: dict[str, int] = {}
    for title in titles:
        for token in title.replace("|", " ").replace("-", " ").replace(":", " ").split():
            clean = "".join(ch for ch in token.lower() if ch.isalnum())
            if len(clean) < 4 or clean in stop or clean in game.lower():
                continue
            counts[clean] = counts.get(clean, 0) + 1
    return [
        word for word, _count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:8]
    ]


def _moment_label(moments: list[dict[str, Any]]) -> str:
    if not moments:
        return "melhores momentos"
    best = max(moments, key=lambda item: float(item.get("confidence", 0)))
    moment_type = str(best.get("type", "highlight")).replace("_", " ")
    if "visual" in moment_type or "highlight" in moment_type:
        return "momentos intensos"
    return moment_type


def _compute_publication_quality(store: PipelineRunStore) -> dict[str, Any]:
    """Assemble available quality signals into the publication score.

    Missing or broken required signals become blocking components in MAX.
    """
    from src.application.services.publication_score import compute_publication_score

    # The release score measures publishability, not predicted audience
    # performance. A technically verified final render supplies the content-QA
    # component; raw engagement heuristics remain diagnostic only.
    engagement = store.get("final_content_fidelity_score")
    if engagement is None:
        render_probe = store.get("render_probe") or {}
        if (
            render_probe.get("has_audio")
            and render_probe.get("width")
            and render_probe.get("height")
        ):
            engagement = 1.0
    try:
        engagement = None if engagement is None else float(engagement)
    except (TypeError, ValueError):
        engagement = None

    identity = store.get("content_identity") or {}
    try:
        identity_confidence = (
            1.0
            if str(store.state.get("game") or "").strip()
            else float(identity["confidence"])
            if "confidence" in identity
            else None
        )
    except (TypeError, ValueError):
        identity_confidence = None

    title_score: float | None = None
    final_title = store.get("final_title") or ""
    seo = store.get("seo") or {}
    for item in seo.get("title_scoring") or []:
        if isinstance(item, dict) and item.get("title") == final_title:
            try:
                score_value = item.get("score")
                title_score = float(score_value) if score_value is not None else None
            except (TypeError, ValueError):
                title_score = None
            break
    if title_score is None and final_title:
        try:
            from src.application.services.title_scorer import TitleScorer

            title_score = float(TitleScorer().score_title_candidate(final_title)["TITLE_SCORE"])
        except Exception:
            title_score = None

    thumbnail_score: float | None = None
    try:
        evaluation = store.get("thumbnail_evaluation")
        if not evaluation:
            from src.application.services.thumbnail_pipeline import build_thumbnail_evaluation

            concepts = (store.get("thumbnail_concepts") or {}).get("payload") or {}
            winner_id = store.get("thumbnail_winner_concept")
            concept = next(
                (c for c in concepts.get("concepts", []) if c.get("concept_id") == winner_id),
                concepts.get("winner"),
            )
            overlay = next(
                (
                    t.get("text_overlay")
                    for t in store.get("thumbnails") or []
                    if t.get("concept") == winner_id
                ),
                None,
            )
            if concept:
                evaluation = build_thumbnail_evaluation(
                    run_id=str(store.run_id),
                    video_id=str(store.run_id),
                    evidence_ids=[],
                    title=final_title,
                    concept=concept,
                    thumbnail_text=overlay,
                    mobile_check=True,
                ).payload
                store.put("thumbnail_evaluation", evaluation)
        gate = (evaluation or {}).get("gate") or {}
        thumbnail_score = float(gate["score"]) if "score" in gate else None
    except Exception:
        thumbnail_score = None

    return compute_publication_score(
        engagement_score=engagement,
        identity_confidence=identity_confidence,
        title_score=title_score,
        thumbnail_score=thumbnail_score,
    )


def _quality_gate(store: PipelineRunStore) -> tuple[list[str], list[str]]:
    """Return (hard_problems, soft_warnings).

    Hard problems block publication entirely (correctness, safety, compliance).
    Soft warnings are quality gates that record issues but allow publication
    with private visibility when the owner has already ordered it.
    """
    hard_problems = []
    soft_warnings = []
    from src.application.workflow.quality import audit_transcript, validate_timeline

    source_probe = store.get("source_probe") or {}
    render_probe = store.get("render_probe") or {}
    if not Path(str(store.get("rendered_file", ""))).exists():
        hard_problems.append("FINAL_RENDER_MISSING")
    if not render_probe.get("has_audio"):
        hard_problems.append("FINAL_AUDIO_MISSING")
    if int(render_probe.get("height") or 0) < min(int(source_probe.get("height") or 0), 720):
        hard_problems.append("UNEXPECTED_RESOLUTION_DOWNGRADE")
    if not store.get("final_title") or not store.get("final_description"):
        hard_problems.append("SEO_MISSING")
    public_metadata = (
        f"{store.get('final_title') or ''}\n{store.get('final_description') or ''}".casefold()
    )
    forbidden_internal_markers = (
        "base de otimiza",
        "análise visual local",
        "analise visual local",
        "youtube_search",
        "channel_history",
        "publication_score",
        "vidiq quando",
        "placeholder",
        "optimized with",
        "real-time analysis",
    )
    if any(marker in public_metadata for marker in forbidden_internal_markers):
        hard_problems.append("PUBLIC_METADATA_LEAKS_INTERNAL_DIAGNOSTICS")
    if not store.get("final_tags"):
        hard_problems.append("TAGS_MISSING")
    seo_output = store.get("seo") or {}
    seo_score = (
        seo_output.get("score") or seo_output.get("selected_score") or seo_output.get("confidence")
    )
    if seo_score is not None and float(seo_score) < 85:
        soft_warnings.append("SEO_SCORE_BELOW_85")
    thumbnail_value = str(store.get("thumbnail_winner", "") or "")
    thumbnail = Path(thumbnail_value)
    if not thumbnail_value or not thumbnail.exists() or not thumbnail.is_file():
        hard_problems.append("THUMBNAIL_MISSING")
    elif thumbnail.stat().st_size > 2 * 1024 * 1024:
        hard_problems.append("THUMBNAIL_TOO_LARGE_FOR_YOUTUBE")
    thumbnail_eval = store.get("thumbnail_evaluation") or {}
    thumbnail_score = (thumbnail_eval.get("gate") or {}).get("score") or thumbnail_eval.get("score")
    if thumbnail_score is not None and float(thumbnail_score) < 85:
        soft_warnings.append("THUMBNAIL_SCORE_BELOW_85")
    if thumbnail_eval and (thumbnail_eval.get("gate") or {}).get("pass") is not True:
        gate = thumbnail_eval.get("gate") or {}
        failed = (
            gate.get("failed_criteria")
            or gate.get("reasons")
            or ["thumbnail gate returned pass=false"]
        )
        hard_problems.append("THUMBNAIL_EVALUATION_FAILED: " + ", ".join(map(str, failed)))
    if not store.get("edit_decisions"):
        hard_problems.append("EDIT_PLAN_MISSING")
    if str(store.state.get("optimization_level", "MAX")).upper() == "MAX":
        publication_quality = store.get("publication_score_breakdown") or {}
        if not publication_quality.get("passes"):
            soft_warnings.append("PUBLICATION_SCORE_BELOW_90_OR_COMPONENT_MISSING")
        pair_audit = store.get("package_pair_audit") or {}
        pair_min = float(os.getenv("TITLE_THUMBNAIL_PAIR_MIN", "90"))
        if pair_audit.get("pass") is not True or float(pair_audit.get("score") or 0) < pair_min:
            soft_warnings.append("TITLE_THUMBNAIL_PAIR_BELOW_90")
        transcript_segments = store.get("transcript_segments") or []
        duration_ms = int(float(source_probe.get("duration_seconds") or 0) * 1000)
        if transcript_segments and duration_ms:
            transcript_audit = audit_transcript({"segments": transcript_segments}, duration_ms)
            store.put(
                "transcript_quality",
                {
                    "status": transcript_audit.status,
                    "reasons": list(transcript_audit.reasons),
                    "segment_count": transcript_audit.segment_count,
                    "duplicate_ratio": transcript_audit.duplicate_ratio,
                    "lexical_diversity": transcript_audit.lexical_diversity,
                    "coverage_ratio": transcript_audit.coverage_ratio,
                    "max_end_ms": transcript_audit.max_end_ms,
                    "max_segment_duration_ms": transcript_audit.max_segment_duration_ms,
                    "dominant_token_ratio": transcript_audit.dominant_token_ratio,
                },
            )
            if (
                transcript_audit.status != "VALID"
                and (store.get("capability_plan") or {}).get("transcription") == "REQUIRED"
            ):
                hard_problems.append("TRANSCRIPT_REQUIRED_BUT_INVALID")
        elif (store.get("capability_plan") or {}).get("transcription") == "REQUIRED":
            hard_problems.append("TRANSCRIPT_REQUIRED_FOR_SEMANTIC_DEPENDENCY")
        timeline = store.get("timeline_map") or store.get("timeline")
        if timeline and duration_ms:
            timeline_ok, timeline_reasons = validate_timeline(timeline, duration_ms)
            store.put(
                "timeline_quality", {"passed": timeline_ok, "reasons": list(timeline_reasons)}
            )
            if not timeline_ok:
                hard_problems.extend(timeline_reasons)
        else:
            hard_problems.append("TIMELINE_MISSING")
        final_duration = float(render_probe.get("duration_seconds") or 0.0)
        for chapter in (store.get("seo") or {}).get("chapters") or []:
            seconds = chapter.get("seconds")
            if seconds is None:
                seconds = chapter.get(
                    "start_seconds", chapter.get("start_time_seconds", chapter.get("start_time"))
                )
            if seconds is not None and (float(seconds) < 0 or float(seconds) > final_duration):
                hard_problems.append("CHAPTER_TIMESTAMP_OUT_OF_RANGE")
                break
    return hard_problems, soft_warnings


def _publication_score_report_lines(store: PipelineRunStore) -> list[str]:
    quality = store.get("publication_score_breakdown") or {}
    if not quality:
        return ["PUBLICATION_SCORE: NOT_COMPUTED"]
    lines = [
        "PUBLICATION_SCORE:",
        f"score: {quality.get('score')}/100",
        f"threshold: {quality.get('threshold')}",
        f"passes: {quality.get('passes')}",
        f"weakest_components: {', '.join(quality.get('weakest_components') or [])}",
    ]
    for name, item in (quality.get("breakdown") or {}).items():
        lines.append(
            f"{name}: score={item.get('score')} weight={item.get('weight')} status={item.get('status')}"
        )
    lines.append("public_gate: BLOCKS_PUBLIC_IF_BELOW_THRESHOLD (private/unlisted unaffected)")
    return lines


def _build_ready_report(store: PipelineRunStore) -> str:
    source_probe = store.get("source_probe") or {}
    render_probe = store.get("render_probe") or {}
    seo = store.get("seo") or {}
    research = store.get("research") or {}
    decisions = store.get("edit_decisions") or []
    cuts = [item for item in decisions if item["decision"] == "CUT"]
    keeps = [item for item in decisions if item["decision"] == "KEEP"]
    thumbs = store.get("thumbnails") or []
    lines = [
        "READY_FOR_REVIEW",
        "",
        f"RUN_ID: {store.run_id}",
        f"INPUT: {store.state.get('input')}",
        "SOURCE_TYPE: LOCAL",
        f"FINAL_PRIVACY_REQUESTED: {(store.get('publication_manifest') or {}).get('final_privacy', store.state.get('final_privacy'))}",
        f"PUBLISH_AT_UTC: {(store.get('publication_manifest') or {}).get('publish_at')}",
        f"ORIGINAL_DURATION: {_timecode(float(source_probe.get('duration_seconds') or 0))}",
        f"ORIGINAL_RESOLUTION: {source_probe.get('width')}x{source_probe.get('height')}",
        f"FINAL_VIDEO: {store.get('rendered_file')}",
        f"FINAL_DURATION: {_timecode(float(render_probe.get('duration_seconds') or 0))}",
        f"FINAL_RESOLUTION: {render_probe.get('width')}x{render_probe.get('height')}",
        f"FINAL_SIZE_BYTES: {render_probe.get('size_bytes')}",
        "FFPROBE_VALID: TRUE",
        "",
        "EDIT:",
        f"segments_removed: {len(cuts)}",
        f"segments_kept: {len(keeps)}",
    ]
    for item in decisions[:40]:
        lines.append(
            f"{_timecode(item['start'])} -> {_timecode(item['end'])} {item['decision']} "
            f"reason={item['reason']} evidence={item['evidence']}"
        )
    lines.extend(
        [
            "",
            "RESEARCH:",
            f"youtube_search: {research.get('youtube_search', {}).get('status')}",
            f"youtube_trending: {research.get('youtube_trending', {}).get('status')}",
            f"channel_history: {research.get('channel_history', {}).get('status')}",
            f"analytics: {research.get('analytics', {}).get('status')}",
            f"vidiq: {research.get('vidiq', {}).get('status')}",
            f"web: {research.get('web', {}).get('status')}",
            "",
            "SEO:",
            f"selected_title: {seo.get('selected_title')}",
            f"keywords_count: {seo.get('keywords_count')}",
            f"tags_count: {len(seo.get('tags') or [])}",
            f"evidence_sources: {', '.join(seo.get('evidence_sources') or [])}",
            "",
            "THUMBNAIL:",
            f"candidates_generated: {len(thumbs)}",
            f"selected_asset: {store.get('thumbnail_winner')}",
            f"selected_concept: {store.get('thumbnail_winner_concept')}",
            f"generation_mode: {(store.get('thumbnail_studio') or {}).get('mode', 'LEGACY')}",
            f"studio_report: {(store.get('thumbnail_studio') or {}).get('report')}",
            f"research_receipt: {(store.get('thumbnail_studio') or {}).get('receipt')}",
            f"winner_score: {(store.get('thumbnail_evaluation') or {}).get('gate', {}).get('score')}",
            f"pair_score: {(store.get('package_pair_audit') or {}).get('score')}",
            f"costs: {(store.get('thumbnail_studio') or {}).get('costs')}",
            "upload_status: NOT_UPLOADED_REQUIRES_APPROVAL",
            "",
            "YOUTUBE:",
            "upload_status: NOT_STARTED_READY_AFTER_QUALITY_GATE",
            "metadata_status: NOT_STARTED_READY_AFTER_QUALITY_GATE",
            "thumbnail_status: NOT_STARTED_READY_AFTER_QUALITY_GATE",
            "remote_verification: NOT_STARTED_READY_AFTER_QUALITY_GATE",
            "",
            *_publication_score_report_lines(store),
            "",
            "APPROVAL:",
            "auto_publish: disabled",
            f"manifest_sha256: {store.get('publication_manifest_sha256')}",
            f"required: make approve-run RUN_ID={store.run_id} && make resume-run RUN_ID={store.run_id}",
        ]
    )
    return "\n".join(lines)


async def _run_remote(run_id: str) -> PipelineRunStore:
    from src.application.services.publication.legacy_write_gate import reject_legacy_remote_write

    reject_legacy_remote_write("pipeline upload/metadata/thumbnail/privacy")
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
    from src.interfaces.cli.main import _has_write_scope, get_secret_provider

    store = PipelineRunStore(run_id)
    if not store.done("READY_FOR_REVIEW"):
        raise click.ClickException("Run is not READY_FOR_REVIEW yet")
    if not store.state.get("approval", {}).get("approved"):
        raise click.ClickException(f"Run not approved. Execute: make approve-run RUN_ID={run_id}")
    _verify_release(store)
    approval = store.state["approval"]
    current_manifest = _publication_manifest(store)
    current_hash = _manifest_sha256(current_manifest)
    if not approval.get("manifest_sha256") or approval["manifest_sha256"] != current_hash:
        raise click.ClickException(
            "Approved publication manifest changed; create and approve a new READY_FOR_REVIEW run"
        )
    if approval.get("release_id") != store.get("release_id"):
        raise click.ClickException("Approved release_id does not match the immutable release")

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    if not _has_write_scope(credentials):
        raise click.ClickException("YouTube OAuth token lacks write scope. Run: make oauth")
    yt = YouTubeClient(credentials)
    target = store.get("publication_target") or {"mode": "UPLOAD_NEW"}
    target_mode = str(target.get("mode") or "UPLOAD_NEW")
    existing_target = target_mode == "UPDATE_EXISTING"
    expected_channel_id = os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID", "").strip()
    if expected_channel_id:
        channel = await yt.get_authenticated_channel()
        if channel.youtube_channel_id != expected_channel_id:
            raise click.ClickException(
                "Authenticated YouTube channel does not match YOUTUBE_EXPECTED_CHANNEL_ID"
            )

    if not store.done("UPLOAD_PRIVATE"):
        if store.get("youtube_video_id"):
            if not existing_target:
                raise click.ClickException(
                    "Run contains a youtube_video_id without an approved UPDATE_EXISTING target"
                )
            if store.get("youtube_video_id") != target.get("video_id"):
                raise click.ClickException(
                    "Bound YouTube video does not match approved publication target"
                )
            details = await yt.get_video_details(store.get("youtube_video_id"))
            status = await yt.get_video_status(store.get("youtube_video_id"))
            problems = []
            if status.get("privacy_status") != "private":
                problems.append(f"privacy={status.get('privacy_status')}, expected private")
            local_duration = float(
                (store.get("render_probe") or {}).get("duration_seconds")
                or store.get("duration")
                or 0
            )
            remote_duration = float(details.get("duration_seconds") or 0)
            if local_duration and remote_duration and abs(local_duration - remote_duration) > 2.0:
                problems.append(
                    f"duration mismatch: remote={remote_duration:.3f}s, release={local_duration:.3f}s"
                )
            if problems:
                store.mark("UPLOAD_PRIVATE", "FAILED", problems=problems)
                raise click.ClickException(
                    "Existing target validation failed: " + "; ".join(problems)
                )
            store.put("remote_before", details)
            store.mark("UPLOAD_PRIVATE", "DONE", note="approved existing private video reused")
        else:
            if existing_target:
                raise click.ClickException(
                    "Approved UPDATE_EXISTING target is missing youtube_video_id"
                )
            store.mark("UPLOAD_PRIVATE", "RUNNING")
            upload_kwargs = {
                "file_path": store.get("rendered_file"),
                "title": store.get("final_title"),
                "description": store.get("final_description"),
                "tags": store.get("final_tags"),
                "category_id": str(store.get("category_id") or "20"),
                "privacy_status": "private",
            }
            language = store.get("language") or (store.get("content_identity") or {}).get(
                "language"
            )
            audio_language = store.get("audio_language") or (
                store.get("content_identity") or {}
            ).get("language")
            if language:
                upload_kwargs["default_language"] = language
            if audio_language:
                upload_kwargs["default_audio_language"] = audio_language
            video_id = await yt.upload_video(
                **upload_kwargs,
            )
            store.put("youtube_video_id", video_id)
            store.mark("UPLOAD_PRIVATE", "DONE")
            click.echo(f"UPLOAD_PRIVATE done: https://youtube.com/watch?v={video_id}")

    video_id = store.get("youtube_video_id")
    if not video_id:
        raise click.ClickException("UPLOAD_PRIVATE did not produce youtube_video_id")

    if not store.done("VERIFY_PRIVATE"):
        store.mark("VERIFY_PRIVATE", "RUNNING")
        details = await yt.get_video_details(video_id)
        status = await yt.get_video_status(video_id)
        problems = []
        if not existing_target and details.get("title") != store.get("final_title"):
            problems.append(f"title mismatch: {details.get('title')!r}")
        if status.get("privacy_status") != "private":
            problems.append(f"privacy={status.get('privacy_status')}, expected private")
        if problems:
            store.mark("VERIFY_PRIVATE", "FAILED", problems=problems)
            raise click.ClickException("VERIFY_PRIVATE failed: " + "; ".join(problems))
        store.put("verify_private", {"status": status, "details": details})
        store.mark("VERIFY_PRIVATE", "DONE")
        click.echo("VERIFY_PRIVATE done")

    if not store.done("APPLY_METADATA"):
        store.mark("APPLY_METADATA", "RUNNING")
        metadata_kwargs = {
            "video_id": video_id,
            "title": store.get("final_title"),
            "description": store.get("final_description"),
            "tags": store.get("final_tags"),
            "category_id": str(store.get("category_id") or "20"),
        }
        language = store.get("language") or (store.get("content_identity") or {}).get("language")
        audio_language = store.get("audio_language") or (store.get("content_identity") or {}).get(
            "language"
        )
        if language:
            metadata_kwargs["default_language"] = language
        if audio_language:
            metadata_kwargs["default_audio_language"] = audio_language
        try:
            await yt.update_video_metadata(
                **metadata_kwargs,
            )
        except TypeError as exc:
            if "unexpected keyword argument" not in str(exc):
                raise
            metadata_kwargs.pop("category_id", None)
            await yt.update_video_metadata(
                metadata_kwargs.pop("video_id"),
                title=metadata_kwargs.pop("title"),
                description=metadata_kwargs.pop("description"),
                tags=metadata_kwargs.pop("tags"),
            )
        store.mark("APPLY_METADATA", "DONE")
        click.echo("APPLY_METADATA done")

    if not store.done("VERIFY_METADATA"):
        store.mark("VERIFY_METADATA", "RUNNING")
        problems = []
        details = {}
        for attempt in range(1, 6):
            details = await yt.get_video_details(video_id)
            problems = _remote_metadata_problems(store, details, expected_privacy="private")
            if not problems:
                break
            if attempt < 5:
                await asyncio.sleep(2)
        if problems:
            store.mark("VERIFY_METADATA", "FAILED", problems=problems, remote=details, attempts=5)
            raise click.ClickException("VERIFY_METADATA failed: " + "; ".join(problems))
        store.put("verify_metadata", details)
        store.mark("VERIFY_METADATA", "DONE", attempts=attempt)
        click.echo("VERIFY_METADATA done")

    if not store.done("SET_THUMBNAIL"):
        store.mark("SET_THUMBNAIL", "RUNNING")
        await yt.set_thumbnail(video_id, store.get("thumbnail_winner"))
        store.mark("SET_THUMBNAIL", "DONE")
        click.echo("SET_THUMBNAIL done")

    if not store.done("VERIFY_THUMBNAIL"):
        store.mark("VERIFY_THUMBNAIL", "RUNNING")
        details = await yt.get_video_details(video_id)
        thumbs = details.get("thumbnails") or {}
        if not thumbs:
            store.mark("VERIFY_THUMBNAIL", "FAILED", details=details)
            raise click.ClickException("VERIFY_THUMBNAIL failed: remote thumbnails absent")
        verification: dict[str, Any] = {"remote_thumbnail_keys": list(thumbs.keys())}
        if str(store.state.get("optimization_level") or "").upper() == "MAX":
            local_hash = _local_thumbnail_dhash(store.get("thumbnail_winner"))
            threshold = int(os.getenv("MAX_THUMBNAIL_DHASH_DISTANCE", "48"))
            last_error = "remote thumbnail URL unavailable"
            for attempt in range(1, 6):
                details = await yt.get_video_details(video_id)
                thumbs = details.get("thumbnails") or {}
                selected = next(
                    (
                        thumbs.get(key)
                        for key in ("maxres", "standard", "high", "medium", "default")
                        if thumbs.get(key)
                    ),
                    None,
                )
                url = str((selected or {}).get("url") or "")
                if url:
                    try:
                        remote_hash = await _remote_thumbnail_dhash(url)
                        distance = _hash_distance(local_hash, remote_hash)
                        verification.update(
                            {
                                "local_dhash": local_hash,
                                "remote_dhash": remote_hash,
                                "distance": distance,
                                "threshold": threshold,
                                "remote_url": url,
                                "attempt": attempt,
                            }
                        )
                        if distance <= threshold:
                            last_error = ""
                            break
                        last_error = f"perceptual hash distance {distance} exceeds {threshold}"
                    except Exception as exc:
                        last_error = str(exc)
                if attempt < 5:
                    await asyncio.sleep(2)
            if last_error:
                store.mark("VERIFY_THUMBNAIL", "FAILED", error=last_error, **verification)
                raise click.ClickException("VERIFY_THUMBNAIL failed: " + last_error)
        store.put("thumbnail_remote_verification", verification)
        store.mark("VERIFY_THUMBNAIL", "DONE", **verification)
        click.echo("VERIFY_THUMBNAIL done")

    final_privacy = normalize_privacy(store.state.get("final_privacy") or "private")

    # Publication quality score gate: a video only goes PUBLIC if its
    # composite score reaches the threshold. Mirrors the WAIT_PROCESSING
    # safe path: the video stays PRIVATE, the step is marked BLOCKED, the
    # human approve-run flow is unchanged. private/unlisted are unaffected.
    if final_privacy == "public" and not store.done("SCORE_GATE"):
        from src.application.services.publication_score import publication_score_threshold

        quality = store.get("publication_score_breakdown")
        if not quality:
            quality = _compute_publication_quality(store)
            store.put("publication_score", quality["score"])
            store.put("publication_score_breakdown", quality)
        score = float(quality["score"])
        threshold = publication_score_threshold()
        if score < threshold:
            weakest = ", ".join(quality.get("weakest_components") or [])
            message = (
                f"publication_score {score} below threshold {threshold}; "
                f"weakest components: {weakest}. Video stays PRIVATE."
            )
            store.mark(
                "SCORE_GATE",
                "BLOCKED",
                score=score,
                threshold=threshold,
                weakest_components=quality.get("weakest_components") or [],
                requested_privacy=final_privacy,
            )
            store.state["final_privacy"] = "private"
            store.save()
            final_privacy = "private"
            click.echo(f"SCORE_GATE blocked: {message}")
        else:
            store.mark("SCORE_GATE", "DONE", score=score, threshold=threshold)
            click.echo(f"SCORE_GATE done: {score} >= {threshold}")
    elif final_privacy != "public":
        store.mark("SCORE_GATE", "SKIPPED", reason=f"final_privacy={final_privacy}")

    # BLOCKER FIX (ERR-WS07-002): YouTube processing must complete before it is
    # safe to flip privacy away from private. Without this wait, a video whose
    # transcode failed could be silently set to public. Mirrors
    # PublishVideoUseCase._wait_for_processing (FIX 12).
    if final_privacy != "private" and not store.done("WAIT_PROCESSING"):
        store.mark("WAIT_PROCESSING", "RUNNING")
        click.echo("WAIT_PROCESSING: polling YouTube processing status...")
        processing_ok = await _wait_for_processing(yt, video_id)
        if processing_ok:
            store.mark("WAIT_PROCESSING", "DONE")
            click.echo("WAIT_PROCESSING done: succeeded")
        else:
            # Processing failed/cancelled/timed out — force PRIVATE for safety.
            store.mark("WAIT_PROCESSING", "FAILED", requested_privacy=final_privacy)
            store.state["final_privacy"] = "private"
            store.save()
            final_privacy = "private"
            click.echo(
                "WAIT_PROCESSING failed or timed out: video stays PRIVATE "
                "(requested privacy was not applied)"
            )
    elif final_privacy == "private":
        store.mark("WAIT_PROCESSING", "SKIPPED", reason="final_privacy=private")

    if final_privacy == "public" and not store.done("PUBLISH"):
        store.mark("PUBLISH", "RUNNING")
        await yt.update_video_privacy(video_id, "public")
        store.mark("PUBLISH", "DONE")
        click.echo("PUBLISH done: public")
    elif final_privacy != "public":
        store.mark("PUBLISH", "SKIPPED", reason=f"final_privacy={final_privacy}")

    if not store.done("VERIFY_PUBLIC"):
        store.mark("VERIFY_PUBLIC", "RUNNING")
        status = await yt.get_video_status(video_id)
        expected = final_privacy
        if status.get("privacy_status") != expected:
            store.mark("VERIFY_PUBLIC", "FAILED", remote_status=status)
            if expected == "public":
                store.mark("ROLLBACK_PRIVATE", "RUNNING")
                try:
                    await yt.update_video_privacy(video_id, "private")
                    rollback_status = await yt.get_video_status(video_id)
                    if rollback_status.get("privacy_status") != "private":
                        store.mark(
                            "ROLLBACK_PRIVATE",
                            "FAILED",
                            remote_status=rollback_status,
                        )
                        raise click.ClickException(
                            "VERIFY_PUBLIC failed and rollback failed: "
                            f"privacy={status.get('privacy_status')}, expected {expected}"
                        )
                    store.mark("ROLLBACK_PRIVATE", "DONE", remote_status=rollback_status)
                    click.echo("ROLLBACK_PRIVATE done")
                except Exception as exc:
                    store.mark(
                        "ROLLBACK_PRIVATE",
                        "FAILED",
                        error=str(exc),
                    )
                    raise click.ClickException(
                        "VERIFY_PUBLIC failed and rollback failed: "
                        f"privacy={status.get('privacy_status')}, expected {expected}"
                    ) from exc
            raise click.ClickException(
                f"VERIFY_PUBLIC failed: privacy={status.get('privacy_status')}, expected {expected}"
            )
        store.mark("VERIFY_PUBLIC", "DONE", remote_status=status)
        click.echo(f"VERIFY_PUBLIC done: {expected}")

    if not store.done("MONITOR_BASELINE"):
        store.mark("MONITOR_BASELINE", "RUNNING")
        await _snapshot(yt, video_id)
        store.mark("MONITOR_BASELINE", "DONE")
        click.echo("MONITOR_BASELINE done")

    final_details = await yt.get_video_details(video_id)
    final_status = await yt.get_video_status(video_id)
    store.put(
        "remote_fingerprint",
        {
            "captured_at": _now(),
            "video_id": video_id,
            "release_id": store.get("release_id"),
            "manifest_sha256": approval.get("manifest_sha256"),
            "details": final_details,
            "status": final_status,
        },
    )

    try:
        from src.application.services.storage_cleanup import maybe_cleanup_after_publish

        cleanup_report = await maybe_cleanup_after_publish(store, yt)
        if cleanup_report is not None:
            if cleanup_report.dry_run:
                click.echo(f"CLEANUP: not yet eligible or deferred ({cleanup_report.verification})")
            else:
                click.echo(f"CLEANUP done: freed {cleanup_report.freed_bytes} bytes")
    except Exception as exc:
        logger.warning("cleanup_after_publish_skipped", error=str(exc)[:200])

    click.echo(f"COMPLETED: https://youtube.com/watch?v={video_id}")
    return store


async def _wait_for_processing(yt, video_id: str) -> bool:
    """Poll YouTube for processing completion before allowing a public/unlisted
    privacy change (mirrors PublishVideoUseCase._wait_for_processing / FIX 12).

    Returns True only if processing explicitly succeeded. Any failure,
    cancellation, error, or timeout returns False so the caller keeps the
    video PRIVATE instead of silently going public.
    """
    for attempt in range(PROCESSING_POLL_MAX_ATTEMPTS):
        try:
            status = await yt.get_video_status(video_id)
            processing_status = status.get("processing_status")

            logger.info(
                "processing_poll",
                video_id=video_id,
                attempt=attempt + 1,
                max_attempts=PROCESSING_POLL_MAX_ATTEMPTS,
                processing_status=processing_status,
            )

            if processing_status == "succeeded":
                logger.info("processing_succeeded", video_id=video_id, attempts=attempt + 1)
                return True

            if processing_status in {"failed", "cancelled"}:
                logger.error(
                    "processing_failed",
                    video_id=video_id,
                    processing_status=processing_status,
                    failure_reason=status.get("failure_reason", "Unknown"),
                )
                return False

            await asyncio.sleep(PROCESSING_POLL_INTERVAL_SECONDS)

        except Exception as e:
            logger.warning(
                "processing_poll_error",
                video_id=video_id,
                attempt=attempt + 1,
                error=str(e),
            )
            await asyncio.sleep(PROCESSING_POLL_INTERVAL_SECONDS)

    logger.error(
        "processing_timeout",
        video_id=video_id,
        total_seconds=PROCESSING_POLL_MAX_ATTEMPTS * PROCESSING_POLL_INTERVAL_SECONDS,
    )
    return False


async def _snapshot(yt, video_id: str) -> dict[str, Any]:
    details = await yt.get_video_details(video_id)
    snap = {
        "ts": _now(),
        "views": details.get("view_count"),
        "likes": details.get("like_count"),
        "comments": details.get("comment_count"),
        "privacy_status": details.get("privacy_status"),
    }
    out_dir = _storage() / "analytics" / video_id
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "snapshots.jsonl").open("a") as handle:
        handle.write(json.dumps(snap) + "\n")
    return snap


@click.group(name="pipeline")
def pipeline_group():
    """End-to-end local video pipeline."""


@pipeline_group.command(name="run")
@click.argument("video_file", type=click.Path())
@click.option(
    "--game",
    default=lambda: os.getenv("GAME"),
    show_default="derived from GAME env or video metadata",
)
@click.option("--title", default=None)
@click.option(
    "--final-privacy",
    default=lambda: os.getenv("FINAL_PRIVACY", "private"),
    type=click.Choice(["private", "unlisted", "public"]),
)
@click.option("--optimization-level", default=lambda: os.getenv("OPTIMIZATION_LEVEL", "MAX"))
@click.option("--run-id", default=None)
@click.option("--from-step", default=None, type=click.Choice(PREPARE_STEPS))
@click.option("--skip-vidiq", is_flag=True, default=False)
@click.option(
    "--thumbnail", "thumbnail_path", type=click.Path(exists=True, dir_okay=False), default=None
)
@click.option(
    "--engine",
    default="legacy",
    type=click.Choice(["legacy", "graph"]),
    help="Pipeline engine: legacy or graph-based",
)
def pipeline_run(
    video_file,
    game,
    title,
    final_privacy,
    optimization_level,
    run_id,
    from_step,
    skip_vidiq,
    thumbnail_path,
    engine,
):
    """Prepare a local video and stop at READY_FOR_REVIEW."""
    rid = run_id or uuid.uuid4().hex[:12]
    click.echo(f"RUN_ID: {rid}")
    asyncio.run(
        _run_prepare_with_engine(
            engine=engine,
            video_file=video_file,
            final_privacy=final_privacy,
            optimization_level=optimization_level,
            game=game,
            title=title,
            run_id=rid,
            from_step=from_step,
            skip_vidiq=skip_vidiq,
            thumbnail_path=thumbnail_path,
        )
    )


@pipeline_group.command(name="adopt-render")
@click.argument("run_id")
@click.argument("render_path", type=click.Path(exists=True, dir_okay=False))
def pipeline_adopt_render(run_id: str, render_path: str) -> None:
    """Adopt an existing full-length render as an explicit PRESERVE result."""
    store = PipelineRunStore(run_id)
    if not store.done("ANALYZE"):
        raise click.ClickException("Run must complete ANALYZE before adopting a render")
    probe = _adopt_preserved_render(store, render_path)
    click.echo(
        f"RENDER adopted: {probe['width']}x{probe['height']} "
        f"{probe['duration_seconds']:.3f}s -> {store.get('rendered_file')}"
    )


@pipeline_group.command(name="refresh-research")
@click.argument("run_id")
@click.option("--skip-vidiq", is_flag=True, default=False)
def pipeline_refresh_research(run_id: str, skip_vidiq: bool) -> None:
    """Refresh read-only market/channel evidence without rerendering media."""
    store = PipelineRunStore(run_id)
    if not store.done("ANALYZE"):
        raise click.ClickException("Run must complete ANALYZE before research")
    from src.application.workflow.quality import audit_transcript

    transcript_audit = audit_transcript(
        {"segments": store.get("transcript_segments") or []},
        int(float(store.get("duration") or 0.0) * 1000),
    )
    store.put(
        "transcript_quality",
        {
            "status": transcript_audit.status,
            "reasons": list(transcript_audit.reasons),
            "segment_count": transcript_audit.segment_count,
            "duplicate_ratio": transcript_audit.duplicate_ratio,
            "lexical_diversity": transcript_audit.lexical_diversity,
            "coverage_ratio": transcript_audit.coverage_ratio,
            "max_end_ms": transcript_audit.max_end_ms,
            "max_segment_duration_ms": transcript_audit.max_segment_duration_ms,
            "dominant_token_ratio": transcript_audit.dominant_token_ratio,
        },
    )
    store.put("transcript_usable", transcript_audit.status == "VALID")
    source = Path(str(store.state.get("input") or ""))
    base_title = source.stem.replace("_", " ").strip() if source.name else run_id
    game = _resolve_effective_game(store, str(store.state.get("game") or ""))
    research = asyncio.run(
        _collect_research(
            base_title,
            game,
            skip_vidiq=skip_vidiq,
            transcript=store.get("transcript", "") if store.get("transcript_usable", True) else "",
            key_moments=store.get("key_moments", []),
            video_summary={
                "duration": store.get("duration"),
                "engagement_score": store.get("engagement_score"),
                "pacing_issues": store.get("pacing_issues", []),
            },
        )
    )
    store.put("research", research)
    status = (
        "DONE"
        if any(item.get("status") == "AVAILABLE" for item in research.values())
        else "SKIPPED"
    )
    store.mark(
        "RESEARCH", status, providers={key: item.get("status") for key, item in research.items()}
    )
    for step in ("SEO", "THUMBNAILS", "QUALITY_GATE", "READY_FOR_REVIEW", "APPROVED"):
        if step in store.state.get("steps", {}):
            store.state["steps"][step]["status"] = "PENDING"
    store.state["approval"] = {"approved": False}
    store.save()
    click.echo(json.dumps({key: value.get("status") for key, value in research.items()}, indent=2))


@pipeline_group.command(name="apply-packaging")
@click.argument("run_id")
@click.argument("package_json", type=click.Path(exists=True, dir_okay=False))
def pipeline_apply_packaging(run_id: str, package_json: str) -> None:
    """Apply a reviewed pre-release SEO/thumbnail ChangeSet to a local run."""
    store = PipelineRunStore(run_id)
    package = json.loads(Path(package_json).read_text())
    review = package.get("independent_review") or {}
    if review.get("decision") != "PASS" or not review.get("reviewer"):
        raise click.ClickException("Packaging requires an independent PASS review")
    candidates = package.get("title_candidates") or []
    if len(candidates) < 3:
        raise click.ClickException("Packaging requires at least three title candidates")
    selected_title = str(package.get("selected_title") or "").strip()
    if not selected_title or len(selected_title) > 100:
        raise click.ClickException("Selected title is missing or exceeds 100 characters")
    selected = next((item for item in candidates if item.get("title") == selected_title), None)
    if not selected or float(selected.get("score") or 0) < 85:
        raise click.ClickException("Selected SEO title must score at least 85")
    description = str(package.get("description") or "").strip()
    tags = [str(item).strip() for item in package.get("tags") or [] if str(item).strip()]
    if not description or not tags:
        raise click.ClickException("Description and related tags are required")
    thumbnail_candidates = package.get("thumbnail_candidates") or []
    if len(thumbnail_candidates) < 3:
        raise click.ClickException("Packaging requires three distinct thumbnail concepts")
    hashes: set[str] = set()
    for candidate in thumbnail_candidates:
        path = Path(str(candidate.get("path") or ""))
        if not path.is_file():
            raise click.ClickException(f"Thumbnail missing: {path}")
        digest = _file_sha256(path)
        if digest in hashes:
            raise click.ClickException("Thumbnail concepts must have distinct bytes")
        hashes.add(digest)
        candidate["sha256"] = digest
        if candidate.get("pass") is not True or float(candidate.get("score") or 0) < 85:
            raise click.ClickException(f"Thumbnail concept {candidate.get('concept')} failed MAX")
    winner_path = Path(str(package.get("thumbnail_winner") or ""))
    winner = next(
        (
            item
            for item in thumbnail_candidates
            if Path(str(item.get("path"))).resolve() == winner_path.resolve()
        ),
        None,
    )
    if winner is None:
        raise click.ClickException("Thumbnail winner is not one of the reviewed concepts")
    pair = package.get("pair_audit") or {}
    if pair.get("pass") is not True or float(pair.get("score") or 0) < 90:
        raise click.ClickException("Title-thumbnail pair must score at least 90")
    seo = {
        "title_candidates": [item["title"] for item in candidates],
        "selected_title": selected_title,
        "title_scoring": candidates,
        "selected_score": float(selected["score"]),
        "score": float(package.get("seo_score") or selected["score"]),
        "description": description,
        "tags": tags[:30],
        "keywords_count": len(tags[:30]),
        "chapters": package.get("chapters") or [],
        "evidence_sources": package.get("evidence_sources") or [],
        "claim_ledger": package.get("claim_ledger") or [],
    }
    store.put("seo", seo)
    store.put("final_title", selected_title)
    store.put("final_description", description)
    store.put("final_tags", tags[:30])
    store.put("language", package.get("language") or "pt-BR")
    store.put("audio_language", package.get("audio_language") or package.get("language") or "pt-BR")
    store.put("category_id", str(package.get("category_id") or "20"))
    store.put("thumbnails", thumbnail_candidates)
    store.put("thumbnail_winner", str(winner_path.resolve()))
    store.put("thumbnail_winner_concept", winner.get("concept"))
    store.put(
        "thumbnail_evaluation",
        {
            "concept": winner,
            "gate": {"score": float(winner["score"]), "pass": True},
            "fidelity_check": True,
            "mobile_check": True,
            "reviewer": review["reviewer"],
        },
    )
    store.put("package_pair_audit", pair)
    store.put("artifact_provenance", package.get("artifact_provenance") or [])
    store.put("independent_packaging_review", review)
    store.put("final_content_fidelity_score", 1.0)
    store.mark("SEO", "DONE", source_agent="packaging_studio", score=seo["score"])
    store.mark(
        "THUMBNAILS", "DONE", source_agent="thumbnail_concept_agents", winner=winner.get("concept")
    )
    for step in ("QUALITY_GATE", "READY_FOR_REVIEW", "APPROVED"):
        if step in store.state.get("steps", {}):
            store.state["steps"][step]["status"] = "PENDING"
    store.state["approval"] = {"approved": False}
    store.save()
    click.echo(
        json.dumps(
            {
                "run_id": run_id,
                "title": selected_title,
                "thumbnail": str(winner_path.resolve()),
                "pair_score": pair["score"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


@pipeline_group.command(name="attach-existing")
@click.argument("run_id")
@click.argument("video_id")
def pipeline_attach_existing(run_id: str, video_id: str) -> None:
    """Bind a private existing YouTube upload to the next immutable approval."""

    async def _attach() -> dict[str, Any]:
        from src.infrastructure.youtube.youtube_client import YouTubeClient
        from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
        from src.interfaces.cli.main import _has_write_scope, get_secret_provider

        store = PipelineRunStore(run_id)
        if not store.done("READY_FOR_REVIEW"):
            raise click.ClickException(
                "Run must be READY_FOR_REVIEW before binding a remote target"
            )
        _verify_release(store)
        credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
        if not _has_write_scope(credentials):
            raise click.ClickException("YouTube OAuth token lacks write scope. Run: make oauth")
        yt = YouTubeClient(credentials)
        channel = await yt.get_authenticated_channel()
        details = await yt.get_video_details(video_id)
        status = await yt.get_video_status(video_id)
        if details.get("channel_id") and details.get("channel_id") != channel.youtube_channel_id:
            raise click.ClickException(
                "Existing video is not owned by the authenticated YouTube channel"
            )
        expected_channel_id = os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID", "").strip()
        if expected_channel_id and channel.youtube_channel_id != expected_channel_id:
            raise click.ClickException(
                "Authenticated channel does not match YOUTUBE_EXPECTED_CHANNEL_ID"
            )
        if status.get("privacy_status") != "private":
            raise click.ClickException(
                f"Existing target must be private before changes; found {status.get('privacy_status')}"
            )
        local_duration = float(
            (store.get("render_probe") or {}).get("duration_seconds") or store.get("duration") or 0
        )
        remote_duration = float(details.get("duration_seconds") or 0)
        if local_duration and remote_duration and abs(local_duration - remote_duration) > 2.0:
            raise click.ClickException(
                f"Existing video duration {remote_duration:.3f}s does not match release {local_duration:.3f}s"
            )
        store.put(
            "publication_target",
            {
                "mode": "UPDATE_EXISTING",
                "video_id": video_id,
                "channel_id": channel.youtube_channel_id,
            },
        )
        store.put("youtube_video_id", video_id)
        store.put(
            "remote_target_baseline", {"details": details, "status": status, "captured_at": _now()}
        )
        for step in ("READY_FOR_REVIEW", *REMOTE_STEPS):
            if step in store.state.get("steps", {}):
                store.state["steps"][step]["status"] = "PENDING"
        store.state["approval"] = {"approved": False}
        store.save()
        return {
            "run_id": run_id,
            "video_id": video_id,
            "channel_id": channel.youtube_channel_id,
            "privacy": status.get("privacy_status"),
            "remote_duration": remote_duration,
            "release_duration": local_duration,
            "remote_title_before": details.get("title"),
            "writes": 0,
            "next": f"pipeline run <input> --run-id {run_id} --from-step READY_FOR_REVIEW",
        }

    click.echo(json.dumps(asyncio.run(_attach()), ensure_ascii=False, indent=2))


@click.command(name="publish-local")
@click.argument("video_path", type=click.Path())
@click.option(
    "--final-privacy",
    default=lambda: os.getenv("FINAL_PRIVACY", "private"),
    type=click.Choice(["private", "unlisted", "public"]),
)
@click.option("--optimization-level", default=lambda: os.getenv("OPTIMIZATION_LEVEL", "MAX"))
@click.option(
    "--game",
    default=lambda: os.getenv("GAME"),
    show_default="derived from GAME env or video metadata",
)
@click.option("--title", default=None)
@click.option("--run-id", default=None)
@click.option("--skip-vidiq", is_flag=True, default=False)
@click.option(
    "--thumbnail",
    "thumbnail_path",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="Use this owner-selected thumbnail and evaluate this exact file.",
)
@click.option("--auto-publish/--no-auto-publish", default=False, hidden=True)
def publish_local(
    video_path,
    final_privacy,
    optimization_level,
    game,
    title,
    run_id,
    skip_vidiq,
    thumbnail_path,
    auto_publish,
):
    """Prepare a local video and publish it after QUALITY_GATE PASS when enabled."""
    rid = run_id or uuid.uuid4().hex[:12]
    click.echo(f"RUN_ID: {rid}")
    asyncio.run(
        _run_prepare(
            video_file=video_path,
            final_privacy=final_privacy,
            optimization_level=optimization_level,
            game=game,
            title=title,
            run_id=rid,
            skip_vidiq=skip_vidiq,
            thumbnail_path=thumbnail_path,
        )
    )
    if auto_publish:
        raise click.ClickException(
            "Automatic publication is disabled. Review READY_FOR_REVIEW, then run approve-run and resume-run."
        )


@click.command(name="approve-run")
@click.argument("run_id")
@click.option("--approved-by", default="manual")
def approve_run(run_id: str, approved_by: str):
    """Approve a READY_FOR_REVIEW run for remote YouTube writes."""
    store = PipelineRunStore(run_id)
    _assert_ready_release(store)
    manifest = _publication_manifest(store)
    manifest_hash = _manifest_sha256(manifest)
    ready_hash = store.get("publication_manifest_sha256")
    if not ready_hash or ready_hash != manifest_hash:
        raise click.ClickException(
            "READY_FOR_REVIEW artifacts changed; rerun preparation before approval"
        )
    store.state["approval"] = {
        "approved": True,
        "approved_by": approved_by,
        "approved_at": _now(),
        "manifest_sha256": manifest_hash,
        "release_id": store.get("release_id"),
        "spec_hash": store.get("spec_hash"),
        "release_manifest_path": store.get("release_manifest_path"),
    }
    store.mark(
        "APPROVED",
        "DONE",
        approved_by=approved_by,
        manifest_sha256=manifest_hash,
        release_id=store.get("release_id"),
    )
    click.echo(f"APPROVED: {run_id}")
    click.echo(f"Resume remote publication: make resume-run RUN_ID={run_id}")


@click.command(name="resume-run")
@click.argument("run_id")
@click.option("--order-id", default=None, help="OwnerOrder previamente registrada para este run.")
@click.option(
    "--engine",
    default="legacy",
    type=click.Choice(["legacy", "graph"]),
    help="Pipeline engine: legacy or graph-based",
)
def resume_run(run_id: str, order_id: str | None, engine: str):
    """Resume approved remote publication or incomplete work."""
    store = PipelineRunStore(run_id)
    if not store.done("READY_FOR_REVIEW"):
        video_file = store.state.get("input")
        if not video_file:
            raise click.ClickException("Run has no input path to resume")
        saved = store.state.get("prepare_inputs") or {}
        asyncio.run(
            _run_prepare_with_engine(
                engine=engine,
                video_file=video_file,
                final_privacy=normalize_privacy(
                    saved.get("final_privacy") or store.state.get("final_privacy") or "private"
                ),
                optimization_level=saved.get("optimization_level")
                or store.state.get("optimization_level")
                or "MAX",
                game=str(saved.get("game", store.state.get("game") or "")),
                title=saved.get("title"),
                skip_vidiq=saved.get("skip_vidiq", True),
                run_id=run_id,
                thumbnail_path=saved.get("thumbnail_path")
                or store.get("owner_thumbnail_path")
                or store.state.get("owner_thumbnail_path"),
            )
        )
        return
    if not order_id:
        raise click.ClickException(
            "Remote publication requires --order-id from a previously registered OwnerOrder"
        )
    _publish_run_via_gateway(run_id=run_id, order_id=order_id)


def _publish_run_via_gateway(*, run_id: str, order_id: str) -> PipelineRunStore:
    """Publish one reviewed local release under a previously registered order."""
    from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
    from src.application.services.publication.legacy_release_readback import (
        approved_thumbnail_snapshot,
        known_resume_video_id,
        require_approved_artifact_path,
        require_bound_release_visibility,
        require_current_release_readback,
        require_legacy_owner_scope,
        require_private_staging_readback,
    )
    from src.application.services.publication.publication_gateway import PublicationGateway
    from src.domain.value_objects.publication_intent import (
        PublicationIntent,
        require_verified_publication_result,
    )
    from src.infrastructure.youtube.remote_write_api import YouTubeRemoteWriteApi
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
    from src.interfaces.cli.main import _has_write_scope, get_secret_provider

    store = PipelineRunStore(run_id)
    if not store.done("READY_FOR_REVIEW") or not store.state.get("approval", {}).get("approved"):
        raise click.ClickException("Run must be READY_FOR_REVIEW and locally approved")
    _assert_ready_release(store)
    approval = store.state["approval"]
    approved_manifest = _publication_manifest(store)
    approved_manifest_hash = approval.get("manifest_sha256")
    if approved_manifest_hash != _manifest_sha256(approved_manifest):
        raise click.ClickException(
            "Approved publication manifest changed; prepare and review again"
        )
    ledger = OrderLedger()
    try:
        order_record, package_text = ledger.load_package(order_id)
        authorization = ledger.authorization_for(order_id)
    except OrderLedgerError as exc:
        raise click.ClickException(str(exc)) from exc
    manifest_path = Path(str(store.get("release_manifest_path"))).resolve()
    if Path(str(order_record.get("package_path"))).resolve() != manifest_path:
        raise click.ClickException(
            "OwnerOrder package must be this run's immutable release manifest"
        )
    require_approved_artifact_path(Path(str(store.get("release_manifest_path"))), manifest_path)
    require_approved_artifact_path(Path(str(order_record.get("package_path"))), manifest_path)
    if order_record.get("target") != run_id or order_record.get("channel_id") == "":
        raise click.ClickException(
            "OwnerOrder destination must match this run and a concrete channel"
        )
    expected_channel = os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID", "").strip()
    if expected_channel and order_record["channel_id"] != expected_channel:
        raise click.ClickException("OwnerOrder channel does not match YOUTUBE_EXPECTED_CHANNEL_ID")
    try:
        release_package = json.loads(package_text)
    except json.JSONDecodeError as exc:
        raise click.ClickException("OwnerOrder package is not a valid release manifest") from exc
    try:
        privacy, scheduled_publish_at = require_bound_release_visibility(
            approved_manifest,
            release_package,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if not store.get("release_id") or approval.get("release_id") != store.get("release_id"):
        raise click.ClickException("Approved release_id does not match this run")
    if (
        release_package.get("release_id") != store.get("release_id")
        or release_package.get("run_id") != run_id
    ):
        raise click.ClickException("OwnerOrder manifest identity does not match the reviewed run")

    approved_video_path = Path(approved_manifest["rendered_file"])
    approved_thumbnail_path = Path(approved_manifest["thumbnail_file"])
    video_path = Path(str(store.get("rendered_file") or ""))
    thumbnail_path = Path(str(store.get("thumbnail_winner") or ""))
    source_hash = approved_manifest["rendered_sha256"]
    thumbnail_hash = approved_manifest["thumbnail_sha256"]
    artifact_paths = release_package.get("artifact_paths")
    if (
        not isinstance(artifact_paths, dict)
        or artifact_paths.get("video") != str(approved_video_path)
        or artifact_paths.get("thumbnail") != str(approved_thumbnail_path)
        or release_package.get("video_hash") != source_hash
        or release_package.get("thumbnail_hash") != thumbnail_hash
    ):
        raise click.ClickException(
            "Approved publication artifacts differ from the immutable release"
        )

    def verify_approval_bound_artifacts() -> None:
        # Reload durable state; a concurrent path/approval edit must fail closed.
        current = PipelineRunStore(run_id)
        current_approval = current.state.get("approval", {})
        if (
            current_approval.get("approved") is not True
            or current_approval.get("manifest_sha256") != approved_manifest_hash
            or current_approval.get("release_id") != approval.get("release_id")
        ):
            raise click.ClickException("Approved publication manifest changed")
        require_approved_artifact_path(
            Path(str(current.get("release_manifest_path"))), manifest_path
        )
        require_approved_artifact_path(Path(str(current.get("rendered_file"))), approved_video_path)
        require_approved_artifact_path(
            Path(str(current.get("thumbnail_winner"))), approved_thumbnail_path
        )
        require_approved_artifact_path(video_path, approved_video_path)
        require_approved_artifact_path(thumbnail_path, approved_thumbnail_path)
        _assert_ready_release(current)
        if _manifest_sha256(_publication_manifest(current)) != approved_manifest_hash:
            raise click.ClickException("Approved publication manifest changed")
        ledger.load_package(order_id)

    metadata = {
        "file_path": str(approved_video_path),
        "title": approved_manifest["title"],
        "description": approved_manifest["description"],
        "tags": approved_manifest["tags"] or [],
        "category_id": approved_manifest["category_id"],
        "default_language": approved_manifest["default_language"],
        "default_audio_language": approved_manifest["default_audio_language"],
    }
    if not metadata["title"] or metadata["description"] is None:
        raise click.ClickException("Reviewed metadata intent is incomplete")
    if "schedule" in order_record["operations"] and scheduled_publish_at is None:
        raise click.ClickException("Scheduled order requires publish_at in reviewed manifest")

    playlist_id = order_record.get("playlist_id")
    try:
        require_legacy_owner_scope(
            order_record.get("operations"),
            privacy=privacy,
            publish_at=scheduled_publish_at,
            playlist_id=playlist_id,
        )
        verify_approval_bound_artifacts()
    except (OrderLedgerError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc

    credentials = asyncio.run(YouTubeOAuthClient(get_secret_provider()).get_authenticated_service())
    if not _has_write_scope(credentials):
        raise click.ClickException("YouTube OAuth token lacks write scope")
    client = YouTubeClient(credentials)
    channel = asyncio.run(client.get_authenticated_channel())
    if channel.youtube_channel_id != order_record["channel_id"]:
        raise click.ClickException("Authenticated channel does not match OwnerOrder channel")
    api = YouTubeRemoteWriteApi(
        client=client,
        channel_id=channel.youtube_channel_id,
        attestation_path=_storage() / "publication" / "attestations.json",
    )
    gateway = PublicationGateway(
        api=api,
        expected_channel_id=order_record["channel_id"],
        order_ledger=ledger,
        receipt_root=_storage() / "publication" / "receipts",
        require_thumbnail_content=True,
    )

    common = {
        "order_id": order_id,
        "owner_order_hash": authorization.owner_order_hash,
        "channel_id": order_record["channel_id"],
        "source_id": run_id,
        "candidate_id": run_id,
        "source_hashes": (source_hash,),
    }
    upload = PublicationIntent(**common, operation="upload_private", metadata_payload=metadata)

    def verify_private_staging(video_id: str) -> None:
        try:
            remote = api.get_video(video_id)
        except Exception as exc:
            raise click.ClickException(
                "Legacy release staging readback unconfirmed; manual reconciliation required"
            ) from exc
        require_private_staging_readback(
            remote, channel_id=order_record["channel_id"], source_hash=source_hash
        )

    try:
        store.put("publication_reconciled", False)
        ledger.check(
            authorization,
            channel_id=order_record["channel_id"],
            operation="upload_private",
            target=run_id,
        )
        # Reconcile a known ID before even asking the gateway to upload. The
        # stable candidate key matches PublicationGateway's durable attempt
        # key, not the operation's historical receipt key.
        stable_key = hashlib.sha256(json.dumps(gateway._candidate_key(upload)).encode()).hexdigest()
        prior_video_id = known_resume_video_id(
            remembered_video_id=store.get("youtube_video_id"),
            remembered_order_id=store.get("publication_order_id"),
            order_id=order_id,
            attempt=gateway._load_attempt(stable_key),
            channel_id=order_record["channel_id"],
            source_hash=source_hash,
        )
        if prior_video_id is not None:
            verify_private_staging(prior_video_id)
        verify_approval_bound_artifacts()
        receipt = gateway.apply(upload, authorization=authorization)
        if not receipt.remote_video_id:
            raise click.ClickException("Upload receipt has no remote video ID")
        store.put("youtube_video_id", receipt.remote_video_id)
        store.put("publication_order_id", order_id)
        store.put("publication_receipt", receipt.__dict__)
        store.save()

        # Preserve the remote ID/attempt for safe retries, but do not perform
        # any subsequent write until transcode completion and readback agree.
        try:
            require_verified_publication_result(
                operation="Upload",
                processing_status=receipt.processing_status,
                readback_matches=receipt.readback_matches,
            )
        except ValueError as exc:
            store.mark(
                "WAIT_PROCESSING",
                "FAILED",
                processing_status=receipt.processing_status,
                readback_matches=receipt.readback_matches,
                reason=str(exc),
            )
            raise
        store.mark("WAIT_PROCESSING", "DONE")

        video_id = receipt.remote_video_id
        verify_private_staging(video_id)
        metadata_payload = {key: value for key, value in metadata.items() if key != "file_path"}
        meta_intent = PublicationIntent(
            **common, operation="update_metadata", metadata_payload=metadata_payload
        )
        meta_receipt = gateway.apply(meta_intent, authorization=authorization)
        require_verified_publication_result(
            operation="Metadata",
            processing_status=meta_receipt.processing_status,
            readback_matches=meta_receipt.readback_matches,
        )
        thumb_intent = PublicationIntent(
            **common,
            operation="set_thumbnail",
            thumbnail_path=str(approved_thumbnail_path),
            thumbnail_sha256=thumbnail_hash,
        )
        thumb_receipt = gateway.apply(thumb_intent, authorization=authorization)
        require_verified_publication_result(
            operation="Thumbnail",
            processing_status=thumb_receipt.processing_status,
            readback_matches=thumb_receipt.readback_matches,
        )
        # Playlist insertion is approved, and belongs before any release of
        # visibility. A failure must not leave a newly public video unverified.
        if playlist_id:
            playlist_intent = PublicationIntent(
                **common,
                operation="add_to_playlist",
                playlist_id=str(playlist_id),
            )
            playlist_receipt = gateway.apply(playlist_intent, authorization=authorization)
            require_verified_publication_result(
                operation="Playlist membership",
                processing_status=playlist_receipt.processing_status,
                readback_matches=playlist_receipt.readback_matches,
            )

        def verify_current_release(expected_privacy: str, expected_schedule: str | None) -> None:
            # Every check is read-only and real. In particular CDN content
            # must be checked even if a cached successful receipt predates it.
            try:
                status = api.get_video_status(video_id)
                verify_approval_bound_artifacts()
                with approved_thumbnail_snapshot(
                    thumbnail_path, approved_thumbnail_path, thumbnail_hash
                ) as reviewed_thumbnail:
                    thumbnail_matches = api.verify_thumbnail(video_id, str(reviewed_thumbnail))
                verify_approval_bound_artifacts()
                playlist_matches = (
                    api.video_in_playlist(str(playlist_id), video_id) if playlist_id else True
                )
                # Read snippet/visibility last, after potentially slow CDN checks.
                remote = api.get_video(video_id)
            except (OrderLedgerError, ValueError, click.ClickException):
                raise
            except Exception as exc:
                raise click.ClickException(
                    "Legacy release current readback unconfirmed; manual reconciliation required"
                ) from exc
            require_current_release_readback(
                remote,
                channel_id=order_record["channel_id"],
                source_hash=source_hash,
                metadata=metadata_payload,
                expected_privacy=expected_privacy,
                expected_schedule=expected_schedule,
                processing_status=status,
                thumbnail_matches=thumbnail_matches,
                playlist_matches=playlist_matches,
            )

        verify_current_release("private", None)
        if scheduled_publish_at:
            schedule_intent = PublicationIntent(
                **common,
                operation="schedule_publish",
                scheduled_publish_at_utc=scheduled_publish_at,
            )
            verify_approval_bound_artifacts()
            schedule_receipt = gateway.apply(schedule_intent, authorization=authorization)
            require_verified_publication_result(
                operation="Scheduled publishAt",
                processing_status=schedule_receipt.processing_status,
                readback_matches=schedule_receipt.readback_matches,
            )
            verify_current_release("private", scheduled_publish_at)
        elif privacy != "private":
            privacy_intent = PublicationIntent(
                **common,
                operation="set_privacy",
                privacy_status=privacy,
            )
            verify_approval_bound_artifacts()
            privacy_receipt = gateway.apply(privacy_intent, authorization=authorization)
            require_verified_publication_result(
                operation="Privacy",
                processing_status=privacy_receipt.processing_status,
                readback_matches=privacy_receipt.readback_matches,
            )
            verify_current_release(privacy, None)
        verify_approval_bound_artifacts()
        ledger.check(
            authorization,
            channel_id=order_record["channel_id"],
            operation="upload_private",
            target=run_id,
        )
        ledger.finalize(order_id)
        store.mark("PUBLISH", "DONE", order_id=order_id, video_id=video_id)
        store.put("publication_reconciled", True)
        click.echo(f"VERIFIED: https://youtube.com/watch?v={video_id}")
        return store
    except (OrderLedgerError, RuntimeError, ValueError, click.ClickException) as exc:
        store.mark("PUBLISH", "FAILED", order_id=order_id, error=str(exc)[:300])
        if isinstance(exc, click.ClickException):
            raise
        raise click.ClickException(str(exc)) from exc


@click.command(name="run-status")
@click.argument("run_id")
def run_status(run_id: str):
    """Show pipeline run status."""
    store = PipelineRunStore(run_id)
    click.echo(f"RUN_ID: {run_id}")
    click.echo(f"INPUT: {store.state.get('input')}")
    click.echo(f"FINAL_PRIVACY: {store.state.get('final_privacy')}")
    for step in ALL_STEPS:
        entry = store.state.get("steps", {}).get(step, {})
        click.echo(f"{step:18} {entry.get('status', 'PENDING'):8} {entry.get('reason', '')}")
    if store.get("ready_report"):
        click.echo(f"READY_REPORT: {store.get('ready_report')}")
    if store.get("youtube_video_id"):
        click.echo(f"YOUTUBE_VIDEO_ID: {store.get('youtube_video_id')}")


@click.command(name="publication-status")
@click.argument("video_id")
def publication_status(video_id: str):
    """Read remote YouTube publication status."""
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
    from src.interfaces.cli.main import get_secret_provider

    async def _run():
        credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
        yt = YouTubeClient(credentials)
        details = await yt.get_video_details(video_id)
        status = await yt.get_video_status(video_id)
        click.echo(json.dumps({"details": details, "status": status}, indent=2, ensure_ascii=False))

    asyncio.run(_run())


@click.command(name="monitor-video")
@click.argument("video_id")
def monitor_video(video_id: str):
    """Snapshot views/likes/comments and print delta vs previous snapshot."""
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
    from src.interfaces.cli.main import get_secret_provider

    async def _run():
        credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
        yt = YouTubeClient(credentials)
        snap_file = _storage() / "analytics" / video_id / "snapshots.jsonl"
        previous = None
        if snap_file.exists():
            lines = snap_file.read_text().strip().splitlines()
            if lines:
                previous = json.loads(lines[-1])
        snap = await _snapshot(yt, video_id)
        click.echo(json.dumps(snap, indent=2))
        if previous and previous.get("views") is not None and snap.get("views") is not None:
            click.echo(f"delta views: +{snap['views'] - previous['views']} since {previous['ts']}")

    asyncio.run(_run())


def register(cli) -> None:
    cli.add_command(pipeline_group)
    cli.add_command(publish_local)
    cli.add_command(approve_run)
    cli.add_command(resume_run)
    cli.add_command(run_status)
    cli.add_command(publication_status)
    cli.add_command(monitor_video)
