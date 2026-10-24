"""Writes SRT subtitle files from transcription segments."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def _get(seg: Any, key: str) -> Any:
    """Access `key` on a segment, trying dict-style then attribute access."""
    if isinstance(seg, dict):
        return seg.get(key)
    return getattr(seg, key, None)


def _format_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp HH:MM:SS,mmm."""
    total_ms = round(float(seconds) * 1000)
    hours, remainder_ms = divmod(total_ms, 3600_000)
    minutes, remainder_ms = divmod(remainder_ms, 60_000)
    secs, millis = divmod(remainder_ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def write_srt(segments: list[Any], path: str | Path) -> Path:
    """Write `segments` (dicts or objects with start/end/text) as an SRT file.

    Each segment needs `start`, `end`, and `text` accessible via item/attribute
    access (see `_get`). Returns the Path written; creates parent directories;
    an empty segment list writes an empty file without raising.
    """
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    blocks = []
    for index, seg in enumerate(segments, start=1):
        start = _get(seg, "start")
        end = _get(seg, "end")
        text = _get(seg, "text") or ""
        blocks.append(
            f"{index}\n{_format_timestamp(start)} --> {_format_timestamp(end)}\n{text}\n"
        )

    content = "\n".join(blocks)
    out_path.write_text(content, encoding="utf-8")
    return out_path
