"""Local-only source selection, full-timeline analysis, and daily media rendering."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from src.application.services.daily_chapters import write_chapters
from src.application.services.daily_game_events import analyze_game_events
from src.application.services.daily_media_limits import (
    AUTO_GAMEPLAY_MAX,
    AUTO_SHORT_MAX,
    AUTO_SHORT_MIN,
    CUT_MAX,
    CUT_MIN,
    GAMEPLAY_MAX,
    GAMEPLAY_MIN,
    OPENING_MAX,
    OPENING_MIN,
    SHORT_MAX,
    SHORT_MIN,
)
from src.application.services.daily_seo import _profile, build_media_metadata
from src.application.services.daily_title import niche_title_check
from src.application.services.learning.ledger_store import write_json_atomic
from src.application.services.local_content_analysis import run_local_content_analysis
from src.application.services.shorts_renderer import ShortsRenderer
from src.infrastructure.ai.local_visual_provider import LocalVisualAiProvider
from src.infrastructure.video.ffprobe import FFProbeWrapper, VideoProbeResult

_ANALYSIS_SCHEMA = 4
_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


class _Utterance(TypedDict):
    start: float
    end: float
    text: str


class _VisualPeak(TypedDict):
    timestamp: float
    confidence: float


class _ActivityMoment(TypedDict):
    start: float
    end: float
    event_timestamp: float
    transcript_evidence: list[_Utterance]
    visual_evidence: list[_VisualPeak]
    semantic_evidence: list[dict[str, Any]]
    activity_windows: list[dict[str, Any]]
    duration_exception: str | None
    rank_score: NotRequired[float]
    rendered_duration_seconds: NotRequired[float]
    segments: NotRequired[list[_ActivityMoment]]


class _GeminiDailyAdapter:
    """Adapt the shared frame sample type to GeminiMomentProvider's dict API."""

    def __init__(self, provider: Any) -> None:
        self.provider = provider

    async def analyze_video(
        self,
        transcript: str,
        metadata: dict[str, Any],
        frames_analysis: dict[str, Any] | None = None,
    ) -> Any:
        frames = (frames_analysis or {}).get("frame_samples", [])
        adapted = [
            {
                "path": getattr(
                    frame, "path", frame.get("path") if isinstance(frame, dict) else ""
                ),
                "timestamp_seconds": getattr(
                    frame,
                    "timestamp_seconds",
                    frame.get("timestamp_seconds", 0) if isinstance(frame, dict) else 0,
                ),
            }
            for frame in frames
        ]
        return await self.provider.analyze_video(transcript, metadata, {"frame_samples": adapted})


def _analysis_engine() -> tuple[Any, str, str]:
    # Daily media is isolated from legacy provider selection: enabling a
    # network model elsewhere must not alter this workflow's local default.
    requested = os.getenv("DAILY_VISION_PROVIDER", "local").strip().lower()
    if requested in {"", "local"}:
        return LocalVisualAiProvider(), "local", "deterministic-local-v1"
    if requested not in {"gemini", "gemini_moment", "gemini-moment"}:
        raise ValueError(
            "daily media supports local by default and opt-in Gemini free-tier analysis only"
        )
    if os.getenv("DAILY_VISION_ROLE", "").strip() != "daily_media_analysis":
        raise ValueError(
            "DAILY_VISION_ROLE=daily_media_analysis is required for external vision analysis"
        )
    try:
        daily_limit = int(os.getenv("DAILY_VISION_DAILY_CALL_LIMIT", "0"))
    except ValueError as exc:
        raise ValueError("DAILY_VISION_DAILY_CALL_LIMIT must be a positive integer") from exc
    if daily_limit <= 0:
        raise ValueError("DAILY_VISION_DAILY_CALL_LIMIT must be configured above zero")
    from src.infrastructure.ai.gemini_moment_provider import GeminiMomentProvider
    from src.infrastructure.ai.gemini_providers import DEFAULT_VISION_MODEL, GeminiVisionProvider
    from src.infrastructure.ai.routing.profiles import ProviderTier, load_profiles
    from src.infrastructure.secrets import get_secret_provider

    profile = load_profiles().get(("gemini", "vision"))
    if profile is None or profile.tier is not ProviderTier.FREE:
        raise ValueError(
            "daily media blocks Gemini accounts not explicitly configured as FREE; paid usage has no metered adapter"
        )
    secret = get_secret_provider()
    if not asyncio.run(secret.exists("gemini_api_key")):
        raise ValueError(
            "Gemini vision requested but gemini_api_key is unavailable in SecretProvider"
        )
    model = os.getenv("GEMINI_VISION_MODEL", DEFAULT_VISION_MODEL)
    return (
        _GeminiDailyAdapter(GeminiMomentProvider(GeminiVisionProvider(secret, model=model))),
        "gemini",
        model,
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def select_daily_source(sources: Sequence[Path]) -> dict[str, Any]:
    """Probe authorized local files and select the best native-quality source.

    Ranking favors pixel area, then FPS and duration; every input is probed and
    fingerprinted so callers can audit why the chosen source won.
    """
    valid: list[dict[str, Any]] = []
    errors: list[str] = []
    for item in sources:
        path = Path(item).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() not in _EXTENSIONS:
            errors.append(f"not an authorized local video file: {path}")
            continue
        try:
            probe = FFProbeWrapper.probe_video(str(path))
            if min(probe.width, probe.height) <= 0 or probe.duration_seconds <= 0 or probe.fps <= 0:
                errors.append(f"invalid FFprobe media properties: {path}")
                continue
            valid.append(
                {
                    "path": str(path),
                    "sha256": _sha256(path),
                    **asdict(probe),
                    "size_bytes": path.stat().st_size,
                    "native_quality": True,
                }
            )
        except Exception as exc:
            errors.append(f"FFprobe failed for {path}: {exc}")
    if not valid:
        detail = "; ".join(errors) or "no sources supplied"
        raise ValueError(f"no valid local video source: {detail}")
    valid.sort(
        key=lambda x: (x["width"] * x["height"], x["fps"], x["duration_seconds"], x["sha256"]),
        reverse=True,
    )
    selected = valid[0]
    selected["selection"] = "highest pixel area, then fps, then duration"
    selected["rejected_sources"] = errors
    return selected


def _plain(value: Any) -> Any:
    if hasattr(value, "milliseconds"):
        return {"milliseconds": int(value.milliseconds)}
    if is_dataclass(value) and not isinstance(value, type):
        return {key: _plain(item) for key, item in asdict(value).items()}
    if hasattr(value, "__dict__"):
        return {key: _plain(item) for key, item in vars(value).items()}
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


# Selection-only context: changing these must not invalidate the cached analysis
# (re-transcribing a three-hour live because the owner added a segment).
_SELECTION_ONLY_CONTEXT = frozenset(
    {
        "owner_segments",
        "owner_short_title",
        "owner_cuts",
        "owner_gameplay",
        "owner_gameplay_opening",
        "live_id",
        "shorts_limit",
        "priority_windows",
        "_priority_fallback",
    }
)

_ANALYSIS_KEY_FIELDS = ("game", "platform", "enable_whisper", "language")


def _transcript_language(context: dict[str, Any]) -> str:
    """Whisper language (ISO-639-1): the session's, else the game profile's (pt-BR -> pt)."""
    declared = context.get("language") or _profile(str(context.get("game") or "")).get("language")
    return str(declared or "pt-BR").split("-")[0].strip().lower() or "pt"


def _analysis(source: dict[str, Any], work_dir: Path, context: dict[str, Any]) -> dict[str, Any]:
    context = {k: v for k, v in context.items() if k not in _SELECTION_ONLY_CONTEXT}
    path = Path(source["path"]).resolve()
    digest = str(source["sha256"])
    provider, provider_name, model = _analysis_engine()
    reviewed_only = context.pop("use_reviewed_scenes", False)
    # Spec 007 RF-05: left to auto-detect, Whisper locks onto the language of the first
    # speech block and can transcribe a whole live in the wrong one. The language is
    # keyed, so an analysis cached without it is redone once.
    context["language"] = _transcript_language(context)
    # Only fields that change what the analysis computes belong in the key; owner
    # edits to hook, details or scenario must not re-transcribe a long live.
    keyed = {k: context.get(k) for k in _ANALYSIS_KEY_FIELDS if context.get(k) is not None}
    context_digest = hashlib.sha256(
        json.dumps(keyed, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()
    analysis_dir = work_dir / "analysis" / digest
    cache = analysis_dir / "analysis.json"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    from src.application.services.daily_session_store import file_lock

    # Hold across cache read, expensive analysis, and atomic publication so
    # parallel format workers observe one complete result, never a shared temp.
    with file_lock(analysis_dir / ".analysis.lock"):
        if cache.is_file():
            try:
                payload = json.loads(cache.read_text(encoding="utf-8"))
                if (
                    (
                        payload.get("analysis_revision") == 2
                        or (reviewed_only and payload.get("schema") == 4)
                    )
                    and payload.get("schema") == _ANALYSIS_SCHEMA
                    and payload.get("source_sha256") == digest
                    and payload.get("context_sha256") == context_digest
                    and payload.get("provider") == provider_name
                    and payload.get("model") == model
                ):
                    cached_analysis = payload["analysis"]
                    if isinstance(cached_analysis, dict):
                        return cached_analysis
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if provider_name != "local":
            import datetime

            from src.application.services.daily_session_store import file_lock

            daily_limit = int(os.environ["DAILY_VISION_DAILY_CALL_LIMIT"])
            shared_budget_root = work_dir.parent.parent if work_dir.name == "media" else work_dir
            budget_path = shared_budget_root / ".daily-vision-budget.json"
            with file_lock(budget_path.with_suffix(".lock")):
                today = datetime.datetime.now(datetime.UTC).date().isoformat()
                budget = {}
                if budget_path.is_file():
                    try:
                        budget = json.loads(budget_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        budget = {}
                used = int(budget.get("date") == today and budget.get("calls", 0) or 0)
                if used >= daily_limit:
                    raise RuntimeError("daily vision call budget exhausted")
                write_json_atomic(
                    budget_path,
                    {
                        "date": today,
                        "calls": used + 1,
                        "provider": provider_name,
                        "model": model,
                        "role": "daily_media_analysis",
                    },
                )
        result = asyncio.run(
            run_local_content_analysis(
                str(path),
                str(work_dir),
                digest,
                {
                    **context,
                    "duration_seconds": source["duration_seconds"],
                    "enable_whisper": bool(context.get("enable_whisper", False)),
                },
                provider,
            )
        )
        raw = {
            "transcript": result.transcript,
            "transcript_status": result.transcript_status,
            "transcript_error": getattr(result, "transcript_error", None),
            "transcript_segments": result.transcript_segments,
            "ai_analysis": {
                "key_moments": [_plain(item) for item in result.ai_analysis.key_moments],
                "value_signals": [
                    _plain(item) for item in getattr(result.ai_analysis, "value_signals", [])
                ],
                "scenes": _plain(result.ai_analysis.scenes),
                "engagement_score": result.ai_analysis.engagement_score,
                "capability": result.ai_analysis.capability,
            },
            "frame_samples": [_plain(sample) for sample in result.frame_samples],
            "coverage_seconds": [sample.timestamp_seconds for sample in result.frame_samples],
            "probe": asdict(result.probe_result),
            "activity_windows": _detect_media_windows(
                path, float(source["duration_seconds"]), result.probe_result.has_audio
            ),
        }
        raw["semantic_events"] = _matched_semantic_events(raw)
        write_json_atomic(
            cache,
            {
                "analysis_revision": 2,
                "schema": _ANALYSIS_SCHEMA,
                "source_sha256": digest,
                "context_sha256": context_digest,
                "provider": provider_name,
                "model": model,
                "analysis": raw,
            },
        )
        return raw


def _detect_media_windows(path: Path, duration: float, has_audio: bool) -> list[dict[str, Any]]:
    """Measure visual changes and audio levels; neither identifies game events."""

    def measure(filters: str, stream: str, *, keyframes_only: bool = False) -> str:
        decode_options = ["-skip_frame", "nokey"] if keyframes_only else []
        run = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                *decode_options,
                "-i",
                str(path),
                "-map",
                stream,
                "-vf" if stream == "0:v:0" else "-af",
                filters,
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=max(900, int(duration * 4)),
        )
        if run.returncode:
            raise RuntimeError(f"FFmpeg activity analysis failed: {run.stderr[-800:]}")
        return run.stderr

    windows: dict[int, dict[str, Any]] = {}

    def parse(output: str, name: str, pattern: str, threshold: float) -> None:
        timestamp = None
        for line in output.splitlines():
            match = re.search(r"pts_time:([0-9.]+)", line)
            if match:
                timestamp = float(match.group(1))
            match = re.search(pattern, line)
            if match and timestamp is not None and 0 <= timestamp < duration:
                value = float(match.group(1))
                if value < threshold:
                    continue
                index = int(timestamp // 5)
                row = windows.setdefault(
                    index, {"start": index * 5.0, "end": min(duration, (index + 1) * 5.0)}
                )
                row[name] = max(row.get(name, value), value)

    long_recording = duration >= 900
    visual_filters = "scale=160:-2,select='gte(scene,0.08)',metadata=print"
    if not long_recording:
        visual_filters = f"fps=2,{visual_filters}"
    parse(
        measure(visual_filters, "0:v:0", keyframes_only=long_recording),
        "scene_score",
        r"lavfi.scene_score=([0-9.]+)",
        0.08,
    )
    if has_audio:
        audio_report = measure(
            "aresample=8000,asetnsamples=n=40000:p=0,astats=metadata=1:reset=1,ametadata=print",
            "0:a:0",
        )
        parse(audio_report, "peak_db", r"lavfi.astats.Overall.Peak_level=(-?[0-9.]+)", -30)
        parse(
            audio_report,
            "audio_rms_db",
            r"lavfi.astats.Overall.RMS_level=(-?[0-9.]+)",
            -35,
        )
    result = [windows[key] for key in sorted(windows)]
    # A combined score ranks measured activity only. It does not identify an
    # in-game event and never becomes a semantic label.
    for row in result:
        visual = max(0.0, min(1.0, float(row.get("scene_score", 0.0)) / 0.30))
        audio = max(0.0, min(1.0, (float(row.get("audio_rms_db", -60.0)) + 60.0) / 40.0))
        available = int("scene_score" in row) + int("audio_rms_db" in row)
        if "peak_db" in row and "audio_rms_db" in row:
            row["crest_db"] = row["peak_db"] - row["audio_rms_db"]
        row["activity_score"] = round((visual + audio) / max(available, 1), 3)
        row["activity_basis"] = [key for key in ("scene_score", "audio_rms_db") if key in row]
        if "scene_score" in row:
            row["visual_sampling"] = "keyframes" if long_recording else "two_frames_per_second"
    return result


def _activity_moments(
    windows: list[dict[str, Any]],
    duration: float,
    kind: str,
    *,
    limit: int | None = None,
    priority_windows: list[dict] | None = None,
) -> list[dict[str, Any]]:
    """Select chronological footage around measured activity, avoiding long inactive gaps."""
    anchors = [
        w
        for w in windows
        if not w.get("low_value")
        and ("scene_score" in w or "audio_rms_db" in w)
        and 0 <= w.get("start", -1) < w.get("end", 0) <= duration
    ]
    anchors.sort(key=lambda w: w["start"])
    confirming = {"COMBAT", "DEATH", "EXPLOSION", "HUMOR", "FUNNY"}
    semantic_anchors = [
        w
        for w in anchors
        if any(e.get("moment_type") in confirming for e in w.get("semantic_events", []))
    ]
    confirmed = bool(semantic_anchors) and kind == "shorts"
    if confirmed:
        anchors = semantic_anchors
    maximum = {"shorts": SHORT_MAX, "cuts": CUT_MAX, "gameplay": AUTO_GAMEPLAY_MAX}[kind]
    groups: list[list[dict[str, Any]]] = []
    for anchor in anchors:
        if (
            not groups
            or (kind == "shorts" and anchor["start"] - groups[-1][-1]["end"] > 6)
            or anchor["start"] - groups[-1][-1]["end"] > 60
            or anchor["end"] - groups[-1][0]["start"] > maximum - 35
        ):
            groups.append([])
        groups[-1].append(anchor)
    moments: list[_ActivityMoment] = []
    for group in groups:
        if confirmed:
            # Spec 007 RF-09: an automatic Short opens one second before the confirmed
            # action and lasts 15 to 45 s, however long the confrontation runs.
            stamp = min(
                float(e["timestamp"])
                for e in group[0]["semantic_events"]
                if e.get("moment_type") in confirming
            )
            start = max(0.0, stamp - 1.0)
            length = min(max(group[-1]["end"] + 4 - start, AUTO_SHORT_MIN), AUTO_SHORT_MAX)
            end = min(duration, start + length)
            if end - start < AUTO_SHORT_MIN <= duration:
                # Event near the end of the source: open earlier instead of dropping it.
                start = max(0.0, end - AUTO_SHORT_MIN)
            shortest = AUTO_SHORT_MIN
        else:
            stamp = group[0]["start"]
            start = max(0.0, stamp - (3 if kind == "shorts" else 15))
            end = min(duration, group[-1]["end"] + (4 if kind == "shorts" else 20), start + maximum)
            shortest = SHORT_MIN if kind == "shorts" else 15
        if end - start < shortest:
            continue
        selected = [w for w in group if w["start"] < end]
        moments.append(
            {
                "start": start,
                "end": end,
                "event_timestamp": stamp,
                "transcript_evidence": [],
                "visual_evidence": [],
                "semantic_evidence": [
                    event for window in selected for event in window.get("semantic_events", [])
                ],
                "activity_windows": selected,
                "duration_exception": (
                    "insufficient contiguous measured activity for target duration"
                    if kind != "shorts"
                    and end - start < (CUT_MIN if kind == "cuts" else GAMEPLAY_MIN)
                    else None
                ),
            }
        )

    from src.application.services.live_priority_markers import intersects_priority

    def priority(moment: _ActivityMoment) -> bool:
        return intersects_priority(moment["start"], moment["end"], priority_windows or [])

    def energy(moment: _ActivityMoment) -> float:
        return sum(
            window.get("activity_score") or window.get("scene_score") or 0.0
            for window in moment["activity_windows"]
        )

    if kind == "shorts":
        for moment in moments:
            # Spec 007 RF-09: the strongest measured window ranks the moment, so a short
            # burst is not outranked by a longer stretch of lukewarm activity.
            moment["rank_score"] = max(
                (
                    w.get("activity_score") or w.get("scene_score") or 0.0
                    for w in moment["activity_windows"]
                ),
                default=0.0,
            )
        shorts: list[_ActivityMoment] = []
        for candidate in sorted(
            moments,
            key=lambda m: (
                any(
                    e.get("moment_type") in {"COMBAT", "EXPLOSION", "DEATH"}
                    for e in m["semantic_evidence"]
                ),
                m["rank_score"],
            ),
            reverse=True,
        ):
            if all(
                candidate["end"] <= other["start"] or candidate["start"] >= other["end"]
                for other in shorts
            ):
                shorts.append(candidate)
            # Keep spares beyond a small limit: the ranking may drop one that overlaps
            # an owner segment or a reviewed scene.
            if len(shorts) == max(limit or 0, SHORTS_LIMIT):
                break
        return [dict(moment) for moment in sorted(shorts, key=lambda candidate: candidate["start"])]

    if kind == "cuts":
        # For cuts: select 2-3 non-overlapping moments spread across the recording
        sorted_moments = sorted(
            moments,
            key=lambda moment: (
                moment["duration_exception"] is None,
                bool(moment["semantic_evidence"]),
                priority(moment),
                energy(moment),
            ),
            reverse=True,
        )
        selected_cuts: list[_ActivityMoment] = []
        min_gap = 300.0  # Minimum 5 minutes between cuts
        for candidate in sorted_moments:
            # Check if this cut overlaps with or is too close to already-selected cuts
            if all(
                candidate["end"] + min_gap <= other["start"]
                or candidate["start"] >= other["end"] + min_gap
                for other in selected_cuts
            ):
                selected_cuts.append(candidate)
            if len(selected_cuts) == 3:
                break
        # Return at least 2 if available, record fallback reason otherwise
        if len(selected_cuts) < 2:
            if not sorted_moments:
                return []
            fallback = sorted_moments[0]
            fallback["duration_exception"] = (
                "insufficient gap between high-energy moments; fell back to single cut"
            )
            return [dict(fallback)]
        return [dict(moment) for moment in sorted(selected_cuts, key=lambda m: m["start"])]

    # For gameplay: build montage from complete contiguous runs (moments),
    # not from individual 5-second buckets. Each segment is a watchable 45-240s
    # stretch. A single long run of near-continuous activity (common on a
    # 3-hour live with constant background radio/footstep noise) must not
    # collapse into one giant contiguous clip — split it into sub-segments so
    # the greedy picker below can select only the highest-energy stretches,
    # producing an actual highlight montage instead of one long window.
    max_segment_len = 240.0
    min_segment = 45.0
    sliceable_moments: list[_ActivityMoment] = []
    for moment in moments:
        span = moment["end"] - moment["start"]
        if span <= max_segment_len:
            sliceable_moments.append(moment)
            continue
        slice_count = math.ceil(span / max_segment_len)
        slice_len = span / slice_count
        # Share one boundary list between adjacent slices so each slice's end
        # is the exact same float as the next slice's start. Computing start
        # and end independently (moment["start"] + i*slice_len vs slice_start
        # + slice_len) accumulates floating-point error, making true-adjacent
        # slices fail strict <=/>= overlap comparisons by a hair downstream.
        boundaries = [moment["start"] + index * slice_len for index in range(slice_count)]
        boundaries.append(moment["end"])
        for index in range(slice_count):
            slice_start = boundaries[index]
            slice_end = boundaries[index + 1]
            windows_in_slice = [
                window
                for window in moment["activity_windows"]
                if slice_start <= window["start"] < slice_end
            ]
            sliceable_moments.append(
                {
                    **moment,
                    "start": slice_start,
                    "end": slice_end,
                    "event_timestamp": slice_start,
                    "activity_windows": windows_in_slice,
                    "semantic_evidence": [
                        event
                        for window in windows_in_slice
                        for event in window.get("semantic_events", [])
                    ],
                }
            )

    sorted_moments = sorted(
        sliceable_moments,
        key=lambda moment: (
            moment["duration_exception"] is None,
            bool(moment["semantic_evidence"]),
            priority(moment),
            energy(moment),
        ),
        reverse=True,
    )

    # Filter moments: each must be at least 45s to qualify as a segment
    candidate_moments = [m for m in sorted_moments if m["end"] - m["start"] >= min_segment]

    if not candidate_moments:
        return [dict(moment) for moment in sorted_moments[:1]]

    # Greedily select non-overlapping moments by energy until GAMEPLAY_MIN-GAMEPLAY_MAX seconds
    selected_segments: list[_ActivityMoment] = []
    total_duration = 0.0
    target_min = GAMEPLAY_MIN
    target_max = AUTO_GAMEPLAY_MAX

    for candidate in candidate_moments:
        segment_duration = candidate["end"] - candidate["start"]
        # Non-overlap: candidate ends before segment starts OR candidate starts after segment ends
        overlaps = any(
            not (candidate["end"] <= seg["start"] or candidate["start"] >= seg["end"])
            for seg in selected_segments
        )
        if overlaps:
            continue
        # Check if adding this segment would exceed the maximum
        if total_duration + segment_duration > target_max:
            continue
        selected_segments.append(candidate)
        total_duration += segment_duration
        if total_duration >= target_min:
            break

    # If we don't have enough duration, fall back to best single moment
    if total_duration < target_min:
        return [dict(moment) for moment in sorted_moments[:1]]

    # Sort selected segments chronologically for rendering
    selected_segments.sort(key=lambda x: x["start"])

    # Build the moment with source-timeline start/end for evidence correlation,
    # and explicit rendered_duration_seconds for QC validation.
    if selected_segments:
        source_start = selected_segments[0]["start"]
        source_end = selected_segments[-1]["end"]
        rendered_duration = sum(s["end"] - s["start"] for s in selected_segments)
        all_windows = [w for s in selected_segments for w in s.get("activity_windows", [])]
        all_semantic = [
            event for s in selected_segments for event in s.get("semantic_evidence", [])
        ]
        return [
            {
                "start": source_start,
                "end": source_end,
                "event_timestamp": source_start,
                "rendered_duration_seconds": rendered_duration,
                "transcript_evidence": [],
                "visual_evidence": [],
                "semantic_evidence": all_semantic,
                "activity_windows": all_windows,
                "segments": selected_segments,
                "duration_exception": None,
            }
        ]
    return [dict(moment) for moment in sorted_moments[:1]]


def _segments(
    analysis: dict[str, Any], duration: float, maximum: float, *, padding_after: float = 18.0
) -> list[dict[str, Any]]:
    """Build intervals from nearby visual activity and timestamped speech.

    Generic visual detector labels describe scoring machinery, not an event,
    and are deliberately excluded from editorial selection and metadata.
    """
    transcript = analysis.get("transcript_segments", [])
    speech: list[_Utterance] = []
    for item in transcript:
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get("text") or "").split())
        start, end = float(item.get("start", -1)), float(item.get("end", -1))
        if len(text.split()) < 4 or start < 0 or end <= start or start >= duration:
            continue
        speech.append({"start": start, "end": min(end, duration), "text": text})
    if not speech:
        return []
    visual_peaks: list[_VisualPeak] = []
    for moment in analysis.get("ai_analysis", {}).get("key_moments", []):
        if not isinstance(moment, dict):
            continue
        timestamp = _moment_seconds(moment)
        confidence = float(moment.get("confidence") or 0)
        if timestamp is not None and 0 <= timestamp < duration and confidence >= 0.3:
            visual_peaks.append({"timestamp": timestamp, "confidence": confidence})
    if not visual_peaks:
        return []
    candidates: list[dict[str, Any]] = []
    for utterance in speech:
        nearby = [
            peak
            for peak in visual_peaks
            if utterance["start"] - 30.0 <= peak["timestamp"] <= utterance["end"] + 30.0
        ]
        if not nearby:
            continue
        start = max(0.0, utterance["start"] - 8.0)
        end = min(duration, utterance["end"] + padding_after)
        if end - start > maximum:
            end = start + maximum
        candidates.append(
            {
                "start": start,
                "end": end,
                "description": utterance["text"],
                "transcript_evidence": [utterance],
                "confidence": 1.0,
                "event_timestamp": (utterance["start"] + utterance["end"]) / 2,
                "visual_evidence": nearby,
            }
        )
    # Keep chronological order and merge overlaps to preserve action chronology.
    candidates.sort(key=lambda item: (item["start"], -item["confidence"]))
    merged: list[dict[str, Any]] = []
    for item in candidates:
        if merged and item["start"] <= merged[-1]["end"] + 30.0:
            merged[-1]["end"] = min(
                maximum + merged[-1]["start"], max(merged[-1]["end"], item["end"])
            )
            if item["description"] not in merged[-1]["description"]:
                merged[-1]["description"] += " — " + item["description"]
            merged[-1]["transcript_evidence"].extend(item["transcript_evidence"])
            merged[-1]["visual_evidence"].extend(item["visual_evidence"])
        else:
            merged.append(item)
    return merged


SHORTS_LIMIT = 5


def _overlap_ratio(a: dict[str, Any], b: dict[str, Any]) -> float:
    shared = min(a["end"], b["end"]) - max(a["start"], b["start"])
    shortest = min(a["end"] - a["start"], b["end"] - b["start"])
    return max(shared, 0.0) / shortest if shortest > 0 else 0.0


def _rank_short_moments(
    owner: list[dict[str, Any]],
    speech: list[dict[str, Any]],
    activity: list[dict[str, Any]],
    *,
    duration: float,
    maximum: float,
    transcript: list[dict[str, Any]],
    limit: int = SHORTS_LIMIT,
) -> list[dict[str, Any]]:
    """Keep owner intervals and rank corroborated combat before reviewed humor.

    A later candidate overlapping an already chosen one by 50% or more (of the
    shorter) is dropped. Owner segments are never dropped and never trimmed.
    """
    chosen: list[dict[str, Any]] = []
    for row in owner:
        start, end = float(row["start_s"]), float(row["end_s"])
        if not 0 <= start < end <= duration or not SHORT_MIN <= end - start <= maximum:
            raise ValueError(
                f"trecho {start:.0f}-{end:.0f}s fora da duração da fonte ({duration:.0f}s)"
            )
        chosen.append(
            {
                "start": start,
                "end": end,
                "moment_source": "owner",
                "description": "trecho escolhido pelo dono",
                "transcript_evidence": [
                    line
                    for line in transcript
                    if isinstance(line, dict)
                    and line.get("text")
                    and float(line.get("start", -1)) >= start
                    and float(line.get("end", -1)) <= end
                ],
            }
        )
    target = max(limit, len(chosen))
    combat = [
        row
        for row in activity
        if any(
            e.get("moment_type") in {"COMBAT", "EXPLOSION", "DEATH"}
            for e in row.get("semantic_evidence", [])
        )
    ]
    humor = [
        row
        for row in [*activity, *speech]
        if any(e.get("moment_type") in {"HUMOR", "FUNNY"} for e in row.get("semantic_evidence", []))
    ]
    for source_name, rows in (("combat", combat), ("humor", humor)):
        for row in rows:
            if len(chosen) >= target or (source_name == "humor" and len(chosen) >= 3):
                return chosen
            if not SHORT_MIN <= row["end"] - row["start"] <= maximum:
                continue
            episode = row.get("episode_id")
            if any(
                _overlap_ratio(row, taken) >= 0.5
                or (episode and episode == taken.get("episode_id"))
                for taken in chosen
            ):
                continue
            chosen.append({**row, "moment_source": source_name})
    return chosen


def _owner_cut_moments(
    cuts: list[list[dict[str, Any]]],
    *,
    duration: float,
    minimum: float = CUT_MIN,
    maximum: float = CUT_MAX,
    opening: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """One moment per owner montage; intervals are kept exactly as chosen (spec 003).

    ``opening`` (spec 007 RF-10) leads the first montage. It may repeat footage of the
    montage, so it stays out of the overlap check; the edited total still fits ``maximum``.
    """
    moments = []
    for index, group in enumerate(cuts):
        parts = sorted(
            ({"start": float(row["start_s"]), "end": float(row["end_s"])} for row in group),
            key=lambda row: row["start"],
        )
        total = sum(row["end"] - row["start"] for row in parts)
        if (
            not parts
            or parts[0]["start"] < 0
            or parts[-1]["end"] > duration
            or any(a["end"] > b["start"] for a, b in zip(parts, parts[1:], strict=False))
            or not minimum <= total <= maximum
        ):
            raise ValueError(
                f"montagem fora da fonte ({duration:.0f}s) ou fora de "
                f"{minimum:.0f}-{maximum:.0f}s: {parts}"
            )
        lead = None
        if opening and index == 0:
            lead = {"start": float(opening["start_s"]), "end": float(opening["end_s"])}
            length = lead["end"] - lead["start"]
            if (
                lead["start"] < 0
                or lead["end"] > duration
                or not OPENING_MIN <= length <= OPENING_MAX
                or total + length > maximum
            ):
                raise ValueError(
                    f"abertura fora da fonte ({duration:.0f}s), fora de "
                    f"{OPENING_MIN:.0f}-{OPENING_MAX:.0f}s ou montagem acima de "
                    f"{maximum:.0f}s com ela: {lead}"
                )
            total += length
        segments = [lead, *parts] if lead else parts
        moments.append(
            {
                "start": min(row["start"] for row in segments),
                "end": max(row["end"] for row in segments),
                "event_timestamp": parts[0]["start"],
                "moment_source": "owner",
                "description": "corte escolhido pelo dono",
                "segments": segments,
                "duration_seconds": total,
                "transcript_evidence": [],
                "visual_evidence": [],
                "semantic_evidence": [],
                "activity_windows": [],
                **({"opening": lead} if lead else {}),
            }
        )
    return moments


def _longform_groups(
    segments: list[dict[str, Any]], *, target_min: float, maximum: float, max_gap: float
) -> list[dict[str, Any]]:
    """Select one chronological group with enough speech-backed footage."""
    group: list[dict[str, Any]] = []
    total = 0.0
    previous_end: float | None = None
    for segment in segments:
        length = segment["end"] - segment["start"]
        if previous_end is not None and segment["start"] - previous_end > max_gap:
            if total >= target_min:
                break
            group, total = [], 0.0
        if total + length > maximum:
            break
        group.append(segment)
        total += length
        previous_end = segment["end"]
        if total >= target_min:
            break
    if total < target_min:
        return []
    evidence = [item for segment in group for item in segment["transcript_evidence"]]
    visual_evidence = [item for segment in group for item in segment["visual_evidence"]]
    return [
        {
            "start": group[0]["start"],
            "end": group[-1]["end"],
            "description": " ".join(item["text"] for item in evidence),
            "transcript_evidence": evidence,
            "visual_evidence": visual_evidence,
            "confidence": 1.0,
            "event_timestamp": group[0]["event_timestamp"],
            "segments": group,
            "duration_seconds": total,
        }
    ]


def _moment_seconds(moment: dict[str, Any]) -> float | None:
    value = moment.get("timestamp")
    if isinstance(value, dict):
        if value.get("milliseconds") is not None:
            return float(value["milliseconds"]) / 1000
        if value.get("seconds") is not None:
            return float(value["seconds"])
        return None
    if value is None:
        return None
    return float(value) / 1000 if float(value) > 10000 else float(value)


def _matched_semantic_events(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """Accept vision labels only when their timestamp maps to an extracted frame."""
    samples = analysis.get("frame_samples", [])
    frame_times = []
    for sample in samples:
        try:
            value = (
                sample.get("timestamp_seconds")
                if isinstance(sample, dict)
                else sample.timestamp_seconds
            )
            if value is None:
                continue
            stamp = float(value)
            if stamp >= 0:
                frame_times.append(stamp)
        except (AttributeError, TypeError, ValueError):
            continue
    events = []
    for item in analysis.get("ai_analysis", {}).get("key_moments", []):
        if not isinstance(item, dict):
            continue
        try:
            timestamp = _moment_seconds(item)
            confidence = float(item.get("confidence") or 0)
        except (TypeError, ValueError):
            continue
        description = " ".join(str(item.get("description") or "").split())
        kind = str(item.get("moment_type") or "").upper()
        if (
            timestamp is None
            or not description
            or confidence < 0.5
            or kind in {"", "VISUAL_HIGHLIGHT"}
        ):
            continue
        matched = min(frame_times, key=lambda frame: abs(frame - timestamp), default=None)
        if matched is None or abs(matched - timestamp) > 1.5:
            continue
        events.append(
            {
                "timestamp": timestamp,
                "frame_timestamp": matched,
                "moment_type": kind,
                "description": description,
                "confidence": confidence,
            }
        )
    return events


def _attach_semantics(
    windows: list[dict[str, Any]], events: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not events:
        return [dict(window) for window in windows]
    result = []
    for window in windows:
        row = dict(window)
        row["semantic_events"] = [
            event
            for event in events
            if float(row.get("start", -1)) <= event["timestamp"] < float(row.get("end", -1))
        ]
        result.append(row)
    return result


def _keep_around_exclusions(start: float, end: float, windows: list[dict]) -> list[dict]:
    kept = []
    cursor = start
    for window in sorted(windows, key=lambda row: row["start"]):
        stop = min(end, window["start"])
        if cursor < stop:
            kept.append({"start": cursor, "end": stop})
        cursor = max(cursor, window["end"])
        if cursor >= end:
            break
    if cursor < end:
        kept.append({"start": cursor, "end": end})
    return kept


def _render_linear(
    source_path: Path, output: Path, segments: list[dict[str, Any]]
) -> dict[str, Any]:
    if not segments:
        raise ValueError("at least one evidence-backed segment is required")
    output.parent.mkdir(parents=True, exist_ok=True)
    filters: list[str] = []
    for index, _segment in enumerate(segments):
        filters.extend(
            (
                f"[{index}:v]setpts=PTS-STARTPTS[v{index}]",
                f"[{index}:a]asetpts=PTS-STARTPTS[a{index}]",
            )
        )
    filters.append(
        "".join(f"[v{i}][a{i}]" for i in range(len(segments)))
        + f"concat=n={len(segments)}:v=1:a=1[v][a]"
    )
    command = ["ffmpeg", "-y"]
    for segment in segments:
        command += [
            "-ss",
            f"{segment['start']:.3f}",
            "-t",
            f"{segment['end'] - segment['start']:.3f}",
            "-i",
            str(source_path),
        ]
    command += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        "[a]",
        # Spec 002 RF-11: quality-first encode; FPS and resolution follow the source
        # (no scale/fps filter), and the CRF keeps detail through YouTube's re-encode.
        "-c:v",
        "libx264",
        "-preset",
        "slow",
        "-crf",
        "16",
        "-profile:v",
        "high",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-ar",
        "48000",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]
    run = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=max(900, int(sum(s["end"] - s["start"] for s in segments) * 60)),
    )
    if run.returncode:
        raise RuntimeError(f"local FFmpeg render failed: {run.stderr[-800:]}")
    probe = FFProbeWrapper.probe_video(str(output))
    if not probe.has_audio or probe.duration_seconds <= 0:
        raise RuntimeError("rendered candidate failed local FFprobe/audio QC")
    return asdict(probe)


def _render_locked(
    *,
    source_path: Path,
    source: dict[str, Any],
    output: Path,
    kind: str,
    segments: list[dict[str, Any]],
    maximum: float,
    minimum: float,
    source_probe: Any,
    narrative_draft: bool = False,
) -> tuple[dict[str, Any], str]:
    """Serialize same-candidate renders and reuse only an intact immutable artifact."""
    from src.application.services.daily_session_store import file_lock
    from src.application.services.narrative_short_renderer import (
        render_narrative_short,
        verify_narrative_render,
    )

    if kind == "shorts" and not narrative_draft and len(segments) != 1:
        raise RuntimeError("Legacy Shorts renderer cannot render a multi-interval plan")
    output.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output.with_suffix(output.suffix + ".lock")
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    fingerprint_input = {
        "schema": _ANALYSIS_SCHEMA,
        "source_sha256": source["sha256"],
        "kind": kind,
        "segments": [{"start": item["start"], "end": item["end"]} for item in segments],
        "renderer": "narrative-native-v1" if narrative_draft else "daily-media-v3",
        "min_duration": minimum,
        "max_duration": maximum,
    }
    fingerprint = hashlib.sha256(json.dumps(fingerprint_input, sort_keys=True).encode()).hexdigest()
    with file_lock(lock_path):
        if narrative_draft and _sha256(source_path) != source["sha256"]:
            raise RuntimeError("Source changed before narrative render or cache reuse")
        for abandoned in output.parent.glob(f".{output.stem}.*.partial{output.suffix}"):
            abandoned.unlink(missing_ok=True)
        if output.exists() or manifest_path.exists():
            if not output.exists() and manifest_path.is_file():
                # Atomic protocol publishes provenance first, then the complete
                # media file; a missing file means the interrupted render never
                # committed and is safe to retry while holding this lock.
                manifest_path.unlink()
            else:
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    digest = _sha256(output)
                    probe = FFProbeWrapper.probe_video(str(output))
                    if (
                        manifest.get("fingerprint")
                        == hashlib.sha256(
                            json.dumps(
                                {
                                    **fingerprint_input,
                                    "min_duration": manifest.get("min_duration"),
                                    "max_duration": manifest.get("max_duration"),
                                },
                                sort_keys=True,
                            ).encode()
                        ).hexdigest()
                        and manifest.get("video_sha256") == digest
                        and _valid_render_probe(probe, source_probe, kind, minimum, maximum)
                    ):
                        if narrative_draft:
                            verify_narrative_render(output, source_probe, segments)
                        return asdict(probe), digest
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                # A deterministic candidate path is immutable. Never clobber a
                # prior artifact whose provenance or bytes no longer verify.
                raise RuntimeError(
                    f"existing candidate artifact failed immutable reuse validation: {output}"
                )

        staging = output.with_name(f".{output.stem}.{os.getpid()}.partial{output.suffix}")
        staging_manifest = staging.with_suffix(staging.suffix + ".manifest.json")
        try:
            render_details = {}
            if narrative_draft:
                render_details = render_narrative_short(
                    source_path, staging, segments, source_probe
                )
                probe = FFProbeWrapper.probe_video(str(staging))
                if _sha256(source_path) != source["sha256"]:
                    raise RuntimeError("Source changed during narrative render")
            elif kind == "shorts":
                rendered = ShortsRenderer().render(
                    source_path,
                    staging,
                    start_seconds=segments[0]["start"],
                    end_seconds=segments[0]["end"],
                    dry_run=False,
                    max_duration_seconds=maximum,
                    layout_mode="honest_graphic",
                    min_source_height=720,
                )
                probe = FFProbeWrapper.probe_video(str(staging))
                if not rendered.probe or rendered.probe.get("width") != probe.width:
                    raise RuntimeError("Short renderer readback did not match final FFprobe")
                render_manifest = json.loads(
                    Path(rendered.manifest_path).read_text(encoding="utf-8")
                )
                if (
                    render_manifest.get("layout_mode") != "honest_graphic"
                    or render_manifest.get("no_crop") is not True
                    or render_manifest.get("retained_fov_percent") != 100.0
                    or render_manifest.get("format", {}).get("upscaled") is not False
                    or render_manifest.get("source_sha256") != source["sha256"]
                ):
                    raise RuntimeError("Short framing manifest failed honest no-upscale QC")
            else:
                _render_linear(source_path, staging, segments)
                probe = FFProbeWrapper.probe_video(str(staging))
            if not _valid_render_probe(probe, source_probe, kind, minimum, maximum):
                raise RuntimeError("rendered media failed native-resolution/FPS/duration/audio QC")
            digest = _sha256(staging)
            write_json_atomic(
                manifest_path,
                {
                    **fingerprint_input,
                    "fingerprint": fingerprint,
                    "video_sha256": digest,
                    "probe": asdict(probe),
                    "render_details": render_details,
                    "published": False,
                    "local_only": True,
                },
            )
            os.replace(staging, output)
            staging_manifest.unlink(missing_ok=True)
            return asdict(probe), digest
        finally:
            staging.unlink(missing_ok=True)
            staging_manifest.unlink(missing_ok=True)


def _valid_render_probe(
    probe: VideoProbeResult,
    source_probe: VideoProbeResult,
    kind: str,
    minimum: float,
    maximum: float,
) -> bool:
    if not probe.has_audio or probe.duration_seconds < minimum or probe.duration_seconds > maximum:
        return False
    if probe.fps > source_probe.fps + 0.05:
        return False
    if kind != "shorts":
        return probe.width <= source_probe.width and probe.height <= source_probe.height
    width = min(1080, min(source_probe.width, source_probe.height))
    width -= width % 2
    height = round(width * 16 / 9)
    height -= height % 2
    return (
        min(source_probe.width, source_probe.height) >= 720
        and (probe.width, probe.height) == (width, height)
        and probe.fps <= 60.0
    )


def _metadata(
    *, game: str, moment: dict[str, Any], research: dict[str, Any], kind: str
) -> tuple[str, str, list[str]]:
    evidence = moment.get("transcript_evidence") or []
    # daily_seo owns consistent, format-aware metadata. Supply only source
    # transcription as speech evidence; market research cannot create events.
    semantic = moment.get("semantic_evidence") or []
    summary = "; ".join(
        dict.fromkeys(
            str(item.get("description", "")).strip()
            for item in semantic
            if isinstance(item, dict) and item.get("description")
        )
    )
    # Spec 018 T25: the event type and a stable id let the Short's title use a human
    # phrase when the observed label is mechanical. The summary still goes to the
    # description unchanged.
    event = next(
        (
            str(item.get("moment_type") or "").upper()
            for item in semantic
            if isinstance(item, dict) and item.get("moment_type")
        ),
        "",
    )
    moment_key = hashlib.sha256(
        json.dumps(
            [
                game,
                kind,
                round(float(moment["start"]), 3),
                round(float(moment["end"]), 3),
                summary,
            ],
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    title, description, tags = build_media_metadata(
        game=game,
        moment={"transcript_evidence": evidence, "factual_summary": summary},
        research=research,
        kind=kind,
        naturalize=True,
        event=event or None,
        moment_key=moment_key,
    )
    start = int(moment["start"])
    end = int(moment["end"])
    if not title:
        return "", "", []
    # Include timing for SEO-generated speech descriptions without rewriting
    # their factual content, and preserve format-specific Short marker.
    if title and evidence:
        description += f"\n\nTrecho selecionado: {start // 60:02d}:{start % 60:02d}–{end // 60:02d}:{end % 60:02d}."
    return title, description, tags


def _low_value_marks(
    analysis: dict[str, Any], duration: float
) -> tuple[list[float], list[dict[str, float]]]:
    """High-confidence negative value signals (menu, loading, dead time...) that sit on a sampled frame.

    Returns the signal timestamps and the 5-second exclusion buckets around them.
    """
    from src.application.ports.ai_provider import ValueSignal

    negative = set(ValueSignal.NEGATIVE_SIGNALS) - {"SILENCE"}
    sampled_times = analysis.get("coverage_seconds") or []
    low_value_times: list[float] = []
    for signal in analysis.get("ai_analysis", {}).get("value_signals", []):
        if isinstance(signal, dict) and str(signal.get("signal_type", "")).upper() in negative:
            timestamp = _moment_seconds(signal)
            if (
                timestamp is not None
                and 0 <= timestamp < duration
                and float(signal.get("confidence") or 0) >= 0.7
                and any(abs(timestamp - sample) <= 1.5 for sample in sampled_times)
            ):
                low_value_times.append(timestamp)
    exclusions = []
    for stamp in low_value_times:
        start = int(stamp // 5) * 5
        exclusions.append({"start": start, "end": min(start + 5, duration)})
    return low_value_times, exclusions


def _mark_low_value(windows: list[dict[str, Any]], low_value_times: list[float]) -> None:
    for window in windows:
        if any(window["start"] <= ts < window["end"] for ts in low_value_times):
            window["low_value"] = True


def _label_opening_chapter(summary: dict[str, Any]) -> None:
    """Name the first chapter of an opening-led montage ``Abertura`` (spec 007 RF-10).

    The chapter writer always calls the first mark ``Início``. The text and its evidence
    report are relabelled together, so the recorded text hash keeps matching the file.
    """
    if summary.get("status") != "READY":
        return
    text_path, report_path = Path(summary["text_path"]), Path(summary["evidence_path"])
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if not report.get("chapters"):
        return
    report["chapters"][0]["title"] = "Abertura"
    _, _, later_marks = text_path.read_text(encoding="utf-8").partition("\n")
    content = f"00:00 Abertura\n{later_marks}".encode()
    report["text_sha256"] = hashlib.sha256(content).hexdigest()
    text_path.write_bytes(content)
    write_json_atomic(report_path, report)


def _narrative_short_moments(
    *,
    source: dict[str, Any],
    context: dict[str, Any],
    analysis: dict[str, Any],
    activity_windows: list[dict[str, Any]],
    semantic_events: list[dict[str, Any]],
    duration: float,
    work_dir: Path,
    source_probe: Any,
) -> list[dict[str, Any]]:
    """Discover signals separately from human-supplied narrative edit plans (spec 034)."""
    from src.application.services.live_priority_markers import intersects_priority
    from src.application.services.shorts_narrative_gate import evaluate_narrative_gate

    priority_windows = list(context.get("priority_windows") or [])
    partial = analysis.get("analysis_scope") == "priority_windows"
    scopes = analysis.get("analyzed_windows") or []

    def covered(start, end):
        return any(scope["start"] <= start <= end <= scope["end"] for scope in scopes)

    directory = work_dir / "analysis" / source["sha256"]
    review_path = directory / "narrative-reviewed.json"
    manifest_path = directory / "narrative-plan.json"
    source_id = str(context.get("live_id") or source["sha256"])
    owner = list(context.get("owner_segments") or [])
    owner_spans = [(float(row["start_s"]), float(row["end_s"])) for row in owner]
    signals = []
    for kind, rows in (
        ("speech", analysis.get("transcript_segments") or []),
        ("activity", activity_windows),
        ("sampled_event", semantic_events),
        ("owner", [{"start": a, "end": b} for a, b in owner_spans]),
    ):
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                raw_start = row.get("start", row.get("timestamp"))
                if raw_start is None:
                    continue
                start = float(raw_start)
                end = float(row.get("end", start))
            except (ValueError, TypeError):
                continue
            if 0 <= start <= end <= duration and (not partial or covered(start, end)):
                signals.append(
                    {
                        "kind": kind,
                        "start": start,
                        "end": end,
                        "signal": row,
                        "decision": "DISCOVERED",
                        "priority_marker": intersects_priority(start, end, priority_windows),
                    }
                )
    report_errors = []
    reviews = []
    if review_path.is_file():
        try:
            report = json.loads(review_path.read_text(encoding="utf-8"))
            if (
                not isinstance(report, dict)
                or report.get("source_sha256") != source["sha256"]
                or not isinstance(report.get("candidates"), list)
            ):
                raise ValueError("Review manifest does not match current source")
            reviews = report["candidates"]
        except (OSError, ValueError, TypeError) as exc:
            report_errors.append(str(exc))
    if not reviews and not report_errors:
        report_errors.append("Reviewed narrative plans absent.")
    evaluated = []
    eligible = []
    for candidate in reviews:
        result = evaluate_narrative_gate(candidate)
        row = {"candidate": candidate, "gate": result}
        evaluated.append(row)
        if not result["passed"]:
            continue
        segments = candidate["segments"]
        if partial and not all(covered(part["start"], part["end"]) for part in segments):
            row["gate"] = {
                **result,
                "passed": False,
                "decision": "REVIEW_REQUIRED",
                "errors": [*result["errors"], "Reviewed intervals outside analyzed priority scope"],
            }
            continue
        errors = []
        if any(
            part["sha256"] != source["sha256"]
            or part["source_id"] != source_id
            or part["end"] > duration
            for part in segments
        ):
            errors.append("Reviewed intervals do not match selected local source")
        # Experimental five-axis rubric; legacy four-axis scores cannot be mapped
        # without reviewer evidence. Critical zero is a veto even with a high total.
        rubric_keys = ("context", "payoff", "legibility", "factuality", "pace")
        scores = candidate.get("scores")
        if not isinstance(scores, dict) or any(
            type(scores.get(key)) is not int or not 0 <= scores[key] <= 2 for key in rubric_keys
        ):
            errors.append("Missing five-axis reviewer rubric scores (0-2)")
        else:
            if any(scores[key] == 0 for key in rubric_keys[:-1]):
                errors.append(
                    "Critical narrative rubric veto (context/payoff/legibility/factuality)"
                )
            if sum(scores[key] for key in rubric_keys) < 8:
                errors.append("Experimental narrative rubric total below 8/10")
        score_evidence = candidate.get("score_evidence")
        known_refs = {beat.get("evidence_ref") for beat in candidate["beats"]}
        if not isinstance(score_evidence, dict) or any(
            not isinstance(score_evidence.get(key), list)
            or not score_evidence[key]
            or any(not isinstance(ref, str) or ref not in known_refs for ref in score_evidence[key])
            for key in rubric_keys
        ):
            errors.append("Missing per-axis reviewer evidence references")
        # Without native geometry and audio do not even prepare a render here.
        # Framing and intelligibility still require post-render human review.
        if source_probe.width < 1080 or source_probe.height < 1920 or not source_probe.has_audio:
            errors.append("Source does not support native 1080x1920 with audio")
        if errors:
            row["gate"] = {
                **result,
                "passed": False,
                "decision": "REVIEW_REQUIRED",
                "errors": [*result["errors"], *errors],
            }
            continue
        start, end = segments[0]["start"], segments[-1]["end"]
        owner_priority = any(a == start and b == end for a, b in owner_spans)
        # Owner selection is priority only after the same review and quality checks.
        # Metadata uses reviewed descriptions, never raw discovery labels.
        beats = candidate["beats"]
        moment = {
            "start": start,
            "end": end,
            "segments": segments,
            "event_timestamp": beats[0]["start"],
            "episode_id": segments[0]["episode_id"],
            "moment_source": "owner" if owner_priority else "narrative_review",
            "semantic_evidence": [
                {"timestamp": beat["start"], "description": beat["description"]} for beat in beats
            ],
            "transcript_evidence": [],
            "narrative_edit_plan": candidate,
            "narrative_gate": result,
        }
        marked = any(
            intersects_priority(part["start"], part["end"], priority_windows) for part in segments
        )
        rank = (
            owner_priority,
            marked,
            sum(scores[key] for key in rubric_keys),
            result["preferred_duration"],
            -start,
        )
        eligible.append((rank, moment))
    eligible.sort(key=lambda pair: pair[0], reverse=True)
    # One candidate is a preparation ceiling; spec 033 owns the day-level reservation.
    moments = [eligible[0][1]] if eligible and int(context.get("shorts_limit", 1)) > 0 else []
    verified = list(moments)
    if moments and moments[0]["narrative_gate"]["duration_seconds"] < SHORT_MIN:
        report_errors.append("Verified plan retained; duration below local renderer minimum.")
        moments = []
    write_json_atomic(
        manifest_path,
        {
            "schema": 1,
            "source_id": source_id,
            "source_sha256": source["sha256"],
            "source_duration_seconds": duration,
            "analysis_scope": "PRIORITY_WINDOWS" if partial else "FULL_SOURCE",
            "analyzed_windows": scopes if partial else [{"start": 0, "end": duration}],
            "decision": "EDIT_PLAN_VERIFIED" if verified else "REVIEW_REQUIRED",
            "draft_render_eligible": bool(moments),
            "signals": sorted(signals, key=lambda row: (not row["priority_marker"], row["start"])),
            "priority_windows": priority_windows,
            "evaluated": evaluated,
            "errors": report_errors,
            "selected": [m["narrative_edit_plan"] for m in verified],
            "upload_allowed": False,
            "review_input_path": str(review_path),
            "note": "Discovery is not editorial evidence. Only reviewed plans may produce local drafts.",
        },
    )
    return moments


def prepare_daily_media(
    *,
    source: dict[str, Any],
    context: dict[str, Any],
    kind: str,
    work_dir: Path,
    research: dict[str, Any],
) -> list[dict[str, Any]]:
    """Analyze and render local daily candidates. No network or channel writes."""
    if kind not in {"shorts", "cuts", "gameplay"}:
        raise ValueError("kind must be shorts, cuts, or gameplay")
    source_path = Path(source["path"]).expanduser().resolve()
    if not source_path.is_file() or _sha256(source_path) != source.get("sha256"):
        raise ValueError("source missing or SHA-256 changed since selection")
    source_probe = FFProbeWrapper.probe_video(str(source_path))
    if min(source_probe.width, source_probe.height) < 720:
        raise ValueError("source resolution is below existing 720p minimum")
    from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID

    narrative_required = (
        kind == "shorts" and context.get("channel_id") == BERTO_EDITORIAL_CHANNEL_ID
    )
    work_dir = Path(work_dir).expanduser().resolve()
    reviewed = work_dir / "analysis" / source["sha256"] / "reviewed-scenes.json"
    partial_analysis = None
    if (
        narrative_required
        and context.get("priority_windows")
        and not context.get("_priority_fallback")
    ):
        from src.application.services.priority_window_analysis import analyze_priority_windows

        try:
            partial_analysis = analyze_priority_windows(source, work_dir, context)
        except (ValueError, OSError, subprocess.SubprocessError, KeyError, RuntimeError):
            # Unsupported or failed targeted analysis may fall back to the complete
            # source; never claim that a partial scope was scanned successfully.
            partial_analysis = None
    analysis = partial_analysis or _analysis(
        source,
        work_dir,
        {
            **context,
            "use_reviewed_scenes": reviewed.is_file()
            and kind == "shorts"
            and not narrative_required,
        },
    )
    semantic_events = analysis.get("semantic_events") or _matched_semantic_events(analysis)
    game_events = analyze_game_events(source, analysis, work_dir, context)
    semantic_events = [
        *semantic_events,
        *(
            row["event"]
            for row in game_events["windows"]
            if row.get("status") == "CORROBORATED" and row.get("event")
        ),
    ]
    if not partial_analysis:
        write_chapters(
            work_dir / "chapters.txt",
            source_sha256=source["sha256"],
            media_sha256=source["sha256"],
            media_duration=float(source_probe.duration_seconds),
            analysis=analysis,
            semantic_events=semantic_events,
        )
    maximum = {"shorts": SHORT_MAX, "cuts": CUT_MAX, "gameplay": GAMEPLAY_MAX}[kind]
    padding = 15.0 if kind == "shorts" else 90.0
    detected = _segments(
        analysis,
        float(source_probe.duration_seconds),
        AUTO_GAMEPLAY_MAX if kind == "gameplay" else maximum,
        padding_after=padding,
    )
    activity_windows = _attach_semantics(analysis.get("activity_windows", []), semantic_events)
    low_value_times, exclusions = _low_value_marks(analysis, float(source_probe.duration_seconds))
    _mark_low_value(activity_windows, low_value_times)
    reviewed_shorts = []
    if kind == "shorts" and reviewed.is_file() and not narrative_required:
        report = json.loads(reviewed.read_text(encoding="utf-8"))
        if report["source_sha256"] != source["sha256"]:
            raise ValueError("Revisão pertence a outra fonte.")
        for scene in report["scenes"]:
            start, end, stamp = scene["start"], scene["end"], scene["timestamp"]
            if not (
                0 <= start <= stamp < end <= source_probe.duration_seconds
                and SHORT_MIN <= end - start <= SHORT_MAX
            ):
                raise ValueError("Intervalo de cena revisada inválido.")
            reviewed_shorts.append(
                {
                    "start": start,
                    "end": end,
                    "event_timestamp": stamp,
                    "episode_id": scene.get("episode_id"),
                    "semantic_evidence": [scene],
                    "transcript_evidence": [],
                }
            )
    if narrative_required:
        maximum = 60.0
        moments = _narrative_short_moments(
            source=source,
            context=context,
            analysis=analysis,
            activity_windows=activity_windows,
            semantic_events=semantic_events,
            duration=float(source_probe.duration_seconds),
            work_dir=work_dir,
            source_probe=source_probe,
        )
        if partial_analysis and not moments:
            manifest = json.loads(
                (work_dir / "analysis" / source["sha256"] / "narrative-plan.json").read_text(
                    encoding="utf8"
                )
            )
            # A review file is not proof that the marked scope is exhausted:
            # it may be malformed, stale, incomplete, or cover another interval.
            # Only a genuinely empty, successfully sampled scope may widen the
            # search automatically. No trusted review-exhaustion contract exists yet.
            scopes = partial_analysis.get("analyzed_windows") or []
            samples = partial_analysis.get("coverage_seconds") or []
            empty_scope = (
                not manifest["signals"]
                and not manifest["selected"]
                and partial_analysis.get("transcript_status") in {"AVAILABLE", "NO_SPEECH"}
                and bool(scopes)
                and all(
                    any(scope["start"] <= at < scope["end"] for at in samples) for scope in scopes
                )
            )
            if empty_scope:
                return prepare_daily_media(
                    source=source,
                    context={**context, "_priority_fallback": True},
                    kind=kind,
                    work_dir=work_dir,
                    research=research,
                )
            # Unresolved discoveries or incomplete scope evidence preserve
            # REVIEW_REQUIRED; do not silently scan the whole live.
    elif kind == "shorts":
        # Spec 007 RF-06: Shorts per live come from the post-live policy; five without it.
        limit = int(context.get("shorts_limit") or SHORTS_LIMIT)
        # RF-09: owner segments and reviewed scenes go first, as chosen; the automatic
        # confirmed moments follow, best score first instead of first in the recording.
        automatic = sorted(
            _activity_moments(
                activity_windows, float(source_probe.duration_seconds), kind, limit=limit
            ),
            key=lambda moment: moment["rank_score"],
            reverse=True,
        )
        moments = _rank_short_moments(
            list(context.get("owner_segments") or []),
            detected,
            reviewed_shorts + automatic,
            duration=float(source_probe.duration_seconds),
            maximum=maximum,
            transcript=list(analysis.get("transcript_segments") or []),
            limit=limit,
        )
    elif kind == "cuts" and context.get("owner_cuts"):
        moments = _owner_cut_moments(
            list(context["owner_cuts"]), duration=float(source_probe.duration_seconds)
        )
    elif kind == "gameplay" and context.get("owner_gameplay"):
        openings = context.get("owner_gameplay_opening") or []
        moments = _owner_cut_moments(
            list(context["owner_gameplay"]),
            duration=float(source_probe.duration_seconds),
            minimum=GAMEPLAY_MIN,
            maximum=GAMEPLAY_MAX,
            opening=openings[0][0] if openings and openings[0] else None,
        )
    elif activity_windows:
        moments = _activity_moments(
            activity_windows,
            float(source_probe.duration_seconds),
            kind,
            priority_windows=list(context.get("priority_windows") or []),
        )
    elif kind == "cuts":
        moments = _longform_groups(detected, target_min=CUT_MIN, maximum=CUT_MAX, max_gap=60.0)
    elif kind == "gameplay":
        moments = _longform_groups(
            detected, target_min=GAMEPLAY_MIN, maximum=AUTO_GAMEPLAY_MAX, max_gap=90.0
        )
    else:
        moments = [item for item in detected if 15.0 <= item["end"] - item["start"] <= maximum][:5]
    for moment in moments:
        if moment.get("activity_windows"):
            moment["transcript_evidence"] = [
                row
                for row in analysis.get("transcript_segments", [])
                if isinstance(row, dict)
                and row.get("text")
                and float(row.get("start", -1)) >= moment["start"]
                and float(row.get("end", -1)) <= moment["end"]
            ]
        if not moment.get("semantic_evidence"):
            moment["semantic_evidence"] = [
                event
                for event in semantic_events
                if moment["start"] <= event["timestamp"] < moment["end"]
            ]
        # Exclude explicitly low-value sampled episodes only when semantic
        # evidence positively identifies them; generic activity stays intact.
        moment["activity_windows"] = [
            w
            for w in moment.get("activity_windows", [])
            if not any(w["start"] <= ts < w["end"] for ts in low_value_times)
        ]
        moment["semantic_evidence"] = [
            e
            for e in moment.get("semantic_evidence", [])
            if moment["start"] <= e["timestamp"] < moment["end"]
        ]
    results: list[dict[str, Any]] = []
    game = str(context.get("game") or "Gameplay")
    for moment in moments:
        render_segments = moment.get("segments", [moment])
        if exclusions and kind != "shorts" and moment.get("moment_source") != "owner":
            render_segments = [
                part
                for segment in render_segments
                for part in _keep_around_exclusions(segment["start"], segment["end"], exclusions)
            ]
        kept_duration = sum(item["end"] - item["start"] for item in render_segments)
        if kept_duration < {"shorts": SHORT_MIN, "cuts": CUT_MIN, "gameplay": 15.0}[kind]:
            continue
        target_min = {"shorts": SHORT_MIN, "cuts": CUT_MIN, "gameplay": GAMEPLAY_MIN}[kind]
        if kept_duration < target_min and exclusions:
            moment["duration_exception"] = (
                "trechos de baixo valor removidos conforme evidência visual"
            )
        moment["semantic_evidence"] = [
            event
            for event in moment.get("semantic_evidence", [])
            if any(part["start"] <= event["timestamp"] < part["end"] for part in render_segments)
        ]
        moment["transcript_evidence"] = [
            line
            for line in moment.get("transcript_evidence", [])
            if any(
                part["start"] <= line.get("start", part["start"])
                and line.get("end", part["end"]) <= part["end"]
                for part in render_segments
            )
        ]
        candidate_id = hashlib.sha256(
            json.dumps(
                {
                    "source": source["sha256"],
                    "kind": kind,
                    "segments": [
                        [round(x["start"], 3), round(x["end"], 3)] for x in render_segments
                    ],
                    "schema": _ANALYSIS_SCHEMA,
                    **({"narrative": moment["narrative_edit_plan"]} if narrative_required else {}),
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()[:20]
        output = work_dir / "rendered" / kind / f"{candidate_id}.mp4"
        if narrative_required:
            output = work_dir / "drafts" / kind / f"{candidate_id}.mp4"
        minimum = (
            15.0
            if kind == "gameplay" and moment.get("duration_exception")
            else {"shorts": SHORT_MIN, "cuts": CUT_MIN, "gameplay": GAMEPLAY_MIN}[kind]
        )
        title, description, tags = _metadata(game=game, moment=moment, research=research, kind=kind)
        owner_title = str(context.get("owner_short_title") or "").strip()
        if (
            kind in {"shorts", "gameplay"}
            and moment.get("moment_source") == "owner"
            and owner_title
        ):
            # Owner order: a hook the owner wrote for the segment they chose is the observed
            # summary, so it goes through the same builder as any other Short. It wins over a
            # title built from the speech inside the segment (2026-12-10: the transcript line
            # had replaced the owner's hook on a segment with speech).
            title, description, tags = build_media_metadata(
                game=game,
                moment={"transcript_evidence": [], "factual_summary": owner_title},
                research=research,
                kind=kind,
            )
        if not title and moment.get("moment_source") == "owner":
            stamp = int(moment["start"])
            label = "Gameplay" if kind == "gameplay" else "Corte"
            title = f"{game} | {label}: aguardando revisão editorial ({stamp // 60:02d}:{stamp % 60:02d})"
            description = (
                f"{label} escolhido pelo dono; título e descrição aguardam revisão editorial."
            )
            tags = [game]
        if not title:
            continue
        try:
            qc, video_digest = _render_locked(
                source_path=source_path,
                source=source,
                output=output,
                kind=kind,
                segments=render_segments,
                minimum=minimum,
                maximum=maximum,
                source_probe=source_probe,
                **({"narrative_draft": True} if narrative_required else {}),
            )
        except Exception as exc:
            if not narrative_required:
                raise
            plan_path = work_dir / "analysis" / source["sha256"] / "narrative-plan.json"
            pending = json.loads(plan_path.read_text(encoding="utf-8"))
            pending["draft_render_eligible"] = False
            pending["errors"].append(f"Verified plan retained; local draft failed: {exc}")
            write_json_atomic(plan_path, pending)
            continue
        chapters = {}
        if kind in {"cuts", "gameplay"}:
            chapters["chapters"] = write_chapters(
                output.with_suffix(".chapters.txt"),
                source_sha256=source["sha256"],
                media_sha256=video_digest,
                media_duration=float(qc["duration_seconds"]),
                analysis=analysis,
                semantic_events=semantic_events,
                kept_segments=render_segments,
            )
            if moment.get("opening"):
                # The opening is the first kept segment, so later marks are already shifted.
                _label_opening_chapter(chapters["chapters"])
        from src.application.services.daily_research import _utf8_limit

        tail = []
        place = " · ".join(str(context[key]) for key in ("platform", "map") if context.get(key))
        if place:
            tail.append(place)
        if context.get("live_id"):
            tail.append(f"Live de origem: https://youtu.be/{context['live_id']}")
        chapter_file = chapters.get("chapters", {}).get("text_path")
        if chapter_file:
            tail.append(Path(chapter_file).read_text(encoding="utf-8").strip())
        suffix = "".join("\n\n" + line for line in tail)
        description = _utf8_limit(description, max(0, 5000 - len(suffix.encode()))) + suffix
        offset = 0.0
        timeline = []
        for part in render_segments:
            length = part["end"] - part["start"]
            timeline.append(
                {
                    "source_start": part["start"],
                    "source_end": part["end"],
                    "edited_start": offset,
                    "edited_end": offset + length,
                }
            )
            offset += length
        evidence = {
            **(
                {
                    "narrative_edit_plan": moment["narrative_edit_plan"],
                    "narrative_gate": moment["narrative_gate"],
                    "publication_allowed": False,
                }
                if narrative_required
                else {}
            ),
            "edit_timeline": timeline,
            "source_sha256": source["sha256"],
            "analysis_schema": _ANALYSIS_SCHEMA,
            "analysis_scope": "PRIORITY_WINDOWS" if partial_analysis else "FULL_SOURCE",
            "analysis_coverage_seconds": analysis.get("coverage_seconds", []),
            "transcript_status": analysis.get("transcript_status"),
            "transcript_segments": moment.get("transcript_evidence", []),
            "visual_activity_timestamps": moment.get("visual_evidence", []),
            "semantic_events": moment.get("semantic_evidence", []),
            "local_game_event_review": {
                "status": game_events["status"],
                "reason": game_events.get("reason"),
                "windows": [
                    review
                    for review in game_events["windows"]
                    if any(
                        part["start"] < review["end"] and review["start"] < part["end"]
                        for part in render_segments
                    )
                ],
            },
            "activity_windows": moment.get("activity_windows", []),
            "pacing": _pacing_report(moment),
            "cleanup_paths": {
                "analysis_cache": analysis.get("analysis_cache")
                or str(work_dir / "analysis" / source["sha256"] / "analysis.json"),
                "rendered_candidate": str(output),
                "render_manifest": str(output.with_suffix(output.suffix + ".manifest.json")),
                "cleanup_status": "retained; no cleanup performed",
            },
            "duration_exception": moment.get("duration_exception"),
            "render_segments": [{"start": x["start"], "end": x["end"]} for x in render_segments],
            "market_terms_used": [tag for tag in tags if tag not in {game, "gameplay"}],
            "metadata_basis": (
                "sampled-frame vision description and/or quoted source transcription"
                if moment.get("semantic_evidence")
                else "quoted source transcription with game label from session context"
                if moment.get("transcript_evidence")
                else "measured audiovisual activity and session game label"
            ),
        }
        results.append(
            {
                "candidate_id": candidate_id,
                "kind": kind,
                **(
                    {"status": "RENDER_REVIEW_REQUIRED", "draft_only": True}
                    if narrative_required
                    else {}
                ),
                "source_path": str(source_path),
                "source_sha256": source["sha256"],
                "video_path": str(output),
                "video_sha256": video_digest,
                "title": title,
                "title_niche_check": niche_title_check(title, game=game, kind=kind),
                "description": description,
                "tags": tags,
                **chapters,
                "evidence": evidence,
                "qc": {
                    "passed": True,
                    "ffprobe": qc,
                    "local_only": True,
                    "published": False,
                    "source_resolution": [source_probe.width, source_probe.height],
                    "source_fps": source_probe.fps,
                    "upscaled": False,
                },
                "start_seconds": moment["start"],
                "end_seconds": moment["end"],
                "moment_source": moment.get("moment_source", "activity"),
            }
        )
    return results


def _pacing_report(moment: dict[str, Any]) -> dict[str, Any]:
    """Summarize measured activity density for human review, without event claims."""
    windows = sorted(
        (row for row in moment.get("activity_windows", []) if isinstance(row, dict)),
        key=lambda row: float(row.get("start", 0)),
    )
    duration = max(0.0, float(moment.get("end", 0)) - float(moment.get("start", 0)))
    covered = sum(
        max(
            0.0,
            min(float(row.get("end", 0)), float(moment.get("end", 0)))
            - max(float(row.get("start", 0)), float(moment.get("start", 0))),
        )
        for row in windows
    )
    gaps = [
        max(0.0, float(right.get("start", 0)) - float(left.get("end", 0)))
        for left, right in zip(windows, windows[1:], strict=False)
    ]
    return {
        "measured_activity_window_count": len(windows),
        "measured_activity_coverage_seconds": round(min(duration, covered), 2),
        "measured_activity_coverage_ratio": round(min(1.0, covered / duration), 3)
        if duration
        else 0.0,
        "largest_gap_seconds": round(max(gaps, default=0.0), 2),
        "review_gate": (
            "PASS"
            if windows and duration > 0
            else "PASS_TRANSCRIPT_EVIDENCE"
            if moment.get("transcript_evidence") and duration > 0
            else "INSUFFICIENT_ACTIVITY_EVIDENCE"
        ),
    }
