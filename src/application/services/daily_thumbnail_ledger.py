"""Durable memory of daily live covers (spec 004).

Lives in ``storage/learning/live_thumbnails.json`` (not touched by the session
cleanup). Entries come from covers we generated (``source=generated``) and from
the channel's own recent lives, read-only (``source=channel``).
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.application.services.learning.ledger_store import write_json_atomic

LEDGER_FILE = "live_thumbnails.json"
RECENT = 5


def ledger_path(storage: Path) -> Path:
    return Path(storage) / "learning" / LEDGER_FILE


def load_entries(storage: Path) -> list[dict]:
    path = ledger_path(storage)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    return [row for row in entries if isinstance(row, dict)] if isinstance(entries, list) else []


def _save(storage: Path, entries: list[dict]) -> None:
    write_json_atomic(ledger_path(storage), {"version": 1, "entries": entries})


def recent_entries(storage: Path, limit: int = RECENT) -> list[dict]:
    rows = sorted(load_entries(storage), key=lambda row: str(row.get("date", "")))
    return rows[-limit:]


def record(storage: Path, entry: dict) -> None:
    """Add or replace the entry with the same ``key`` (idempotent per session/video)."""
    entries = [row for row in load_entries(storage) if row.get("key") != entry.get("key")]
    entries.append({"recorded_at": datetime.now(UTC).isoformat(), **entry})
    _save(storage, entries)


def _thumbnail_url(thumbnails: Any) -> str | None:
    if not isinstance(thumbnails, dict):
        return None
    for size in ("maxres", "standard", "high", "medium", "default"):
        url = (thumbnails.get(size) or {}).get("url") if isinstance(thumbnails.get(size), dict) else None
        if url:
            return str(url)
    return None


def seed_from_channel(
    storage: Path,
    own_history: Iterable[dict],
    *,
    fetch: Callable[[str], bytes],
    hasher: Callable[[Any], int],
    is_live_title: Callable[[str], bool],
    limit: int = RECENT,
) -> int:
    """Read-only: remember the covers of the channel's latest lives. Returns entries added."""
    known = {row.get("key") for row in load_entries(storage)}
    lives = [
        row for row in own_history
        if isinstance(row, dict) and row.get("video_id") and is_live_title(str(row.get("title") or ""))
    ]
    lives.sort(key=lambda row: str(row.get("published_at") or ""), reverse=True)
    added = 0
    from PIL import Image

    for row in lives[:limit]:
        key = f"channel:{row['video_id']}"
        url = _thumbnail_url(row.get("thumbnails"))
        if key in known or not url:
            continue
        try:
            image = Image.open(io.BytesIO(fetch(url)))
            digest = hasher(image)
        except Exception:  # network/format problems only skip this cover
            continue
        record(storage, {
            "key": key, "source": "channel", "video_id": row["video_id"],
            "title": row.get("title"), "date": str(row.get("published_at") or "")[:10],
            "dhash": digest,
        })
        added += 1
    return added
