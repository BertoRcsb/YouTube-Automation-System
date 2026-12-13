"""Render local YouTube chapter handoffs from verified media and source evidence."""

from __future__ import annotations

import hashlib
import logging
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from src.application.services.daily_session_store import file_lock, read_json, write_json

_MIN_DURATION = 10
_MIN_CHAPTERS = 3
logger = logging.getLogger(__name__)


def _seconds(value: object) -> float | None:
    if not isinstance(value, (int, float, str)) or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _timestamps(analysis: dict, semantic_events: list[dict]):
    for row in semantic_events:
        title = " ".join(str(row.get("description") or "").split())
        if title:
            yield _seconds(row.get("timestamp")), title[:100], "semantic_event", row, 0
    for row in analysis.get("transcript_segments", []):
        if isinstance(row, dict):
            quote = " ".join(str(row.get("text") or "").split())
            if quote:
                yield _seconds(row.get("start")), f"Fala: “{quote[:85]}”", "transcript", row, 1
    for row in analysis.get("activity_windows", []):
        if not isinstance(row, dict) or row.get("low_value"):
            continue
        audio = row.get("audio_rms_db") is not None
        visual = row.get("scene_score") is not None
        if audio or visual:
            title = (
                "Atividade audiovisual"
                if audio and visual
                else "Atividade sonora"
                if audio
                else "Mudança visual"
            )
            yield _seconds(row.get("start")), title, "measured_activity", row, 2


def _timeline(segments: list[dict], duration: float, *, rendered: bool) -> list[dict]:
    offset = 0.0
    timeline = []
    for segment in segments:
        start, end = segment["start"], segment["end"]
        if rendered:
            # Match the precision of the actual FFmpeg seek and duration arguments.
            length = round(end - start, 3)
            start = round(start, 3)
        else:
            length = end - start
        kept = min(length, duration - offset)
        if kept > 0:
            timeline.append(
                {"source_start": start, "source_end": start + kept, "output_start": offset}
            )
            offset += kept
    return timeline


def _chapter_rows(
    timeline: list[dict], duration: float, analysis: dict, semantic_events: list[dict]
) -> list[dict]:
    if not timeline or duration < _MIN_DURATION * _MIN_CHAPTERS:
        return []
    opening = {
        "start_seconds": 0,
        "title": "Início",
        "evidence": {
            "type": "media_start",
            "source_seconds": timeline[0]["source_start"],
            "details": timeline[0],
        },
    }
    candidates = []
    for stamp, title, kind, evidence, priority in _timestamps(analysis, semantic_events):
        if stamp is None:
            continue
        for segment in timeline:
            if not segment["source_start"] <= stamp < segment["source_end"]:
                continue
            evidence_end = _seconds(evidence.get("end"))
            if evidence_end is not None and not stamp <= evidence_end <= segment["source_end"]:
                continue
            start = math.floor(round(segment["output_start"] + stamp - segment["source_start"], 6))
            if _MIN_DURATION <= start <= duration - _MIN_DURATION:
                candidates.append(
                    (
                        priority,
                        {
                            "start_seconds": start,
                            "title": title,
                            "evidence": {
                                "type": kind,
                                "source_seconds": stamp,
                                "details": evidence,
                            },
                        },
                    )
                )

    # Spread marks across long videos while preferring grounded event and speech titles.
    preferred_gap = max(_MIN_DURATION, math.floor(duration / 12))
    chapters = [opening]
    for _, row in sorted(candidates, key=lambda item: (item[0], item[1]["start_seconds"])):
        if all(
            abs(row["start_seconds"] - mark["start_seconds"]) >= preferred_gap for mark in chapters
        ):
            chapters.append(row)
    if len(chapters) < _MIN_CHAPTERS:
        chapters = [opening]
        for _, row in sorted(candidates, key=lambda item: (item[1]["start_seconds"], item[0])):
            if row["start_seconds"] - chapters[-1]["start_seconds"] >= _MIN_DURATION:
                chapters.append(row)
    if len(chapters) < _MIN_CHAPTERS:
        return []
    return sorted(chapters, key=lambda row: row["start_seconds"])


def _format_mark(seconds: int) -> str:
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def _write_text(path: Path, content: bytes) -> None:
    if path.is_file() and path.read_bytes() == content:
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def write_chapters(
    path: Path,
    *,
    source_sha256: str,
    media_sha256: str,
    media_duration: float,
    analysis: dict,
    semantic_events: list[dict],
    kept_segments: list[dict] | None = None,
) -> dict:
    """Write the paste-ready TXT and evidence JSON alongside their media delivery."""
    timeline = _timeline(
        [{"start": 0.0, "end": media_duration}] if kept_segments is None else kept_segments,
        media_duration,
        rendered=kept_segments is not None,
    )
    marks = _chapter_rows(timeline, media_duration, analysis, semantic_events)
    report_path = path.with_suffix(".json")
    report = {
        "schema": 1,
        "source_sha256": source_sha256,
        "media_sha256": media_sha256,
        "media_duration_seconds": media_duration,
        "status": "READY" if marks else "INSUFFICIENT_EVIDENCE",
        "reason": None
        if marks
        else (
            "MEDIA_TOO_SHORT"
            if media_duration < _MIN_DURATION * _MIN_CHAPTERS
            else "FEWER_THAN_THREE_EVIDENCE_BACKED_MARKS_WITH_TEN_SECOND_CHAPTERS"
        ),
        "chapters": marks,
        "timeline": timeline,
        "text_path": str(path) if marks else None,
        "text_sha256": None,
    }
    try:
        with file_lock(path.with_suffix(".lock")):
            if marks:
                content = "".join(
                    f"{_format_mark(row['start_seconds'])} {row['title']}\n" for row in marks
                ).encode("utf-8")
                report["text_sha256"] = hashlib.sha256(content).hexdigest()
                _write_text(path, content)
            else:
                path.unlink(missing_ok=True)
            try:
                previous = read_json(report_path)
            except (FileNotFoundError, ValueError):
                previous = None
            if previous != report:
                write_json(report_path, report)
    except OSError as exc:
        logger.warning("Capítulos indisponíveis para %s (%s)", path.name, type(exc).__name__)
        return {
            "status": "UNAVAILABLE",
            "reason": type(exc).__name__,
            "media_sha256": media_sha256,
            "text_path": None,
            "evidence_path": None,
            "count": 0,
        }
    return _summary(report, report_path)


def _summary(report: dict, report_path: Path) -> dict:
    return {
        "status": report["status"],
        "reason": report["reason"],
        "media_sha256": report["media_sha256"],
        "text_path": report["text_path"],
        "evidence_path": str(report_path),
        "count": len(report["chapters"]),
    }


def chapter_summary(report_path: Path, *, source_sha256: str) -> dict | None:
    try:
        report = read_json(report_path)
        if report["source_sha256"] != source_sha256 or report["media_sha256"] != source_sha256:
            return None
        if report["status"] == "READY":
            content = report_path.with_suffix(".txt").read_bytes()
            if hashlib.sha256(content).hexdigest() != report["text_sha256"]:
                return None
        return _summary(report, report_path)
    except (OSError, ValueError, KeyError, TypeError):
        return None
