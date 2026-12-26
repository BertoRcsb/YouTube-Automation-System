"""Staggered publication slots for post-live derivatives."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

DEFAULT_PATH = Path("config/knowledge/publication_schedule.yaml")
MIN_LEAD = timedelta(minutes=15)
DERIVATIVE_FORMATS = ("shorts", "cuts", "gameplay")


def load_schedule(path: Path = DEFAULT_PATH) -> dict:
    schedule = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(schedule, dict):
        raise ValueError(f"publication schedule must contain a YAML mapping: {path}")
    return schedule


def _positive_int(value: object, name: str) -> int:
    # bool is an int subclass; `max_per_day: yes` in YAML must not mean 1.
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} deve ser um inteiro maior que zero.")
    return value


def post_live_policy(schedule: dict | None = None) -> dict:
    """Formats `live finalizada` prepares and publishes, and the Shorts per live.

    Read from the optional ``post_live`` key. Without it the previous behaviour
    stands: the three formats and no explicit limit (``shorts_per_live`` is None).
    """
    from_config = schedule is None
    schedule = schedule or load_schedule()
    policy = schedule.get("post_live")
    if from_config:
        policy = _profile_post_live(policy)
    if policy is None:
        return {"formats": DERIVATIVE_FORMATS, "shorts_per_live": None}
    if not isinstance(policy, dict):
        raise ValueError("post_live deve ser um mapa com formats e shorts_per_live.")
    formats = policy.get("formats", DERIVATIVE_FORMATS)
    if not isinstance(formats, (list, tuple)) or not formats:
        raise ValueError("post_live.formats deve listar pelo menos um formato.")
    unknown = [item for item in formats if item not in DERIVATIVE_FORMATS]
    if unknown:
        raise ValueError(
            f"post_live.formats tem formato desconhecido: {', '.join(map(str, unknown))}. "
            f"Use {', '.join(DERIVATIVE_FORMATS)}."
        )
    per_live = policy.get("shorts_per_live")
    if per_live is not None:
        per_live = _positive_int(per_live, "post_live.shorts_per_live")
    return {"formats": tuple(dict.fromkeys(formats)), "shorts_per_live": per_live}


def _profile_post_live(policy: dict | None) -> dict | None:
    """The channel profile (``pos_live``) overrides the system default (spec 016)."""
    from src.application.services.channel_profile import ChannelProfileError, load_channel_profile

    try:
        profile = load_channel_profile()
    except ChannelProfileError:
        return policy
    if profile.post_live_formats is None and profile.shorts_per_live is None:
        return policy
    merged = dict(policy or {})
    if profile.post_live_formats is not None:
        merged["formats"] = list(profile.post_live_formats)
    if profile.shorts_per_live is not None:
        merged["shorts_per_live"] = profile.shorts_per_live
    return merged


def social_backfill_policy(schedule: dict | None = None) -> dict:
    """Settings of the temporary Instagram batch (spec 010), validated.

    Read from the ``social_backfill`` key: the game whose best Shorts are reposted,
    the daily Reel ``times`` (HH:MM, America/Sao_Paulo), the batch size, the longest
    Reel the direct upload accepts and the Analytics lookback.
    """
    schedule = load_schedule() if schedule is None else schedule
    policy = schedule.get("social_backfill")
    if not isinstance(policy, dict):
        raise ValueError("Falta o bloco social_backfill em publication_schedule.yaml.")
    game = policy.get("game")
    if not isinstance(game, str) or not game.strip():
        raise ValueError("social_backfill.game deve ser o nome do jogo.")
    raw = policy.get("times")
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError("social_backfill.times deve listar pelo menos um horário HH:MM.")
    times = []
    for value in raw:
        try:
            hour, minute = (int(part) for part in str(value).split(":"))
        except ValueError as exc:
            raise ValueError(f"Horário inválido em social_backfill.times: {value!r}.") from exc
        if not (0 <= hour < 24 and 0 <= minute < 60):
            raise ValueError(f"Horário inválido em social_backfill.times: {value!r}.")
        times.append(f"{hour:02d}:{minute:02d}")
    return {
        "game": game.strip(),
        "times": sorted(dict.fromkeys(times)),
        "max_items": _positive_int(policy.get("max_items"), "social_backfill.max_items"),
        "instagram_max_seconds": _positive_int(
            policy.get("instagram_max_seconds"), "social_backfill.instagram_max_seconds"
        ),
        "lookback_days": _positive_int(
            policy.get("lookback_days"), "social_backfill.lookback_days"
        ),
    }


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

    With the optional ``max_per_day`` a local day is full for the format once
    that many of its ``times`` are occupied, and the item moves to the next day.
    Occupied slots carry no format, so the format's own times identify them.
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
        cap = rule.get("max_per_day")
        if cap is not None:
            # A cap below one would never find a free day.
            cap = _positive_int(cap, f"{kind}.max_per_day")
        position = cursor.get(kind, 0)
        while True:
            day = live_day + timedelta(days=start + (position // len(times)) * step)
            when = _slot(day, times[position % len(times)], tz)
            full = cap is not None and len(busy & {_slot(day, t, tz) for t in times}) >= cap
            if when not in busy and when - now >= MIN_LEAD and not full:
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
        for video_id, video in details.items()
        if video.scheduled_publish_at
    }
