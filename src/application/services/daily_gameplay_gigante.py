"""Gameplay gigante (spec 005): best moments of every part of a live in one video.

Local only. Nothing here writes to YouTube: the result is a ``gameplay``
candidate in a compilation session, published later by ``publicar``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.application.services import daily_media
from src.application.services.channel_profile import load_channel_profile
from src.application.services.daily_media_limits import is_provisional_title
from src.application.services.daily_session_store import (
    SAO_PAULO,
    DailySessionError,
    DailySessionStore,
    file_lock,
    write_json,
)
from src.application.services.shorts_metadata_generator import fit_tags, tag_list_cost
from src.infrastructure.video.ffprobe import FFProbeWrapper


def _brand_tags() -> list[str]:
    profile = load_channel_profile()
    return [tag for tag in (profile.community, profile.name) if tag]


TARGET_DEFAULT_MINUTES = 60
TARGET_MIN_MINUTES = 20
TARGET_MAX_MINUTES = 75
MIN_SHARE = 0.10
MAX_SHARE = 0.60
SEGMENT_MIN = 20.0
SEGMENT_MAX = 240.0
MERGE_GAP = 5.0
UNIT_MAX_SEGMENTS = 10
RENDERER = "daily-gigante-v2-no-upscale"
COMMAND = "preparar a gameplay gigante"
MIN_SOURCE_HEIGHT = 1080
MIN_SOURCE_WIDTH = 1920
_GROUP_GAP = 15.0
_PAD = 8.0
_COMBAT = {"COMBAT", "DEATH", "EXPLOSION"}
_OTHER_EVENTS = {"HUMOR", "FUNNY", "RESCUE", "ADVANCE"}
_NEGATIVE_EVENTS = {"MENU", "GAME_MASTER"}


def validate_target_minutes(minutes: int | None) -> int:
    value = TARGET_DEFAULT_MINUTES if minutes is None else minutes
    if not TARGET_MIN_MINUTES <= value <= TARGET_MAX_MINUTES:
        raise DailySessionError(
            f"--alvo-min precisa ficar entre {TARGET_MIN_MINUTES} e {TARGET_MAX_MINUTES} minutos."
        )
    return value


def default_min_seconds(target_seconds: float) -> float:
    """Least good footage worth rendering: 75% of the target, capped at 45 min."""
    return min(45 * 60.0, 0.75 * target_seconds)


# --------------------------------------------------------------------------- T1


@dataclass
class Selection:
    """Chosen segments in chronological order plus the audit of the share rule."""

    segments: list[dict[str, Any]]
    part_seconds: list[float]
    total_seconds: float
    target_seconds: float
    share_exceptions: list[dict[str, Any]] = field(default_factory=list)


def _merge(rows: list[dict[str, Any]], gap: float, limit: float | None) -> list[dict[str, Any]]:
    """Join rows closer than ``gap`` seconds (or overlapping); keep the best row's reason."""
    merged: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda item: (item["start"], item["end"])):
        if (
            merged
            and row["start"] - merged[-1]["end"] < gap
            and (limit is None or max(row["end"], merged[-1]["end"]) - merged[-1]["start"] <= limit)
        ):
            last = merged[-1]
            if row["score"] > last["score"]:
                last.update({k: v for k, v in row.items() if k not in {"start", "end"}})
            last["end"] = max(last["end"], row["end"])
        else:
            merged.append(dict(row))
    return merged


def _normalize_part(
    rows: Sequence[dict[str, Any]],
    index: int,
    *,
    min_segment: float,
    max_segment: float,
    merge_gap: float,
) -> list[dict[str, Any]]:
    clean = []
    for row in rows:
        start, end = float(row["start"]), float(row["end"])
        if not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end <= start:
            continue
        clean.append(
            {
                **row,
                "start": start,
                "end": end,
                "score": float(row.get("score") or 0.0),
                "part": index,
            }
        )
    pool = []
    for row in _merge(clean, merge_gap, None):
        span = row["end"] - row["start"]
        slices = max(1, math.ceil(span / max_segment))
        # One shared boundary list keeps adjacent slices exactly contiguous.
        bounds = [row["start"] + i * span / slices for i in range(slices)] + [row["end"]]
        for i in range(slices):
            piece = {**row, "start": bounds[i], "end": bounds[i + 1]}
            if piece["end"] - piece["start"] >= min_segment:
                pool.append(piece)
    return pool


def select_best_moments(
    parts: Sequence[Sequence[dict[str, Any]]],
    target_seconds: float = 3600.0,
    *,
    min_share: float = MIN_SHARE,
    max_share: float = MAX_SHARE,
    min_segment: float = SEGMENT_MIN,
    max_segment: float = SEGMENT_MAX,
    merge_gap: float = MERGE_GAP,
) -> Selection:
    """Pick the best scored segments across all parts, chronologically, up to the target.

    Each part is a list of rows with ``start``, ``end``, ``score``, ``source_sha256``,
    ``session_id`` and ``reason``. Segments never overlap, last from ``min_segment`` to
    ``max_segment`` seconds, and neighbours closer than ``merge_gap`` are joined. No part
    gets less than ``min_share`` or more than ``max_share`` of the target, except a part
    too short to reach it (everything good it has enters) and the case where the other
    parts cannot fill the target; both are recorded in ``share_exceptions``.
    """
    if target_seconds <= 0:
        raise ValueError("target_seconds must be positive")
    pools = [
        _normalize_part(
            rows, index, min_segment=min_segment, max_segment=max_segment, merge_gap=merge_gap
        )
        for index, rows in enumerate(parts)
    ]
    count = len(pools)
    available = [sum(r["end"] - r["start"] for r in pool) for pool in pools]
    min_cap, max_cap = min_share * target_seconds, max_share * target_seconds
    used = [0.0] * count
    chosen: list[list[dict[str, Any]]] = [[] for _ in pools]
    taken: set[tuple[int, int]] = set()
    total = 0.0

    def ranked(index: int) -> list[tuple[int, dict[str, Any]]]:
        return sorted(
            enumerate(pools[index]), key=lambda item: (-item[1]["score"], item[1]["start"])
        )

    def take(index: int, position: int, row: dict[str, Any]) -> float:
        taken.add((index, position))
        chosen[index].append(row)
        length = float(row["end"]) - float(row["start"])
        used[index] += length
        return length

    # 1) every part gets its minimum share (or everything it has, when short)
    for index in range(count):
        goal = min(min_cap, available[index])
        for position, row in ranked(index):
            if used[index] >= goal:
                break
            total += take(index, position, row)

    # 2) best remaining segments overall, respecting the per-part ceiling
    everything = sorted(
        ((i, p, row) for i in range(count) for p, row in enumerate(pools[i])),
        key=lambda item: (-item[2]["score"], item[0], item[2]["start"]),
    )
    for relax in (False, True):
        if relax and total >= target_seconds:
            break
        for index, position, row in everything:
            if (index, position) in taken:
                continue
            length = row["end"] - row["start"]
            if total + length > target_seconds:
                continue
            if not relax and used[index] + length > max_cap:
                continue
            total += take(index, position, row)

    final: list[dict[str, Any]] = []
    for index in range(count):
        final.extend(_merge(chosen[index], merge_gap, max_segment))
    final.sort(key=lambda row: (row["part"], row["start"]))
    for row in final:
        row["duration"] = round(row["end"] - row["start"], 3)
    part_seconds = [
        round(sum(r["end"] - r["start"] for r in final if r["part"] == i), 3) for i in range(count)
    ]
    total_seconds = round(sum(part_seconds), 3)

    exceptions = []
    for index in range(count):
        share = part_seconds[index] / total_seconds if total_seconds else 0.0
        session_id = next((r.get("session_id") for r in pools[index]), None) or next(
            (r.get("session_id") for r in parts[index] if r.get("session_id")), None
        )
        reason = None
        if available[index] == 0:
            reason = "no_usable_footage"
        elif share < min_share - 1e-9:
            reason = "part_too_short"
        elif share > max_share + 1e-9:
            reason = "single_part" if count == 1 else "other_parts_insufficient"
        if reason:
            exceptions.append(
                {
                    "part": index,
                    "session_id": session_id,
                    "share": round(share, 4),
                    "reason": reason,
                    "share_exception": True,
                }
            )
    return Selection(final, part_seconds, total_seconds, float(target_seconds), exceptions)


def _slices(start: float, end: float, maximum: float) -> list[tuple[float, float]]:
    count = max(1, math.ceil((end - start) / maximum))
    bounds = [start + i * (end - start) / count for i in range(count)] + [end]
    return [(bounds[i], bounds[i + 1]) for i in range(count)]


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, value))


def combat_activity(window: dict[str, Any]) -> float:
    """Combat-leaning activity of one 5 s window (spec 005, ``--foco combate``).

    Gunfire and explosions are impulsive: a high crest (peak minus RMS) with a high peak,
    plus visual change. Loud talk scores lower than shots. It ranks measured audio and
    video only; it never labels an in-game event.
    """
    crest = float(window.get("crest_db") or 0.0)
    peak_value = window.get("peak_db")
    peak = float(peak_value if peak_value is not None else -30.0)
    visual = float(window.get("scene_score") or 0.0)
    return round(
        0.6 * _clip01((crest - 16.0) / 10.0)
        + 0.2 * _clip01((peak + 12.0) / 8.0)
        + 0.2 * _clip01(visual / 0.30),
        4,
    )


def score_part(
    source: dict[str, Any], work_dir: Path, context: dict[str, Any]
) -> list[dict[str, Any]]:
    """Score the worthwhile stretches of one part with the existing local analysis.

    Reuses ``daily_media._analysis`` (cached by source hash), the measured activity
    windows and the low-value exclusions (menu, loading, dead time, Game Master view).
    """
    from src.application.services.daily_game_events import analyze_game_events

    combat_focus = str(context.get("focus") or "") == "combate"
    duration = float(source["duration_seconds"])
    analysis = daily_media._analysis(source, work_dir, dict(context))
    events = list(analysis.get("semantic_events") or daily_media._matched_semantic_events(analysis))
    game_events = analyze_game_events(source, analysis, work_dir, context)
    corroborated = [
        row["event"]
        for row in game_events["windows"]
        if row.get("status") == "CORROBORATED" and row.get("event")
    ]
    events.extend(corroborated)
    windows = daily_media._attach_semantics(analysis.get("activity_windows", []), events)
    low_value_times, exclusions = daily_media._low_value_marks(analysis, duration)
    daily_media._mark_low_value(windows, low_value_times)
    exclusions = [
        *exclusions,
        *(
            {"start": float(row["start"]), "end": float(row["end"])}
            for row in game_events["windows"]
            if row.get("status") == "CORROBORATED"
            and (row.get("event") or {}).get("moment_type") in _NEGATIVE_EVENTS
        ),
    ]
    anchors = sorted(
        (
            w
            for w in windows
            if not w.get("low_value")
            and ("scene_score" in w or "audio_rms_db" in w)
            and 0 <= w.get("start", -1) < w.get("end", 0) <= duration
        ),
        key=lambda w: w["start"],
    )
    groups: list[list[dict[str, Any]]] = []
    for anchor in anchors:
        if not groups or anchor["start"] - groups[-1][-1]["end"] > _GROUP_GAP:
            groups.append([])
        groups[-1].append(anchor)

    rows: list[dict[str, Any]] = []
    for group in groups:
        start = max(0.0, group[0]["start"] - _PAD)
        end = min(duration, group[-1]["end"] + _PAD)
        for piece_start, piece_end in _slices(start, end, SEGMENT_MAX):
            inside = [w for w in group if piece_start <= w["start"] < piece_end] or group[:1]
            if combat_focus:
                activity = sum(combat_activity(w) for w in inside) / len(inside)
            else:
                activity = sum(
                    float(w.get("activity_score") or w.get("scene_score") or 0.0) for w in inside
                ) / len(inside)
            found = [e for w in inside for e in w.get("semantic_events", [])]
            combat = [e for e in found if e.get("moment_type") in _COMBAT]
            other = [e for e in found if e.get("moment_type") in _OTHER_EVENTS]
            bonus = min(0.6, (0.5 if combat else 0.0) + (0.2 if other else 0.0))
            if combat or other:
                reason = str((combat or other)[0].get("description") or "evento observado")
            else:
                reason = "atividade de cena e áudio medida"
            for kept in daily_media._keep_around_exclusions(piece_start, piece_end, exclusions):
                rows.append(
                    {
                        "start": kept["start"],
                        "end": kept["end"],
                        "score": round(activity + bonus, 4),
                        "source_sha256": source["sha256"],
                        "source_path": source["path"],
                        "session_id": source.get("session_id"),
                        "reason": reason,
                    }
                )
    return rows


# --------------------------------------------------------------------------- T2


def _unit_groups(segments: Sequence[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    for segment in segments:
        if (
            groups
            and groups[-1][0]["source_sha256"] == segment["source_sha256"]
            and len(groups[-1]) < UNIT_MAX_SEGMENTS
        ):
            groups[-1].append(segment)
        else:
            groups.append([segment])
    return groups


def _fingerprint(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _probe_ok(path: Path, expected: float | None, tolerance: float = 2.0) -> Any | None:
    try:
        probe = FFProbeWrapper.probe_video(str(path))
    except Exception:
        return None
    if not probe.has_audio or probe.duration_seconds <= 0:
        return None
    if expected is not None and abs(probe.duration_seconds - expected) > tolerance:
        return None
    return probe


def _intact(
    path: Path,
    manifest_path: Path,
    fingerprint: str,
    expected: float | None,
    extra: dict[str, Any] | None = None,
    tolerance: float = 2.0,
) -> dict[str, Any] | None:
    """Return the manifest when file, hash and ffprobe still match; otherwise None."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("fingerprint") != fingerprint:
            return None
        if any(manifest.get(key) != value for key, value in (extra or {}).items()):
            return None
        if manifest.get("video_sha256") != daily_media._sha256(path):
            return None
        if _probe_ok(path, expected, tolerance) is None:
            return None
        return manifest
    except (OSError, ValueError, TypeError):
        return None


def _discard(path: Path, manifest_path: Path) -> None:
    path.unlink(missing_ok=True)
    manifest_path.unlink(missing_ok=True)


def _stream_signature(path: Path) -> tuple:
    run = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt,sample_rate,channels",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if run.returncode:
        raise RuntimeError(f"ffprobe failed: {run.stderr[-300:]}")
    streams = json.loads(run.stdout).get("streams", [])
    video: dict[str, Any] = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio: dict[str, Any] = next((s for s in streams if s.get("codec_type") == "audio"), {})
    return tuple(
        video.get(k) for k in ("codec_name", "width", "height", "r_frame_rate", "pix_fmt")
    ) + tuple(audio.get(k) for k in ("codec_name", "sample_rate", "channels"))


def _concat(units: list[Path], staging: Path) -> None:
    """Join already encoded units: stream copy when identical, a single re-encode otherwise."""
    listing = staging.with_suffix(".txt")
    listing.write_text(
        "".join("file '" + str(path).replace("'", "'\\''") + "'\n" for path in units),
        encoding="utf-8",
    )
    try:
        if len({_stream_signature(path) for path in units}) == 1:
            command = [
                "ffmpeg",
                "-y",
                "-nostdin",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(listing),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(staging),
            ]
        else:
            probes = [FFProbeWrapper.probe_video(str(path)) for path in units]
            width = min(p.width for p in probes)
            height = min(p.height for p in probes)
            width, height = width - width % 2, height - height % 2
            fps = min(p.fps for p in probes)
            filters, joined = [], ""
            for i in range(len(units)):
                filters.append(
                    f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:g}[v{i}]"
                )
                filters.append(
                    f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]"
                )
                joined += f"[v{i}][a{i}]"
            filters.append(f"{joined}concat=n={len(units)}:v=1:a=1[v][a]")
            command = ["ffmpeg", "-y", "-nostdin"]
            for path in units:
                command += ["-i", str(path)]
            command += [
                "-filter_complex",
                ";".join(filters),
                "-map",
                "[v]",
                "-map",
                "[a]",
                "-c:v",
                "libx264",
                "-preset",
                os.environ.get("DAILY_GIGANTE_PRESET", "slow"),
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
                str(staging),
            ]
        total = sum(p.duration_seconds for p in (FFProbeWrapper.probe_video(str(u)) for u in units))
        run = subprocess.run(
            command, capture_output=True, text=True, timeout=max(900, int(total * 30))
        )
        if run.returncode:
            raise RuntimeError(f"FFmpeg concat failed: {run.stderr[-800:]}")
    finally:
        listing.unlink(missing_ok=True)


def render_multi_source(
    segments: Sequence[dict[str, Any]],
    work_dir: Path,
    *,
    min_seconds: float = 45 * 60.0,
    max_seconds: float = TARGET_MAX_MINUTES * 60.0,
) -> dict[str, Any]:
    """Render segments from several files into one video, resumable.

    ``segments`` are chronological ``{source_path, source_sha256, start, end}`` rows.
    Units (up to ten segments of one source) are re-encoded with the same quality
    profile as the single-source gameplay. A rerun reuses every unit whose hash and
    ffprobe still match its manifest and deletes the ones that diverge.
    """
    if not segments:
        raise ValueError("at least one segment is required")
    work_dir = Path(work_dir)
    units_dir = work_dir / "units"
    units_dir.mkdir(parents=True, exist_ok=True)
    with file_lock(work_dir / ".gigante.lock"):
        for stale in [*units_dir.glob(".*.partial.*"), *work_dir.glob(".*.partial.*")]:
            stale.unlink(missing_ok=True)
        unit_rows: list[dict[str, Any]] = []
        for group in _unit_groups(segments):
            rounded = [[round(s["start"], 3), round(s["end"], 3)] for s in group]
            fingerprint = _fingerprint(
                {
                    "renderer": RENDERER,
                    "source_sha256": group[0]["source_sha256"],
                    "segments": rounded,
                }
            )
            path = units_dir / f"unit-{fingerprint[:24]}.mp4"
            manifest_path = path.with_suffix(".mp4.manifest.json")
            expected = sum(end - start for start, end in rounded)
            if path.exists() or manifest_path.exists():
                manifest = (
                    _intact(path, manifest_path, fingerprint, expected) if path.exists() else None
                )
                if manifest:
                    unit_rows.append(
                        {
                            "path": path,
                            "fingerprint": fingerprint,
                            "sha256": manifest["video_sha256"],
                            "duration": expected,
                            "reused": True,
                        }
                    )
                    continue
                _discard(path, manifest_path)
            staging = units_dir / f".{path.stem}.{os.getpid()}.partial.mp4"
            try:
                daily_media._render_linear(
                    Path(group[0]["source_path"]),
                    staging,
                    [{"start": s, "end": e} for s, e in rounded],
                )
                if _probe_ok(staging, expected) is None:
                    raise RuntimeError("rendered unit failed ffprobe/audio QC")
                digest = daily_media._sha256(staging)
                write_json(
                    manifest_path,
                    {
                        "fingerprint": fingerprint,
                        "renderer": RENDERER,
                        "source_sha256": group[0]["source_sha256"],
                        "segments": rounded,
                        "video_sha256": digest,
                        "duration_seconds": expected,
                        "local_only": True,
                    },
                )
                os.replace(staging, path)
            finally:
                staging.unlink(missing_ok=True)
            unit_rows.append(
                {
                    "path": path,
                    "fingerprint": fingerprint,
                    "sha256": digest,
                    "duration": expected,
                    "reused": False,
                }
            )

        final_fp = _fingerprint(
            {"renderer": RENDERER, "units": [u["fingerprint"] for u in unit_rows]}
        )
        output = work_dir / f"gigante-{final_fp[:24]}.mp4"
        manifest_path = output.with_suffix(".mp4.manifest.json")
        unit_hashes = [u["sha256"] for u in unit_rows]
        expected_total = sum(u["duration"] for u in unit_rows)
        reused_final = False
        manifest = None
        if output.exists() or manifest_path.exists():
            manifest = (
                _intact(
                    output,
                    manifest_path,
                    final_fp,
                    expected_total,
                    {"unit_sha256": unit_hashes},
                    3.0,
                )
                if output.exists()
                else None
            )
            if manifest:
                reused_final = True
            else:
                _discard(output, manifest_path)
        if not reused_final:
            staging = work_dir / f".{output.stem}.{os.getpid()}.partial.mp4"
            try:
                _concat([u["path"] for u in unit_rows], staging)
                if _probe_ok(staging, expected_total, tolerance=3.0) is None:
                    raise RuntimeError("rendered gigante failed ffprobe/audio QC")
                digest = daily_media._sha256(staging)
                probe = FFProbeWrapper.probe_video(str(staging))
                write_json(
                    manifest_path,
                    {
                        "fingerprint": final_fp,
                        "renderer": RENDERER,
                        "unit_sha256": unit_hashes,
                        "video_sha256": digest,
                        "probe": asdict(probe),
                        "local_only": True,
                        "published": False,
                    },
                )
                os.replace(staging, output)
            finally:
                staging.unlink(missing_ok=True)
        probe = FFProbeWrapper.probe_video(str(output))
        if not min_seconds <= probe.duration_seconds <= max_seconds:
            _discard(output, manifest_path)
            raise RuntimeError(
                f"duração final {probe.duration_seconds:.0f}s fora de "
                f"{min_seconds:.0f}-{max_seconds:.0f}s"
            )
        return {
            "path": str(output),
            "sha256": manifest["video_sha256"] if manifest is not None else digest,
            "probe": asdict(probe),
            "final_reused": reused_final,
            "units": [
                {"fingerprint": u["fingerprint"], "sha256": u["sha256"], "reused": u["reused"]}
                for u in unit_rows
            ],
            "reused_units": sum(1 for u in unit_rows if u["reused"]),
            "rendered_units": sum(1 for u in unit_rows if not u["reused"]),
        }


# --------------------------------------------------------------------------- T3


def _mark(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def build_timeline(segments: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    offset, rows = 0.0, []
    for segment in segments:
        length = round(segment["end"] - segment["start"], 3)
        rows.append(
            {**segment, "edited_start": round(offset, 3), "edited_end": round(offset + length, 3)}
        )
        offset += length
    return rows


def build_chapters(
    timeline: Sequence[dict[str, Any]], part_numbers: dict[str, int]
) -> list[dict[str, Any]]:
    """One chapter per segment, edited-video times; the first segment of a part names the part."""
    chapters, seen_parts = [], set()
    for index, row in enumerate(timeline, start=1):
        session_id = row.get("session_id")
        number = (
            part_numbers.get(session_id, row["part"] + 1)
            if isinstance(session_id, str)
            else row["part"] + 1
        )
        reason = " ".join(str(row.get("reason") or "").split())
        if number not in seen_parts:
            seen_parts.add(number)
            title = f"Parte {number} · trecho {index}: {reason}"
        else:
            title = f"Trecho {index}: {reason}"
        chapters.append({"start_seconds": int(row["edited_start"]), "title": title[:100]})
    return chapters


def _hashtag(text: str) -> str:
    return "#" + re.sub(r"[^0-9a-zà-ÿ]", "", text.casefold())


def build_gigante_metadata(
    *,
    game: str,
    platform: str,
    map_name: str | None,
    lives: Sequence[dict[str, Any]],
    chapters: Sequence[dict[str, Any]],
    duration_seconds: float,
) -> tuple[str, str, list[str]]:
    """Title, description (<= 5000 bytes) and tags (<= 500 cost). Claims no unseen event."""
    minutes = max(1, round(duration_seconds / 60))
    where = f"{game} no {platform}" if platform else game
    title = ""
    for candidate in (
        f"{where} | {minutes} minutos dos melhores momentos da live: qual é o seu favorito?",
        f"{where} | {minutes} minutos dos melhores momentos da live",
        f"{game} | {minutes} minutos dos melhores momentos da live",
        f"{game} | Gameplay gigante",
    ):
        if len(candidate.encode()) <= 100:
            title = candidate
            break
    if not title or is_provisional_title(title):
        raise ValueError("título inválido para a gameplay gigante")
    count = len(lives)
    opening = (
        f"{where}: os melhores momentos de {count} partes da live num vídeo só, em ordem cronológica."
        if count > 1
        else f"{where}: os melhores momentos da live num vídeo só, em ordem cronológica."
    )
    method = (
        "Os trechos foram escolhidos por análise automática da movimentação de cena e do áudio "
        "das gravações do próprio canal, buscando deixar de fora menus e tempo parado."
    )
    blocks = [opening, method]
    if map_name:
        blocks.append(f"Mapa confirmado: {map_name}.")
    sources = ["LIVES DE ORIGEM"]
    for live in lives:
        label = f"Parte {live['part_number']}"
        sources.append(
            f"{label}: https://www.youtube.com/watch?v={live['live_id']}"
            if live.get("live_id")
            else f"{label}: link da live indisponível"
        )
    blocks.append("\n".join(sources))
    closing = [
        "Qual foi o seu momento favorito? Conta nos comentários e se inscreve no canal para "
        "não perder as próximas lives.",
        " ".join(
            dict.fromkeys(
                [_hashtag(game), "#gameplay", "#ps5" if "ps5" in platform.casefold() else ""]
            )
        ).strip(),
    ]
    rows = [f"{_mark(c['start_seconds'])} {c['title']}" for c in chapters]

    def render(items: list[str]) -> str:
        parts = [*blocks]
        if len(items) >= 3:
            parts.append("CAPÍTULOS\n" + "\n".join(items))
        parts.extend(line for line in closing if line)
        return "\n\n".join(parts)

    while len(render(rows).encode()) > 5000 and len(rows) > 3:
        rows.pop()
    description = render(rows)
    if len(description.encode()) > 5000:
        description = _utf8(description, 5000)
    tags = fit_tags(
        [
            game,
            f"{game} gameplay",
            f"{game} {platform}".strip(),
            "gameplay gigante",
            f"{game} melhores momentos",
            "melhores momentos",
            f"gameplay {platform}".strip(),
            "live",
            *_brand_tags(),
            "gameplay em português",
            platform.casefold(),
        ]
    )
    assert tag_list_cost(tags) <= 500
    return title, description, tags


def _utf8(text: str, limit: int) -> str:
    from src.application.services.daily_research import _utf8_limit

    return _utf8_limit(text, limit)


def _write_chapters(
    path: Path,
    chapters: Sequence[dict[str, Any]],
    media_sha256: str,
    duration: float,
    source_hashes: Sequence[str],
) -> dict[str, Any]:
    ready = len(chapters) >= 3
    report = {
        "schema": 1,
        "source_sha256": list(source_hashes),
        "media_sha256": media_sha256,
        "media_duration_seconds": duration,
        "status": "READY" if ready else "INSUFFICIENT_EVIDENCE",
        "chapters": list(chapters),
        "text_path": str(path) if ready else None,
    }
    if ready:
        path.write_text(
            "".join(f"{_mark(c['start_seconds'])} {c['title']}\n" for c in chapters),
            encoding="utf-8",
        )
    else:
        path.unlink(missing_ok=True)
    write_json(path.with_suffix(".json"), report)
    return {
        "status": report["status"],
        "reason": None if ready else "FEWER_THAN_THREE_SEGMENTS",
        "media_sha256": media_sha256,
        "text_path": report["text_path"],
        "evidence_path": str(path.with_suffix(".json")),
        "count": len(chapters) if ready else 0,
    }


# --------------------------------------------------------------------------- T3/T4


def _local_source(store: DailySessionStore, session_id: str, state: dict) -> dict | None:
    from src.application.services.daily_ingestion import select_recording

    directory = store.directory(session_id)
    prior = state.get("source") or {}
    path = Path(prior["path"]) if prior.get("path") else None
    if path and path.is_file() and prior.get("sha256"):
        stat = path.stat()
        if stat.st_size == prior.get("size_bytes") and datetime.fromtimestamp(
            stat.st_mtime, UTC
        ).isoformat() == prior.get("modified_at"):
            return prior  # same bytes as when they were hashed: skip re-hashing hours of video
    return select_recording(
        sources=[path] if path and path.is_file() else [],
        session_dir=directory,
        session_id=session_id,
        live_id=state.get("live_id"),
    )


def _acquire_source(
    store: DailySessionStore, session_id: str, fetch_vod: Callable | None
) -> tuple[dict | None, str | None]:
    """Local own recording first, then the channel's own VOD. Never raises."""
    from src.application.services.daily_ingestion import select_recording
    from src.application.services.daily_vod import VodUnavailable

    state = store.load(session_id)
    live_id = state.get("live_id")
    # A stable hash and ffprobe describe the file, not the original capture.
    # The Berto profile requires a native-source attestation. This legacy route
    # does not ingest one yet; never mark such sources publish-ready by inference.
    if store.channel_id == "UC6nfEaEIdeBvJzt_jTfE0Dw":
        return None, "prova de resolucao nativa ainda indisponivel nesta rota; nao renderizar"
    try:
        source = _local_source(store, session_id, state)
    except Exception as exc:  # noqa: BLE001 - a part must never block the others
        return None, f"fonte local ilegível ({type(exc).__name__})"
    if source is None:
        if not live_id:
            return None, "sessão sem gravação local e sem ID de live para buscar o VOD"
        if fetch_vod is None:
            return None, "VOD local ausente"
        try:
            info = fetch_vod(live_id, store.directory(session_id))
        except VodUnavailable as exc:
            return None, f"VOD indisponível: {exc}"
        except Exception as exc:  # noqa: BLE001
            return None, f"falha ao obter o VOD ({type(exc).__name__}: {str(exc)[:160]})"
        try:
            source = select_recording(
                sources=[Path(info["path"])],
                session_dir=store.directory(session_id),
                session_id=session_id,
                live_id=live_id,
            )
        except Exception as exc:  # noqa: BLE001
            return None, f"VOD baixado ilegível ({type(exc).__name__})"
        if source is None:
            return None, "VOD baixado não pôde ser validado"
    if (
        source.get("width", 0) < MIN_SOURCE_WIDTH
        or source.get("height", 0) < MIN_SOURCE_HEIGHT
        or source.get("width", 0) <= source.get("height", 0)
    ):
        return None, f"fonte abaixo de {MIN_SOURCE_HEIGHT}p"
    if not source.get("has_audio", False):
        return None, "fonte sem áudio"
    return {**source, "session_id": session_id, "live_id": live_id}, None


def _open_compilation(store: DailySessionStore, part_ids: list[str], first: dict) -> str:
    with file_lock(store.root / ".daily-create.lock"):
        for state in store.all():
            if (state.get("compilation") or {}).get("parts") == part_ids:
                return store.session_id_from_state(state)
        today = datetime.now(SAO_PAULO).date().isoformat()
        sequence = 1
        while store.directory(f"compilacao-{today}-{sequence}").exists():
            sequence += 1
        session_id = f"compilacao-{today}-{sequence}"
        context = {
            k: first.get("context", {}).get(k)
            for k in ("game", "platform", "map", "campaign", "mode", "server")
        }
        context["game"] = context["game"] or "Arma Reforger"
        context["platform"] = context["platform"] or "PS5"
        store.save(
            {
                "version": 2,
                "phase": "IDLE",
                "session_id": session_id,
                "channel_id": store.channel_id,
                # The compilation binds the first part's live; the publication gate needs the
                # session date to be that live's local date, not the day the video was made.
                "date": first.get("date") or today,
                "created_at": datetime.now(UTC).isoformat(),
                "ended_at": datetime.now(UTC).isoformat(),
                "live_id": first.get("live_id"),
                "context": context,
                "context_order_at": None,
                "candidates": {},
                "formats": {},
                "sources": [],
                "references": [],
                "compilation": {"kind": "gameplay_gigante", "parts": part_ids},
            }
        )
        return session_id


def _reply(session_id: str | None, status: str, **extra: Any) -> dict:
    payload = {"status": status, **extra}
    if session_id:
        payload = {"session_id": session_id, **payload}
    return payload


def prepare_gameplay_gigante(
    store: DailySessionStore,
    part_ids: Sequence[str],
    *,
    target_minutes: int | None = None,
    reopen: bool = False,
    fetch_vod: Callable[[str, Path], dict] | None = None,
    target_seconds: float | None = None,
    min_seconds: float | None = None,
    max_seconds: float = TARGET_MAX_MINUTES * 60.0,
    scorer: Callable[..., list[dict[str, Any]]] | None = None,
    renderer: Callable[..., dict[str, Any]] | None = None,
    focus: str = "intensidade",
    weekly_mode: str = "single",
    minimum_reviewed_seconds: float | None = None,
    quality_minimum_reason: str | None = None,
) -> dict:
    """Prepare the local `gameplay` candidate of a compilation session. No remote effect.

    ``target_seconds``, ``min_seconds`` and ``max_seconds`` exist so tests can use short
    synthetic media; the CLI only passes ``target_minutes`` (20 to 75).
    """
    from src.application.services.weekly_compilation_runtime import BERTO_CHANNEL, execute_weekly

    if store.channel_id == BERTO_CHANNEL:
        if reopen:
            raise DailySessionError(
                "Compilado semanal reservado não pode ser reaberto como novo vídeo."
            )
        weekly_result = execute_weekly(
            store,
            part_ids,
            target_minutes=target_minutes,
            weekly_mode=weekly_mode,
            minimum_reviewed_seconds=minimum_reviewed_seconds,
            quality_minimum_reason=quality_minimum_reason,
            renderer=renderer,
        )
        if not isinstance(weekly_result, dict):
            raise DailySessionError("Resultado inválido do compilado semanal.")
        return weekly_result
    ids = list(dict.fromkeys(part_ids))
    if not ids or len(ids) != len(list(part_ids)):
        raise DailySessionError("Informe ao menos uma sessão, sem repetir, em --partes.")
    scorer = scorer or score_part
    renderer = renderer or render_multi_source
    target = (
        float(target_seconds) if target_seconds else validate_target_minutes(target_minutes) * 60.0
    )
    if min_seconds is None:
        min_seconds = default_min_seconds(target)
    states: dict[str, dict] = {}
    for session_id in ids:
        states[session_id] = store.load(session_id)  # unknown part id is an owner error
        if states[session_id].get("compilation"):
            raise DailySessionError(
                f"{session_id} já é uma compilação; informe as sessões de origem."
            )

    usable: list[dict] = []
    pending: list[dict] = []
    for number, session_id in enumerate(ids, start=1):
        source, reason = _acquire_source(store, session_id, fetch_vod)
        if source is None:
            pending.append({"part_number": number, "session_id": session_id, "reason": reason})
        else:
            usable.append({**source, "part_number": number})
    warnings = [
        f"Parte {row['part_number']} ({row['session_id']}) ficou de fora: {row['reason']}. "
        f"Refaça depois com `preparar a gameplay gigante --partes ... --reabrir`."
        for row in pending
    ]
    if not usable:
        return _reply(
            None, "AGUARDANDO_VOD", partes_usaveis=[], partes_pendentes=pending, avisos=warnings
        )

    compilation_id = _open_compilation(store, ids, states[usable[0]["session_id"]])
    with store.lock(compilation_id):
        state = store.load(compilation_id)
        if state["phase"] in {"PUBLISHED", "CLEANED"}:
            if not reopen:
                return _reply(
                    compilation_id,
                    state["phase"],
                    partes_pendentes=pending,
                    avisos=warnings,
                    motivo="Compilação já publicada; use --reabrir para refazer.",
                )
            store.record(
                state,
                "reabrir derivados",
                "POST_PROCESSING",
                result={"reopened_from": state["phase"]},
            )
        if state["phase"] == "IDLE":
            store.record(state, COMMAND, "LIVE_FINISHED")
        if state["phase"] != "POST_PROCESSING":
            store.record(state, COMMAND, "POST_PROCESSING", inputs={"parts": ids})

        scored: list[list[dict[str, Any]]] = []
        for source in usable:
            part_state = states[source["session_id"]]
            work_dir = store.directory(source["session_id"]) / "media"
            try:
                rows = scorer(
                    source,
                    work_dir,
                    {
                        **part_state["context"],
                        "enable_whisper": True,
                        "focus": focus,
                        "live_id": part_state.get("live_id"),
                    },
                )
                scored.append(rows)
            except Exception as exc:  # noqa: BLE001 - one broken analysis must not block the rest
                scored.append([])
                pending.append(
                    {
                        "part_number": source["part_number"],
                        "session_id": source["session_id"],
                        "reason": f"análise falhou ({type(exc).__name__}: {str(exc)[:160]})",
                    }
                )
                warnings.append(
                    f"Parte {source['part_number']} ({source['session_id']}) ficou de fora: "
                    f"análise falhou ({type(exc).__name__})."
                )
        for src, rows in zip(usable, scored, strict=True):
            if not rows and not any(p["session_id"] == src["session_id"] for p in pending):
                warnings.append(
                    f"Parte {src['part_number']} ({src['session_id']}) não tem trechos de valor."
                )
        analyzed = [(src, rows) for src, rows in zip(usable, scored, strict=True) if rows]
        selection = select_best_moments([rows for _, rows in analyzed], target)
        entries = [src for src, _ in analyzed]
        for segment in selection.segments:
            segment["part_number"] = entries[segment["part"]]["part_number"]
        exceptions = [
            {**row, "part_number": entries[row["part"]]["part_number"]}
            for row in selection.share_exceptions
        ]
        summary = {
            "alvo_segundos": target,
            "total_segundos": selection.total_seconds,
            "trechos": len(selection.segments),
            "excecoes_de_participacao": exceptions,
        }
        if selection.total_seconds < min_seconds:
            reason = (
                f"só há {selection.total_seconds / 60:.0f} min de trechos bons nas partes "
                f"prontas; o mínimo é {min_seconds / 60:.0f} min"
            )
            warnings.append(f"Compilação não renderizada: {reason}.")
            state["compilation"] = {**state["compilation"], "pending": pending}
            state["formats"]["gameplay"] = "PENDENTE"
            store.record(
                state,
                COMMAND,
                "POST_PROCESSING",
                result={"selecao": summary, "motivo": reason},
                error="FAILED_RECOVERABLE",
            )
            return _reply(
                compilation_id,
                "TRECHOS_INSUFICIENTES",
                motivo=reason,
                selecao=summary,
                partes_pendentes=pending,
                avisos=warnings,
            )

        directory = store.directory(compilation_id)
        rendered = renderer(
            selection.segments,
            directory / "media" / "gigante",
            min_seconds=min_seconds,
            max_seconds=max_seconds,
        )
        probe = rendered["probe"]
        if (
            probe.get("width", 0) < MIN_SOURCE_WIDTH
            or probe.get("height", 0) < MIN_SOURCE_HEIGHT
            or probe.get("width", 0) <= probe.get("height", 0)
            or not probe.get("has_audio", False)
        ):
            raise DailySessionError("Compilacao final abaixo da qualidade exigida ou sem audio.")
        timeline = build_timeline(selection.segments)
        part_numbers = {src["session_id"]: src["part_number"] for src in entries}
        chapters = build_chapters(timeline, part_numbers)
        chapter_summary = _write_chapters(
            Path(rendered["path"]).with_suffix(".chapters.txt"),
            chapters,
            rendered["sha256"],
            float(probe["duration_seconds"]),
            [src["sha256"] for src in entries],
        )
        lives = [
            {
                "part_number": src["part_number"],
                "session_id": src["session_id"],
                "live_id": src.get("live_id"),
                "source_sha256": src["sha256"],
            }
            for src in entries
        ]
        context = state["context"]
        title, description, tags = build_gigante_metadata(
            game=str(context.get("game") or "Arma Reforger"),
            platform=str(context.get("platform") or ""),
            map_name=context.get("map"),
            lives=lives,
            chapters=chapters,
            duration_seconds=float(probe["duration_seconds"]),
        )
        key = hashlib.sha256(
            json.dumps(
                {
                    "kind": "gameplay-gigante",
                    "schema": 1,
                    "segments": [
                        [s["source_sha256"], round(s["start"], 3), round(s["end"], 3)]
                        for s in selection.segments
                    ],
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()[:20]
        prior = state["candidates"].get(key)
        if prior and prior.get("order_id"):
            item = prior  # an authorized candidate is immutable
        else:
            item = {
                "candidate_id": key,
                "kind": "gameplay",
                "source_path": entries[0]["path"],
                "source_sha256": entries[0]["sha256"],
                "video_path": rendered["path"],
                "video_sha256": rendered["sha256"],
                "title": title,
                "description": description,
                "tags": tags,
                "chapters": chapter_summary,
                "live_id": state.get("live_id"),
                "moment_source": "gigante",
                "studio": [],
                "start_seconds": 0.0,
                "end_seconds": float(probe["duration_seconds"]),
                "evidence": {
                    "edit_timeline": [
                        {
                            "part_number": t["part_number"],
                            "session_id": t.get("session_id"),
                            "source_sha256": t["source_sha256"],
                            "source_start": t["start"],
                            "source_end": t["end"],
                            "edited_start": t["edited_start"],
                            "edited_end": t["edited_end"],
                            "score": t["score"],
                            "reason": t["reason"],
                        }
                        for t in timeline
                    ],
                    "sources": lives,
                    "selection": summary,
                    "pending_parts": pending,
                    "render": {
                        k: rendered[k] for k in ("final_reused", "reused_units", "rendered_units")
                    },
                    "metadata_basis": "measured audiovisual activity, local game-event review and "
                    "session context; no unseen event is claimed",
                },
                "qc": {
                    "passed": True,
                    "ffprobe": probe,
                    "local_only": True,
                    "published": False,
                    "upscaled": False,
                },
            }
            item["report"] = {
                "status": "READY_FOR_REVIEW",
                "evidence": item["evidence"],
                "quality": item["qc"],
            }
            state["candidates"][key] = item
        for stale in [
            k
            for k, row in state["candidates"].items()
            if row.get("kind") == "gameplay" and k != key and not row.get("order_id")
        ]:
            del state["candidates"][stale]
        cover = {}
        if not state.get("art", {}).get(key, {}).get("valid"):
            from src.application.services.daily_derivative_cover import make_derivative_cover

            for src in entries:
                try:
                    cover = make_derivative_cover(
                        store.directory(src["session_id"]),
                        store.load(src["session_id"]),
                        "gameplay",
                    )
                except (KeyError, ValueError, OSError):
                    cover = {}
                if cover.get("valid"):
                    state.setdefault("art", {})[key] = cover
                    break
        has_art = bool(state.get("art", {}).get(key, {}).get("valid"))
        if not has_art:
            warnings.append(
                "Sem capa validada: o candidato fica privado e sem agendamento até "
                f"`anexar thumbnail --kind gameplay --session-id {compilation_id} --candidate-id {key}`."
            )
        state["sources"] = [src["path"] for src in entries]
        state["formats"]["gameplay"] = "READY_FOR_REVIEW"
        state["compilation"] = {
            **state["compilation"],
            "pending": pending,
            "target_seconds": target,
            "candidate_id": key,
        }
        result = {
            "selecao": summary,
            "candidate_id": key,
            "duracao_segundos": probe["duration_seconds"],
            "partes_pendentes": pending,
            "capa": "VALIDADA" if has_art else "AUSENTE",
        }
        store.record(state, COMMAND, "POST_PROCESSING", result=result)
        return _reply(
            compilation_id,
            "READY_FOR_REVIEW",
            candidate={
                "candidate_id": key,
                "kind": "gameplay",
                "title": item["title"],
                "video_path": item["video_path"],
                "chapters": item["chapters"],
                "duracao_segundos": probe["duration_seconds"],
            },
            selecao=summary,
            partes_pendentes=pending,
            capa=result["capa"],
            avisos=warnings,
            reaproveitado=rendered["final_reused"] or rendered["reused_units"] > 0,
        )


def _prepare_verified_weekly_window(store, manifest, actuals, *, renderer=None) -> dict:
    """Called only under the weekly reservation lock with exact reviewed source cuts."""
    from src.application.services.weekly_compilation_runtime import _actual_media, _sha

    renderer = renderer or render_multi_source
    manifest_sha = manifest["manifest_sha256"]
    # Stable separate namespace; never reuse or modify legacy/approved compilations.
    compilation_id = f"compilacao-{manifest['week_start']}-{manifest_sha[:16]}"
    directory = store.directory(compilation_id)
    entries, segments = [], []
    for number, source in enumerate(manifest["sources"], 1):
        sid = source["session_id"]
        actual = actuals[sid]
        entries.append(
            {
                "part_number": number,
                "session_id": sid,
                "live_id": source["live_id"],
                "source_sha256": source["source_sha256"],
            }
        )
        for row in source["segments"]:
            segments.append(
                {
                    **row,
                    "part": number - 1,
                    "part_number": number,
                    "session_id": sid,
                    "source_path": actual["path"],
                    "source_sha256": source["source_sha256"],
                    "score": 1.0,
                }
            )
    duration = sum(row["end"] - row["start"] for row in segments)
    first = store.load(entries[0]["session_id"])
    with store.lock(compilation_id):
        if (directory / "daily.json").exists():
            state = store.load(compilation_id)
            if (state.get("compilation") or {}).get("weekly_manifest") != manifest:
                raise DailySessionError(
                    "Existing weekly compilation does not match reserved manifest."
                )
            if state["candidates"]:
                key = state["compilation"].get("candidate_id")
                item = state["candidates"].get(key)
                if not item:
                    raise DailySessionError("Existing compilation requires manual audit.")
                # Never rerender a previously prepared version if the bytes differ.
                if (
                    not Path(item["video_path"]).is_file()
                    or _sha(Path(item["video_path"])) != item["video_sha256"]
                ):
                    raise DailySessionError(
                        "Previously prepared compilation changed; manual audit required."
                    )
                return _reply(compilation_id, "READY_FOR_REVIEW", candidate_id=key, reused=True)
        else:
            state = {
                "version": 2,
                "phase": "IDLE",
                "session_id": compilation_id,
                "channel_id": store.channel_id,
                "date": first["date"],
                "created_at": datetime.now(UTC).isoformat(),
                "ended_at": first["ended_at"],
                "live_id": first["live_id"],
                "context": dict(first.get("context") or {}),
                "candidates": {},
                "formats": {},
                "sources": [],
                "references": [],
                "compilation": {"kind": "weekly", "weekly_manifest": manifest},
            }
            store.save(state)
        if state["phase"] == "IDLE":
            store.record(state, COMMAND, "LIVE_FINISHED")
        if state["phase"] == "LIVE_FINISHED":
            store.record(
                state, COMMAND, "POST_PROCESSING", inputs={"manifest_sha256": manifest_sha}
            )
        if state["phase"] != "POST_PROCESSING":
            raise DailySessionError("Weekly compilation in unexpected state.")
        rendered = renderer(
            segments,
            directory / "media" / "gigante",
            min_seconds=max(0.001, duration - 3.0),
            max_seconds=duration + 3.0,
        )
        video = Path(rendered["path"]).resolve(strict=True)
        if not video.is_relative_to(directory.resolve()):
            raise DailySessionError("Rendered output outside weekly compilation directory.")
        actual = _actual_media(video)
        probe = {
            **rendered["probe"],
            **{k: actual[k] for k in ("width", "height", "duration_seconds", "fps", "has_audio")},
        }
        if (
            actual["sha256"] != rendered["sha256"]
            or abs(actual["duration_seconds"] - duration) > 3.0
            or actual["width"] > min(v["width"] for v in actuals.values())
            or actual["height"] > min(v["height"] for v in actuals.values())
            or actual["fps"] > min(v["fps"] for v in actuals.values())
            or any(_sha(Path(v["path"])) != v["sha256"] for v in actuals.values())
        ):
            raise DailySessionError("Weekly master or source integrity/quality check failed.")
        timeline = build_timeline(segments)
        chapters = build_chapters(timeline, {e["session_id"]: e["part_number"] for e in entries})
        chapter_summary = _write_chapters(
            video.with_suffix(".chapters.txt"),
            chapters,
            actual["sha256"],
            actual["duration_seconds"],
            [e["source_sha256"] for e in entries],
        )
        context = state["context"]
        title, description, tags = build_gigante_metadata(
            game=str(context.get("game") or "Arma Reforger"),
            platform=str(context.get("platform") or ""),
            map_name=None,
            lives=entries,
            chapters=chapters,
            duration_seconds=actual["duration_seconds"],
        )
        title = title.replace("da live", "da semana")
        description = description.replace("partes da live", "lives da semana").replace(
            "Os trechos foram escolhidos por análise automática da movimentação de cena e do áudio "
            "das gravações do próprio canal, buscando deixar de fora menus e tempo parado.",
            "Trechos revisados de gravações próprias do canal, selecionados pela qualidade editorial.",
        )
        description = _utf8(description, 5000)
        key = manifest_sha[:20]
        evidence = {
            "weekly_manifest": manifest,
            "sources": entries,
            "edit_timeline": timeline,
            "metadata_basis": "reviewed exact source segments and confirmed session context",
            "native_source_receipts": {s["session_id"]: s["source_sha256"] for s in entries},
        }
        qc = {
            "passed": True,
            "ffprobe": probe,
            "local_only": True,
            "published": False,
            "upscaled": False,
            "full_decode_verified": True,
        }
        item = {
            "candidate_id": key,
            "kind": "gameplay",
            "live_id": first["live_id"],
            "source_path": actuals[entries[0]["session_id"]]["path"],
            "source_sha256": entries[0]["source_sha256"],
            "video_path": str(video),
            "video_sha256": actual["sha256"],
            "title": _utf8(title, 100),
            "description": description,
            "tags": tags,
            "chapters": chapter_summary,
            "moment_source": "weekly",
            "studio": [],
            "start_seconds": 0.0,
            "end_seconds": actual["duration_seconds"],
            "evidence": evidence,
            "qc": qc,
            "report": {"status": "READY_FOR_REVIEW", "evidence": evidence, "quality": qc},
        }
        state["candidates"][key] = item
        state["sources"] = [v["path"] for v in actuals.values()]
        state["formats"]["gameplay"] = "READY_FOR_REVIEW"
        state["compilation"]["candidate_id"] = key
        store.record(
            state, COMMAND, "POST_PROCESSING", result={"candidate_id": key, "weekly": True}
        )
        return _reply(
            compilation_id,
            "READY_FOR_REVIEW",
            candidate_id=key,
            reused=False,
            candidate={
                "candidate_id": key,
                "kind": "gameplay",
                "title": item["title"],
                "video_path": str(video),
                "chapters": chapter_summary,
                "duracao_segundos": actual["duration_seconds"],
            },
            capa="AUSENTE",
            avisos=["Revisar master completo e anexar capa específica antes de upload."],
        )
