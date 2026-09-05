"""Operational local-video golden path.

Flow:
VIDEO_PATH -> real local analysis -> research -> edit/render -> SEO ->
3 thumbnails -> quality gate -> READY_FOR_REVIEW.

Remote writes only run after explicit approval of that run.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import click
import structlog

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


def _publication_manifest(store: PipelineRunStore) -> dict[str, Any]:
    """Build the immutable payload a human approves for remote publication."""
    rendered_file = store.get("rendered_file")
    thumbnail = store.get("thumbnail_winner")
    if not rendered_file or not Path(rendered_file).is_file():
        raise click.ClickException("Approved rendered video is missing")
    if not thumbnail or not Path(thumbnail).is_file():
        raise click.ClickException("Approved thumbnail is missing")
    return {
        "run_id": store.run_id,
        "rendered_file": str(Path(rendered_file).resolve()),
        "rendered_sha256": _file_sha256(rendered_file),
        "thumbnail_file": str(Path(thumbnail).resolve()),
        "thumbnail_sha256": _file_sha256(thumbnail),
        "title": store.get("final_title"),
        "description": store.get("final_description"),
        "tags": store.get("final_tags"),
        "final_privacy": store.state.get("final_privacy", "public"),
    }


def _manifest_sha256(manifest: dict[str, Any]) -> str:
    payload = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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
        self.run_id = run_id
        self.dir = _storage() / "pipeline_runs" / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "state.json"
        self.report_path = self.dir / "READY_FOR_REVIEW.md"
        self.state: dict[str, Any] = {
            "run_id": run_id,
            "created_at": _now(),
            "steps": {},
            "outputs": {},
            "approval": {"approved": False},
        }
        if self.path.exists():
            self.state = json.loads(self.path.read_text())

    def save(self) -> None:
        self.path.write_text(json.dumps(self.state, indent=2, ensure_ascii=False, default=_json_default))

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
        [
            item
            for item in key_moments
            if 0.0 <= float(item.get("seconds", 0.0)) <= duration
        ],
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


def _edit_decisions(keeps: list[tuple[float, float]], cuts: list[dict[str, Any]], duration: float) -> list[dict[str, Any]]:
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


def _resolve_effective_game(store: "PipelineRunStore", user_game: str) -> str:
    """Resolve the game with precedence: user input > confident identity > fail.

    Raises ClickException with an actionable message when the game cannot be
    determined instead of silently falling back to a placeholder.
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

    guess = f" Best low-confidence guess: {identity_game!r} ({identity_confidence:.2f})." if identity_game else ""
    store.mark("ANALYZE", "FAILED", reason="content identity could not be determined")
    raise click.ClickException(
        "ANALYZE failed: could not identify the game with enough confidence "
        f"(threshold {IDENTITY_CONFIDENCE_THRESHOLD}).{guess} "
        "Pass --game (or set the GAME env var), or configure a semantic provider "
        "(e.g. AI_PROVIDER=claude) so the game can be identified from the footage."
    )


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
) -> PipelineRunStore:
    store = PipelineRunStore(run_id)
    source = _resolve_video_path(video_file)
    if not source.exists():
        raise click.ClickException(f"VIDEO_PATH not found: {video_file}")

    # No hardcoded game brand default. Precedence for the effective game:
    # explicit --game/GAME env > confident ContentIdentity from analysis
    # (confidence >= IDENTITY_CONFIDENCE_THRESHOLD) > fail ANALYZE with an
    # actionable message. Real identification belongs to analysis, not a default.
    user_game = (game or "").strip()

    store.state.update(
        {
            "input": str(source),
            "source_type": "LOCAL",
            "game": user_game or store.state.get("game") or "",
            "final_privacy": final_privacy,
            "optimization_level": optimization_level,
        }
    )
    store.save()

    if from_step:
        reached = False
        for step in ALL_STEPS:
            if step == from_step:
                reached = True
            if reached and step in store.state.get("steps", {}):
                store.state["steps"][step]["status"] = "PENDING"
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
        store.put("transcript", result.transcript[:12000])
        store.put("transcript_segments", result.transcript_segments[:200])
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
        store.mark("ANALYZE", "DONE")
        click.echo(f"ANALYZE done: {probe.width}x{probe.height}, {probe.duration_seconds:.2f}s")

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
        status = "DONE" if any(item.get("status") == "AVAILABLE" for item in research.values()) else "SKIPPED"
        store.mark("RESEARCH", status, providers={key: item.get("status") for key, item in research.items()})
        click.echo(f"RESEARCH {status}: " + ", ".join(f"{k}={v.get('status')}" for k, v in research.items()))

    if not store.done("EDIT_PLAN"):
        store.mark("EDIT_PLAN", "RUNNING")
        duration = float(store.get("duration"))
        pacing = store.get("pacing_issues", [])
        value_signals = store.get("value_signals", [])
        keeps = build_keep_segments(pacing, duration, value_signals=value_signals)
        if duration >= 900 and len(keeps) == 1 and keeps[0][0] <= 1.0 and keeps[0][1] >= duration - 1.0:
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
        store.mark("RENDER", "DONE")
        click.echo(f"RENDER done: {rendered_file}")

    if not store.done("SEO"):
        store.mark("SEO", "RUNNING")
        seo = await _generate_seo(store, base_title, game)
        store.put("seo", seo)
        store.put("final_title", seo["selected_title"])
        store.put("final_description", seo["description"])
        store.put("final_tags", seo["tags"])
        store.mark("SEO", "DONE")
        click.echo(f"SEO done: {seo['selected_title'][:90]}")

    if not store.done("THUMBNAILS"):
        store.mark("THUMBNAILS", "RUNNING")
        from src.application.services import thumbnail_generator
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

            credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
            research_yt_client = YouTubeClient(credentials)
        except Exception as exc:
            click.echo(f"thumbnail research: YouTube client unavailable, synthesized fallback ({str(exc)[:120]})")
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
        )
        store.put("thumbnail_video_understanding", video_understanding)
        store.put("thumbnail_market_research", market_research)
        store.put("thumbnail_packaging_decision", packaging_decision)
        store.put("thumbnail_research", thumbnail_research.model_dump())
        store.put("thumbnail_concepts", thumbnail_concepts.model_dump())
        moments = sorted(store.get("key_moments", []), key=lambda item: -float(item.get("confidence", 0)))
        timestamps = [float(item["seconds"]) for item in moments]
        candidates = thumbnail_generator.generate_three(
            video_path=str(source),
            timestamps=timestamps,
            duration=float(store.get("duration")),
            title=store.get("final_title"),
            game=game,
            output_dir=str(_storage() / "thumbnails_generated" / run_id),
            brief=thumbnail_brief,
        )
        winner = await thumbnail_generator.choose_best(
            candidates, store.get("final_title"), vision_provider=vision_provider
        )
        store.put(
            "thumbnails",
            [
                {
                    "concept": candidate.concept_id,
                    "path": candidate.image_path,
                    "source_timestamp": candidate.source_timestamp,
                    "text_overlay": candidate.text_overlay,
                    "metrics": candidate.metrics,
                }
                for candidate in candidates
            ],
        )
        store.put("thumbnail_winner", winner.image_path)
        store.put("thumbnail_winner_concept", winner.concept_id)
        store.mark("THUMBNAILS", "DONE")
        click.echo(f"THUMBNAILS done: winner {winner.concept_id} -> {winner.image_path}")

    if not store.done("QUALITY_GATE"):
        store.mark("QUALITY_GATE", "RUNNING")
        quality = _compute_publication_quality(store)
        store.put("publication_score", quality["score"])
        store.put("publication_score_breakdown", quality)
        click.echo(
            f"PUBLICATION_SCORE: {quality['score']}/100 "
            f"(threshold {quality['threshold']}, passes={quality['passes']})"
        )
        problems = _quality_gate(store)
        store.put("quality_gate", {"status": "PASS" if not problems else "FAIL", "problems": problems})
        if problems:
            store.mark("QUALITY_GATE", "FAILED", problems=problems)
            raise click.ClickException("QUALITY_GATE failed: " + "; ".join(problems))
        store.mark("QUALITY_GATE", "DONE")
        click.echo("QUALITY_GATE done: PASS")

    if not store.done("READY_FOR_REVIEW"):
        manifest = _publication_manifest(store)
        store.put("publication_manifest", manifest)
        store.put("publication_manifest_sha256", _manifest_sha256(manifest))
        report = _build_ready_report(store)
        store.report_path.write_text(report)
        store.put("ready_report", str(store.report_path))
        store.mark("READY_FOR_REVIEW", "DONE")
        click.echo("")
        click.echo(report)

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
                youtube_trending=YouTubeTrendingProvider(yt, region=region_code, category_id=category_id),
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
                result = await provider.run_research(
                    [seed for seed in seeds if seed], region="BR"
                )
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
            *[f"{_timecode(item['seconds'])} {item['type']} {item['description']}" for item in key_moments],
        ]
    )
    optimization_level = str(store.get("optimization_level", "MAX") or "MAX").upper()
    market_words = _market_keywords(search_titles + history_titles, game)
    moment_label = _moment_label(store.get("key_moments", []))
    evidence_title = f"{game}: {moment_label} no gameplay".strip()
    if market_words:
        evidence_title = f"{game}: {moment_label} | {' '.join(market_words[:3])}".strip()
    title_candidates = _unique_strings(
        [
            evidence_title,
            base_title,
            f"{game}: melhores momentos da partida",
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
                {"status": research.get("youtube_search", {}).get("status", "UNAVAILABLE"), "evidence": research.get("youtube_search", {})},
                {"status": research.get("youtube_trending", {}).get("status", "UNAVAILABLE"), "evidence": research.get("youtube_trending", {})},
                {"status": research.get("channel_history", {}).get("status", "UNAVAILABLE"), "evidence": research.get("channel_history", {})},
                {"status": research.get("vidiq", {}).get("status", "UNAVAILABLE"), "evidence": research.get("vidiq", {})},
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
                key for key, section in research.items()
                if isinstance(section, dict) and section.get("status") != "AVAILABLE"
            ],
        )
        video_understanding = {
            "narrative": context,
            "timeline": [
                {
                    "start": item.get("seconds", 0),
                    "end": item.get("seconds", 0) + 10,
                    "event": item.get("type", "moment"),
                    "description": item.get("description", ""),
                    "decision": "KEEP",
                    "retention_risk": "LOW" if float(item.get("confidence", 0) or 0) >= 0.6 else "MEDIUM",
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
        for tag in [*market_words, *result.tags, game, identity_content_type, "gameplay", "gaming", "pt br"]:
            clean = str(tag).strip()
            if clean and clean.lower() not in {item.lower() for item in tags}:
                tags.append(clean)
        hashtags = list(result.hashtags or [])
        description = result.description or f"Gameplay editado de {game} com foco nos melhores momentos reais do video."
        if "canary" in description.lower() or len(description) < 80:
            description = (
                f"Gameplay editado de {game} com foco em retencao, ritmo e nos momentos de maior "
                f"valor visual identificados no arquivo local. Embalagem criada com pesquisa de "
                f"YouTube, tendencias de gaming e historico do canal quando disponiveis."
            )
        description = (
            f"{description}\n\n"
            "Base de otimizacao: analise visual local do video, pesquisa YouTube, tendencias, "
            "historico do canal e vidIQ quando disponivel.\n"
            f"{' '.join(hashtags[:5])}"
        ).strip()

    if optimization_level == "MAX":
        tags = tags or []
        hashtags = hashtags or []
        description = description or f"Gameplay editado de {game} com foco nos melhores momentos reais do video."
        if not tags:
            fallback_tags = _unique_strings([*market_words, game, "gameplay", "gaming"])
            tags = fallback_tags[:12]
        title_candidates = [item["title"] for item in title_scoring] if title_scoring else title_candidates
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
            "YOUTUBE_SEARCH" if research.get("youtube_search", {}).get("status") == "AVAILABLE" else "YOUTUBE_SEARCH_UNAVAILABLE",
            "YOUTUBE_TRENDING" if research.get("youtube_trending", {}).get("status") == "AVAILABLE" else "YOUTUBE_TRENDING_UNAVAILABLE",
            "CHANNEL_HISTORY" if research.get("channel_history", {}).get("status") == "AVAILABLE" else "CHANNEL_HISTORY_UNAVAILABLE",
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
        "gameplay",
        "arma",
        "reforger",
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
    return [word for word, _count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:8]]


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

    Each component is best-effort: missing/broken signals become None and
    are scored neutrally by compute_publication_score (never crash the gate).
    """
    from src.application.services.publication_score import compute_publication_score

    engagement = store.get("engagement_score")
    try:
        engagement = None if engagement is None else float(engagement)
    except (TypeError, ValueError):
        engagement = None

    identity = store.get("content_identity") or {}
    try:
        identity_confidence = float(identity["confidence"]) if "confidence" in identity else None
    except (TypeError, ValueError):
        identity_confidence = None

    title_score: float | None = None
    final_title = store.get("final_title") or ""
    seo = store.get("seo") or {}
    for item in seo.get("title_scoring") or []:
        if isinstance(item, dict) and item.get("title") == final_title:
            try:
                title_score = float(item.get("score"))
            except (TypeError, ValueError):
                title_score = None
            break
    if title_score is None and final_title:
        try:
            from src.application.services.title_scorer import TitleScorer

            title_score = float(
                TitleScorer().score_title_candidate(final_title)["TITLE_SCORE"]
            )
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
                (t.get("text_overlay") for t in store.get("thumbnails") or [] if t.get("concept") == winner_id),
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


def _quality_gate(store: PipelineRunStore) -> list[str]:
    problems = []
    source_probe = store.get("source_probe") or {}
    render_probe = store.get("render_probe") or {}
    if not Path(str(store.get("rendered_file", ""))).exists():
        problems.append("FINAL_RENDER_MISSING")
    if not render_probe.get("has_audio"):
        problems.append("FINAL_AUDIO_MISSING")
    if int(render_probe.get("height") or 0) < min(int(source_probe.get("height") or 0), 720):
        problems.append("UNEXPECTED_RESOLUTION_DOWNGRADE")
    if not store.get("final_title") or not store.get("final_description"):
        problems.append("SEO_MISSING")
    if not store.get("final_tags"):
        problems.append("TAGS_MISSING")
    thumbnail_value = str(store.get("thumbnail_winner", "") or "")
    thumbnail = Path(thumbnail_value)
    if not thumbnail_value or not thumbnail.exists() or not thumbnail.is_file():
        problems.append("THUMBNAIL_MISSING")
    elif thumbnail.stat().st_size > 2 * 1024 * 1024:
        problems.append("THUMBNAIL_TOO_LARGE_FOR_YOUTUBE")
    if not store.get("edit_decisions"):
        problems.append("EDIT_PLAN_MISSING")
    return problems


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
    lines.append(
        "public_gate: BLOCKS_PUBLIC_IF_BELOW_THRESHOLD (private/unlisted unaffected)"
    )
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
        f"FINAL_PRIVACY_REQUESTED: {store.state.get('final_privacy')}",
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
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
    from src.interfaces.cli.main import _has_write_scope, get_secret_provider

    store = PipelineRunStore(run_id)
    if not store.done("READY_FOR_REVIEW"):
        raise click.ClickException("Run is not READY_FOR_REVIEW yet")
    if not store.state.get("approval", {}).get("approved"):
        raise click.ClickException(f"Run not approved. Execute: make approve-run RUN_ID={run_id}")
    approval = store.state["approval"]
    current_manifest = _publication_manifest(store)
    current_hash = _manifest_sha256(current_manifest)
    if not approval.get("manifest_sha256") or approval["manifest_sha256"] != current_hash:
        raise click.ClickException(
            "Approved publication manifest changed; create and approve a new READY_FOR_REVIEW run"
        )

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    if not _has_write_scope(credentials):
        raise click.ClickException("YouTube OAuth token lacks write scope. Run: make oauth")
    yt = YouTubeClient(credentials)
    expected_channel_id = os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID", "").strip()
    if expected_channel_id:
        channel = await yt.get_authenticated_channel()
        if channel.youtube_channel_id != expected_channel_id:
            raise click.ClickException(
                "Authenticated YouTube channel does not match YOUTUBE_EXPECTED_CHANNEL_ID"
            )

    if not store.done("UPLOAD_PRIVATE"):
        if store.get("youtube_video_id"):
            store.mark("UPLOAD_PRIVATE", "DONE", note="existing youtube_video_id reused")
        else:
            store.mark("UPLOAD_PRIVATE", "RUNNING")
            video_id = await yt.upload_video(
                file_path=store.get("rendered_file"),
                title=store.get("final_title"),
                description=store.get("final_description"),
                tags=store.get("final_tags"),
                category_id="20",
                privacy_status="private",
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
        if details.get("title") != store.get("final_title"):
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
        await yt.update_video_metadata(
            video_id,
            title=store.get("final_title"),
            description=store.get("final_description"),
            tags=store.get("final_tags"),
        )
        store.mark("APPLY_METADATA", "DONE")
        click.echo("APPLY_METADATA done")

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
        store.mark("VERIFY_THUMBNAIL", "DONE", remote_thumbnail_keys=list(thumbs.keys()))
        click.echo("VERIFY_THUMBNAIL done")

    final_privacy = store.state.get("final_privacy", "public")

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
@click.option("--game", default=lambda: os.getenv("GAME"), show_default="derived from GAME env or video metadata")
@click.option("--title", default=None)
@click.option("--final-privacy", default=lambda: os.getenv("FINAL_PRIVACY", "public"), type=click.Choice(["private", "unlisted", "public"]))
@click.option("--optimization-level", default=lambda: os.getenv("OPTIMIZATION_LEVEL", "MAX"))
@click.option("--run-id", default=None)
@click.option("--from-step", default=None, type=click.Choice(ALL_STEPS))
@click.option("--skip-vidiq", is_flag=True, default=False)
def pipeline_run(video_file, game, title, final_privacy, optimization_level, run_id, from_step, skip_vidiq):
    """Prepare a local video and stop at READY_FOR_REVIEW."""
    rid = run_id or uuid.uuid4().hex[:12]
    click.echo(f"RUN_ID: {rid}")
    asyncio.run(
        _run_prepare(
            video_file=video_file,
            final_privacy=final_privacy,
            optimization_level=optimization_level,
            game=game,
            title=title,
            run_id=rid,
            from_step=from_step,
            skip_vidiq=skip_vidiq,
        )
    )


@click.command(name="publish-local")
@click.argument("video_path", type=click.Path())
@click.option("--final-privacy", default=lambda: os.getenv("FINAL_PRIVACY", "public"), type=click.Choice(["private", "unlisted", "public"]))
@click.option("--optimization-level", default=lambda: os.getenv("OPTIMIZATION_LEVEL", "MAX"))
@click.option("--game", default=lambda: os.getenv("GAME"), show_default="derived from GAME env or video metadata")
@click.option("--title", default=None)
@click.option("--run-id", default=None)
@click.option("--skip-vidiq", is_flag=True, default=False)
@click.option("--auto-publish/--no-auto-publish", default=False, hidden=True)
def publish_local(video_path, final_privacy, optimization_level, game, title, run_id, skip_vidiq, auto_publish):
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
    if not store.done("READY_FOR_REVIEW"):
        raise click.ClickException("Run is not READY_FOR_REVIEW")
    manifest = _publication_manifest(store)
    manifest_hash = _manifest_sha256(manifest)
    ready_hash = store.get("publication_manifest_sha256")
    if not ready_hash or ready_hash != manifest_hash:
        raise click.ClickException("READY_FOR_REVIEW artifacts changed; rerun preparation before approval")
    store.state["approval"] = {
        "approved": True,
        "approved_by": approved_by,
        "approved_at": _now(),
        "manifest_sha256": manifest_hash,
    }
    store.mark("APPROVED", "DONE", approved_by=approved_by, manifest_sha256=manifest_hash)
    click.echo(f"APPROVED: {run_id}")
    click.echo(f"Resume remote publication: make resume-run RUN_ID={run_id}")


@click.command(name="resume-run")
@click.argument("run_id")
def resume_run(run_id: str):
    """Resume approved remote publication or incomplete work."""
    store = PipelineRunStore(run_id)
    if not store.done("READY_FOR_REVIEW"):
        video_file = store.state.get("input")
        if not video_file:
            raise click.ClickException("Run has no input path to resume")
        asyncio.run(
            _run_prepare(
                video_file=video_file,
                final_privacy=store.state.get("final_privacy", "public"),
                optimization_level=store.state.get("optimization_level", "MAX"),
                game=str(store.state.get("game") or ""),
                title=None,
                run_id=run_id,
            )
        )
        return
    asyncio.run(_run_remote(run_id))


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
