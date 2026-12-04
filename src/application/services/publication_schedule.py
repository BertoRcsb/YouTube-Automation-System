"""Staggered publication slots for post-live derivatives."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

DEFAULT_PATH = Path("config/knowledge/publication_schedule.yaml")
MIN_LEAD = timedelta(minutes=15)


def load_schedule(path: Path = DEFAULT_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _slot(day: date, hhmm: str, tz: ZoneInfo) -> datetime:
    hour, minute = (int(part) for part in hhmm.split(":"))
    return datetime.combine(day, time(hour, minute), tzinfo=tz).astimezone(UTC)


def _times(rule: dict) -> list[str]:
    raw = rule.get("times") or [rule["time"]]
    return sorted(dict.fromkeys(str(value) for value in raw))


def assign_slots(
    kinds: Iterable[str],
    *,
    live_day: date,
    taken: Iterable[datetime] = (),
    now: datetime | None = None,
    schedule: dict | None = None,
) -> list[tuple[int, str, datetime]]:
    """Return ``(index, kind, publish_at_utc)`` for each item, in input order.

    Each format walks an ordered sequence of ``(day, time)`` slots: ``times``
    (or the single ``time``) on every ``step_days`` day from ``start_offset_days``.
    A slot already occupied, in the past or less than 15 minutes ahead is
    skipped in favour of the next slot of the sequence (12:00 taken -> 20:00).
    """
    schedule = schedule or load_schedule()
    tz = ZoneInfo(schedule.get("timezone", "America/Sao_Paulo"))
    now = now or datetime.now(UTC)
    busy = {value.astimezone(UTC).replace(second=0, microsecond=0) for value in taken}
    result: list[tuple[int, str, datetime]] = []
    cursor: dict[str, int] = {}
    for index, kind in enumerate(kinds):
        rule = schedule[kind]
        times = _times(rule)
        step = max(int(rule.get("step_days", 1)), 1)
        start = int(rule.get("start_offset_days", 1))
        position = cursor.get(kind, 0)
        while True:
            day = live_day + timedelta(days=start + (position // len(times)) * step)
            when = _slot(day, times[position % len(times)], tz)
            if when not in busy and when - now >= MIN_LEAD:
                break
            position += 1
        busy.add(when)
        cursor[kind] = position + 1
        result.append((index, kind, when))
    return result

async def channel_schedule(client, channel_id: str) -> dict[str, datetime]:
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != channel_id or not channel.uploads_playlist_id:
        raise ValueError("Não foi possível verificar o canal da agenda.")
    videos, _ = await client.list_channel_videos(channel.uploads_playlist_id)
    details = await client.enrich_video_metadata([video.youtube_video_id for video in videos])
    return {
        video_id: datetime.fromisoformat(video.scheduled_publish_at)
        for video_id, video in details.items() if video.scheduled_publish_at
    }
