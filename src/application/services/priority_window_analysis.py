"""Bounded, local-only discovery on already verified canonical VOD windows.

Caller must verify the complete VOD/source hash via windows_for_source and pass
only its returned windows. No external vision calls, no source chapter claims.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import TypedDict

from src.application.services.daily_session_store import file_lock
from src.application.services.learning.ledger_store import write_json_atomic
from src.infrastructure.ai.local_visual_provider import LocalVisualAiProvider
from src.infrastructure.audio.whisper_transcription_service import WhisperTranscriptionService
from src.infrastructure.video.ffmpeg_processor import FrameSample
from src.infrastructure.video.ffprobe import FFProbeWrapper


class _TranscriptSegment(TypedDict):
    start: float
    end: float
    text: str


def merged_intervals(
    windows: list[dict], duration: float, live_id: str
) -> list[tuple[float, float]]:
    """Union overlapping/touching marked spans; reject inconsistent evidence."""
    if not math.isfinite(duration) or duration <= 0 or not live_id:
        raise ValueError("Canonical timeline required")
    spans = []
    for row in windows:
        if row.get("live_id") != live_id or row.get("priority") != "OWNER_DISCOVERY_ONLY":
            raise ValueError("Unverified marker")
        start, end = float(row["start_seconds"]), float(row["end_seconds"])
        if not (0 <= start < end <= duration):
            raise ValueError("Invalid marker bounds")
        spans.append((start, end))
    merged: list[tuple[float, float]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _run(args: list[str], timeout: float = 120) -> str:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=True)
    return result.stderr


def _base(path: Path, start: float, length: float) -> list[str]:
    # Accurate seek is FFmpeg's default when decoding; input duration bounds
    # demuxing and output duration bounds samples. No -c copy / approximate GOP cut.
    return [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-y",
        "-ss",
        f"{start:.6f}",
        "-t",
        f"{length:.6f}",
        "-i",
        str(path),
        "-t",
        f"{length:.6f}",
    ]


def _measure(path: Path, start: float, end: float, has_audio: bool) -> list[dict]:
    length = end - start
    buckets: dict[int, dict] = {}

    def parse(log: str, name: str, pattern: str, threshold: float) -> None:
        stamp = None
        for line in log.splitlines():
            match = re.search(r"pts_time:([0-9.eE+-]+)", line)
            if match:
                stamp = float(match.group(1))
            match = re.search(pattern, line)
            if match and stamp is not None and 0 <= stamp < length:
                value = float(match.group(1))
                if value >= threshold:
                    index = int(stamp // 5)
                    row = buckets.setdefault(
                        index,
                        {
                            "start": start + index * 5,
                            "end": min(end, start + (index + 1) * 5),
                        },
                    )
                    row[name] = max(row.get(name, value), value)

    base = _base(path, start, length)
    timeout = max(120, length * 4)
    visual = _run(
        base
        + [
            "-map",
            "0:v:0",
            "-vf",
            "fps=2,scale=160:-2,select='gte(scene,0.08)',metadata=print",
            "-f",
            "null",
            "-",
        ],
        timeout,
    )
    parse(visual, "scene_score", r"lavfi.scene_score=([0-9.]+)", 0.08)
    if has_audio:
        audio = _run(
            base
            + [
                "-map",
                "0:a:0",
                "-af",
                "aresample=8000,asetnsamples=n=40000:p=0,astats=metadata=1:reset=1,ametadata=print",
                "-f",
                "null",
                "-",
            ],
            timeout,
        )
        parse(audio, "peak_db", r"lavfi.astats.Overall.Peak_level=(-?[0-9.]+)", -30)
        parse(audio, "audio_rms_db", r"lavfi.astats.Overall.RMS_level=(-?[0-9.]+)", -35)
    for row in buckets.values():
        visual_score = max(0.0, min(1.0, row.get("scene_score", 0.0) / 0.30))
        audio_score = max(0.0, min(1.0, (row.get("audio_rms_db", -60.0) + 60.0) / 40.0))
        basis = [k for k in ("scene_score", "audio_rms_db") if k in row]
        row["activity_score"] = round((visual_score + audio_score) / max(len(basis), 1), 3)
        row["activity_basis"] = basis
        if "scene_score" in row:
            row["visual_sampling"] = "two_frames_per_second"
        if "peak_db" in row and "audio_rms_db" in row:
            row["crest_db"] = row["peak_db"] - row["audio_rms_db"]
    return [buckets[k] for k in sorted(buckets)]


def analyze_priority_windows(source: dict, work_dir: Path, context: dict) -> dict | None:
    """Return partial analysis with global source seconds; return None otherwise.

    Only call with canonical verified windows from the session ledger. Existing
    full analysis cache is never overwritten. The caller decides whether a
    fallback full scan is warranted and must not label partial source chapters.
    """
    if not context.get("priority_windows"):
        return None
    # Respect existing explicit external provider settings without spending credits.
    if os.getenv("DAILY_VISION_PROVIDER", "local").strip().lower() not in ("", "local"):
        return None
    path = Path(source["path"]).resolve()
    probe = FFProbeWrapper.probe_video(str(path))
    duration = float(probe.duration_seconds)
    if abs(duration - float(source["duration_seconds"])) > 0.05:
        return None
    intervals = merged_intervals(
        context["priority_windows"], duration, str(context.get("live_id") or "")
    )
    # Clear source timestamp base is required for rebasing.
    info = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=start_time:stream=codec_type,start_time",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    times = json.loads(info.stdout)
    format_start = float(times["format"]["start_time"])
    if abs(format_start) > 0.05 or any(
        abs(float(s["start_time"]) - format_start) > 0.05
        for s in times["streams"]
        if s["codec_type"] in ("video", "audio")
    ):
        return None
    language = str(context.get("language") or "pt").split("-")[0].lower()
    whisper_enabled = bool(context.get("enable_whisper", False))
    key = hashlib.sha256(
        json.dumps([1, intervals, language, whisper_enabled], sort_keys=True).encode()
    ).hexdigest()
    directory = Path(work_dir) / "analysis" / source["sha256"] / "priority" / key
    directory.mkdir(parents=True, exist_ok=True)
    cache = directory / "analysis.json"
    with file_lock(directory / ".analysis.lock"):
        if cache.is_file():
            try:
                raw = json.loads(cache.read_text(encoding="utf-8"))
                if (
                    isinstance(raw, dict)
                    and raw.get("source_sha256") == source["sha256"]
                    and raw.get("scope_key") == key
                    and raw.get("analysis_scope") == "priority_windows"
                ):
                    return raw
            except (KeyError, ValueError, OSError):
                pass
        frames = []
        activities = []
        transcript_segments: list[_TranscriptSegment] = []
        transcript_errors = []
        statuses = []
        for index, (start, end) in enumerate(intervals):
            length = end - start
            region = directory / str(index)
            region.mkdir(exist_ok=True)
            # Every sample seeks the actual original. This is bounded even for 4K;
            # no proxy is created for the full file. Sample <=100 frames per region.
            count = min(100, max(1, math.ceil(length / 2)))
            for n in range(count):
                timestamp = start + length * n / count
                frame_path = region / f"frame_{n:04d}.jpg"
                _run(
                    _base(path, timestamp, min(end - timestamp, 1.0))
                    + ["-map", "0:v:0", "-frames:v", "1", "-vf", "scale=320:-1", str(frame_path)]
                )
                if frame_path.is_file() and frame_path.stat().st_size:
                    frames.append(
                        FrameSample(str(frame_path), timestamp, probe.width, probe.height)
                    )
            activities.extend(_measure(path, start, end, probe.has_audio))
            if not whisper_enabled or not probe.has_audio:
                statuses.append("UNAVAILABLE")
                continue
            audio_path = region / "audio.wav"
            try:
                _run(
                    _base(path, start, length)
                    + [
                        "-map",
                        "0:a:0",
                        "-vn",
                        "-af",
                        "aresample=16000:async=1:first_pts=0",
                        "-acodec",
                        "pcm_s16le",
                        str(audio_path),
                    ],
                    max(120, length * 4),
                )
                whisper = WhisperTranscriptionService(
                    model_size="small", device="cpu", compute_type="int8", language=language
                )
                result = whisper.transcribe(str(audio_path))
                transcript_segments.extend(
                    {
                        "start": start + seg.start_seconds,
                        "end": start + seg.end_seconds,
                        "text": seg.text,
                    }
                    for seg in result.segments
                    if 0 <= seg.start_seconds < seg.end_seconds <= length
                )
                statuses.append("AVAILABLE" if result.full_text.strip() else "NO_SPEECH")
            except Exception as exc:
                statuses.append("FAILED")
                transcript_errors.append(type(exc).__name__)
        if not frames:
            return None
        text = " ".join(row["text"] for row in transcript_segments)
        visual = asyncio.run(
            LocalVisualAiProvider().analyze_video(
                text, {"duration_seconds": duration}, {"frame_samples": frames}
            )
        )
        scopes = [{"start": start, "end": end} for start, end in intervals]
        # Local scene envelopes may straddle disjoint markers. Omit them rather
        # than extrapolating a frame score across unanalyzed time.
        scenes: list[dict] = []
        raw = {
            "analysis_scope": "priority_windows",
            "analyzed_windows": scopes,
            "source_sha256": source["sha256"],
            "scope_key": key,
            "analysis_cache": str(cache),
            "probe": asdict(probe),
            "transcript": text,
            "transcript_status": (
                "FAILED"
                if "FAILED" in statuses
                else "AVAILABLE"
                if text
                else "NO_SPEECH"
                if "NO_SPEECH" in statuses
                else "UNAVAILABLE"
            ),
            "transcript_error": ", ".join(transcript_errors) or None,
            "transcript_segments": transcript_segments,
            "ai_analysis": {
                "key_moments": [
                    {
                        "timestamp": {"milliseconds": m.timestamp.milliseconds},
                        "moment_type": m.moment_type,
                        "description": m.description,
                        "confidence": m.confidence,
                    }
                    for m in visual.key_moments
                ],
                "value_signals": [],
                "scenes": scenes,
                "engagement_score": visual.engagement_score,
                "capability": visual.capability,
            },
            "frame_samples": [asdict(frame) for frame in frames],
            "coverage_seconds": [frame.timestamp_seconds for frame in frames],
            "activity_windows": activities,
            "semantic_events": [],
        }
        write_json_atomic(cache, raw)
        return raw
