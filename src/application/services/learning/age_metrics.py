"""Channel measurement at fixed video ages and the weekly scoreboard (spec 007 RF-12).

`medir o canal` reads the channel and YouTube Analytics and writes only the local
learning ledgers. Every public video gets its metrics 2, 7 and 28 days after
publication, so results are compared between equal formats at the same age.
"""

from __future__ import annotations

import math
import re
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from src.application.services.daily_media_limits import SHORT_MAX
from src.application.services.daily_session_store import file_lock
from src.application.services.learning.ledger_store import (
    ensure_all_ledgers_exist,
    load_ledger,
    save_ledger,
)

AGES = (2, 7, 28)
# Analytics settles a day two to three days later; a window is read only after that.
ANALYTICS_LAG_DAYS = 3
# Analytics can answer a video late: a window with no row yet waits this many more days
# before the absence is recorded as missing data (None).
NO_ROW_GRACE_DAYS = 7
# Analytics days follow Pacific time, so windows, weeks and "today" use that calendar.
ANALYTICS_TZ = ZoneInfo("America/Los_Angeles")
LOOKBACK_DAYS = 90
COHORT_DAYS = 28
MAX_QUERIES = 30
MAX_CONSECUTIVE_FAILURES = 3
BATCH = 50
AGE_SOURCE = "youtube_analytics_age"
WEEK_SOURCE = "youtube_analytics_week"
FORMAT_LEDGERS = {
    "short": "shorts_performance",
    "live": "live_performance",
    "video": "video_performance",
}
FORMAT_LABELS = {"short": "Shorts", "live": "Lives", "video": "Vídeos"}
# Ledger metric -> Analytics column, with the names the ledgers already use.
# Impressions and CTR are not served by the API.
VIDEO_METRICS = {
    "views": "views",
    "watch_time_min": "estimatedMinutesWatched",
    "avg_view_duration_s": "averageViewDuration",
    "avg_view_pct": "averageViewPercentage",
    "subs_gained": "subscribersGained",
}
WEEK_METRICS = {
    "views": "views",
    "watch_time_min": "estimatedMinutesWatched",
    "subs_gained": "subscribersGained",
    "subs_lost": "subscribersLost",
}
# A Google API error prints its whole request URL before the reason.
_URL = re.compile(r"https?://\S+")


def _instant(value: Any) -> datetime | None:
    """API timestamp in UTC; a missing, malformed or naive value stays None."""
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None


def _number(value: Any) -> float | int | None:
    """Finite number as received; anything else is missing data, never zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _day(instant: datetime) -> date:
    return instant.astimezone(ANALYTICS_TZ).date()


def _closed(end: date, today: date) -> bool:
    return end + timedelta(days=ANALYTICS_LAG_DAYS) <= today


def _rows(record: Any) -> list[dict]:
    """Observations of a ledger entry; other writers keep entries of other shapes."""
    rows = record.get("observations") if isinstance(record, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _has(record: Any, evidence_id: str) -> bool:
    return any(row.get("evidence_id") == evidence_id for row in _rows(record))


def _age_evidence(video_id: str, age: int, metric: str) -> str:
    return f"{AGE_SOURCE}:{video_id}:d{age}:{metric}"


def _week_evidence(channel_id: str, start: date, end: date) -> str:
    return f"{WEEK_SOURCE}:{channel_id}:{start}:{end}"


def _observation(
    value: Any, source: str, evidence_id: str, observed_at: str, dimensions: dict
) -> dict:
    """Same record shape as ``ledger_store.record_observation``."""
    return {
        "value": _number(value),
        "source": source,
        "evidence_id": evidence_id,
        "observed_at": observed_at,
        "dimensions": dimensions,
    }


def video_format(video: dict) -> str | None:
    """The one format rule of the measurement: ``live``, ``short`` or ``video``.

    A broadcast that happened is a live whatever its length; otherwise up to
    SHORT_MAX seconds is a Short and anything longer a video. Without a measured
    duration the format stays unknown instead of being guessed.
    """
    if video.get("broadcast_started_at"):
        return "live"
    duration = _number(video.get("duration_seconds"))
    if not duration or duration < 0:
        return None
    return "short" if duration <= SHORT_MAX else "video"


def closed_weeks(today: date) -> list[tuple[date, date]]:
    """The last seven settled days and the seven before them, newest first."""
    end = today - timedelta(days=ANALYTICS_LAG_DAYS)
    return [(end - timedelta(days=6 + shift), end - timedelta(days=shift)) for shift in (0, 7)]


def due_windows(videos: list[dict], ledgers: dict[str, dict], today: date) -> list[dict]:
    """Closed and still unobserved age windows of the public videos, newest first.

    A window goes from the publication day to ``age`` days later, in the Analytics
    calendar, and is closed ANALYTICS_LAG_DAYS after its last day. ``today`` is a
    date of that calendar.
    """
    oldest = today - timedelta(days=LOOKBACK_DAYS)
    due = []
    for video in videos:
        published = _instant(video.get("published_at"))
        kind = video_format(video)
        if video.get("privacy_status") != "public" or published is None or kind is None:
            continue
        start = _day(published)
        if start < oldest:
            continue
        key = f"{video['video_id']}:views"
        for age in AGES:
            end = start + timedelta(days=age)
            evidence = _age_evidence(video["video_id"], age, "views")
            # Any format ledger counts: a window is never read twice.
            observed = any(
                _has(ledgers.get(name, {}).get(key), evidence) for name in FORMAT_LEDGERS.values()
            )
            if _closed(end, today) and not observed:
                due.append({"video": video, "format": kind, "age": age, "start": start, "end": end})
    return sorted(due, key=lambda window: (-window["start"].toordinal(), window["age"]))


async def _recent_uploads(client: Any, uploads_playlist_id: str | None, today: date) -> list[dict]:
    """Uploads inside the lookback; a live counts its age from the broadcast start."""
    listed, _pages = await client.list_channel_videos(uploads_playlist_id)
    details = await client.enrich_video_metadata([item.youtube_video_id for item in listed])
    oldest = today - timedelta(days=LOOKBACK_DAYS)
    videos: dict[str, dict] = {}
    for video_id, item in details.items():
        published = _instant(item.published_at)
        if published is None or _day(published) < oldest:
            continue
        videos[video_id] = {
            "video_id": video_id,
            "title": item.title,
            "privacy_status": item.privacy_status,
            "published_at": published.isoformat(),
            "duration_seconds": item.duration_seconds,
        }
    ids = list(videos)
    for offset in range(0, len(ids), BATCH):
        broadcasts = await client.list_live_broadcasts(
            broadcast_id=",".join(ids[offset : offset + BATCH]), max_results=BATCH
        )
        for row in broadcasts:
            started = _instant(row.get("actual_start"))
            if started and row.get("broadcast_id") in videos:
                videos[row["broadcast_id"]].update(
                    broadcast_started_at=started.isoformat(), published_at=started.isoformat()
                )
    return list(videos.values())


def _queue(
    pending: dict[str, list[tuple[str, dict]]],
    window: dict,
    row: dict,
    channel_id: str,
    observed_at: str,
) -> None:
    """Queue one video at one age; a missing row or column stays None, never zero."""
    video, age = window["video"], window["age"]
    video_id = video["video_id"]
    dimensions = {
        "channel_id": channel_id,
        "format": window["format"],
        "age_days": age,
        "published_at": video["published_at"],
        "period_start": window["start"].isoformat(),
        "period_end": window["end"].isoformat(),
    }
    rows = pending.setdefault(FORMAT_LEDGERS[window["format"]], [])
    for metric, column in VIDEO_METRICS.items():
        evidence = _age_evidence(video_id, age, metric)
        rows.append(
            (
                f"{video_id}:{metric}",
                _observation(row.get(column), AGE_SOURCE, evidence, observed_at, dimensions),
            )
        )
    # Packaging evidence: what the title got at this age.
    pending.setdefault("seo_packaging", []).append(
        (
            f"{video_id}:views",
            _observation(
                row.get("views"),
                AGE_SOURCE,
                _age_evidence(video_id, age, "packaging"),
                observed_at,
                {**dimensions, "title": video.get("title")},
            ),
        )
    )


def _append(base: Path, pending: dict[str, list[tuple[str, dict]]]) -> int:
    """Append the queued observations with one load and one save per ledger.

    Same rule as ``record_observation`` (an evidence_id is recorded once), without
    rewriting a whole ledger for each observation. The format ledgers go last:
    they are what marks a window as observed, so an interrupted run is redone.
    """
    added = 0
    with file_lock(base / ".daily-learning.lock"):
        ensure_all_ledgers_exist(base_dir=base)
        for name in ("seo_packaging", "channel_performance", *FORMAT_LEDGERS.values()):
            rows = pending.get(name)
            if not rows:
                continue
            ledger = load_ledger(name, base_dir=base)
            before = added
            for key, observation in rows:
                if _has(ledger.get(key), observation["evidence_id"]):
                    continue
                entry = ledger.setdefault(key, {"observations": []})
                entry.setdefault("observations", []).append(observation)
                added += 1
            if added > before:
                save_ledger(name, ledger, base_dir=base)
    return added


async def collect_age_metrics(
    client: Any,
    analytics: Any,
    *,
    channel_id: str,
    base_dir: Path | str,
    today: date,
    max_queries: int = MAX_QUERIES,
) -> dict:
    """Read the channel and Analytics and append what is due to the ledgers.

    Only read calls are made. A remote failure goes to ``falhas`` and what it left
    out is asked again by the next run; only another account's channel is refused.
    """
    base = Path(base_dir)
    failures: list[dict] = []
    report: dict[str, Any] = {
        "videos_publicos": None,
        "janelas_devidas": None,
        "janelas_gravadas": 0,
        "semanas_gravadas": 0,
        "observacoes_gravadas": 0,
        "consultas": 0,
        "falhas": failures,
    }

    def failed(
        step: str, error: Exception | str, window: str | None = None, video: str | None = None
    ) -> None:
        if not isinstance(error, str):
            # Without the URL the reason fits in what the report keeps.
            error = f"{type(error).__name__}: {_URL.sub('<url>', str(error))[:160]}"
        failures.append(
            {
                "etapa": step,
                **({"janela": window} if window else {}),
                **({"video": video} if video else {}),
                "erro": error,
            }
        )

    try:
        channel = await client.get_authenticated_channel()
    except Exception as exc:  # the scoreboard still comes out of the ledgers
        failed("canal", exc)
        return report
    if channel.youtube_channel_id != channel_id:
        raise ValueError("A conta conectada pertence a outro canal.")
    if analytics is None:
        failed("analytics", "cliente do YouTube Analytics indisponível")
        return report

    streak = 0

    async def ask(
        step: str, start: date, end: date, call: Callable[..., Awaitable[Any]], *args: Any
    ) -> Any:
        """One Analytics query inside the budget; a failure is reported and yields None."""
        nonlocal streak
        if report["consultas"] >= max_queries or streak >= MAX_CONSECUTIVE_FAILURES:
            return None
        report["consultas"] += 1
        try:
            answer = await call(*args, start, end)
        except Exception as exc:
            streak += 1
            failed(step, exc, f"{start}..{end}")
            return None
        streak = 0
        return answer

    ledgers = {
        name: load_ledger(name, base_dir=base)
        for name in ("channel_performance", *FORMAT_LEDGERS.values())
    }
    pending: dict[str, list[tuple[str, dict]]] = {}
    observed_at = datetime.now(UTC).isoformat()

    for start, end in closed_weeks(today):
        evidence = _week_evidence(channel_id, start, end)
        recorded = ledgers["channel_performance"].get(f"{channel_id}:weekly_views")
        if _has(recorded, f"{evidence}:views"):
            continue
        totals = await ask("semana", start, end, analytics.get_channel_totals)
        if totals is None:
            continue
        if not totals:
            # A channel week without a row is unexpected: it is left for the next run.
            failed("semana", "sem linha no Analytics", f"{start}..{end}")
            continue
        report["semanas_gravadas"] += 1
        dimensions = {
            "channel_id": channel_id,
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
        }
        for metric, column in WEEK_METRICS.items():
            pending.setdefault("channel_performance", []).append(
                (
                    f"{channel_id}:weekly_{metric}",
                    _observation(
                        totals.get(column),
                        WEEK_SOURCE,
                        f"{evidence}:{metric}",
                        observed_at,
                        dimensions,
                    ),
                )
            )

    uploads: list[dict] | None = None
    try:
        uploads = await _recent_uploads(client, channel.uploads_playlist_id, today)
    except Exception as exc:  # without the broadcasts no format is guessed
        failed("envios", exc)
    if uploads is not None:
        due = due_windows(uploads, ledgers, today)
        report["videos_publicos"] = sum(video["privacy_status"] == "public" for video in uploads)
        report["janelas_devidas"] = len(due)
        # Videos published on the same day share the window, hence one query.
        groups: dict[tuple[date, date], list[dict]] = {}
        for window in due:
            groups.setdefault((window["start"], window["end"]), []).append(window)
        for (start, end), windows in groups.items():
            for offset in range(0, len(windows), BATCH):
                batch = windows[offset : offset + BATCH]
                ids = [window["video"]["video_id"] for window in batch]
                rows = await ask("videos", start, end, analytics.get_video_metrics, ids)
                if rows is None:
                    continue
                by_id = {row.get("video"): row for row in rows}
                for window in batch:
                    video_id = window["video"]["video_id"]
                    row = by_id.get(video_id)
                    if (
                        row is None
                        and window["end"] + timedelta(days=ANALYTICS_LAG_DAYS + NO_ROW_GRACE_DAYS)
                        > today
                    ):
                        # Analytics may still answer: recording None now would hide the
                        # real number forever, so the next run asks again.
                        failed("videos", "sem linha ainda", f"{start}..{end}", video_id)
                        continue
                    _queue(pending, window, row or {}, channel_id, observed_at)
                    report["janelas_gravadas"] += 1

    report["observacoes_gravadas"] = _append(base, pending)
    return report


def _age_rows(ledger: dict, metric: str) -> Iterator[tuple[str, dict]]:
    """``(video_id, observation)`` for the age observations of one metric."""
    suffix = f":{metric}"
    for key, record in ledger.items():
        if not key.endswith(suffix):
            continue
        for row in _rows(record):
            if row.get("source") == AGE_SOURCE:
                yield key[: -len(suffix)], row


def _points(ledger: dict) -> list[dict]:
    """One row per video and age with what the scoreboard reads: views and minutes."""
    points: dict[tuple[str, Any], dict] = {}
    for metric in ("views", "watch_time_min"):
        for video_id, row in _age_rows(ledger, metric):
            dimensions = row.get("dimensions") or {}
            try:
                start = date.fromisoformat(str(dimensions.get("period_start")))
            except ValueError:
                continue
            age = dimensions.get("age_days")
            point = points.setdefault(
                (video_id, age),
                {
                    "video_id": video_id,
                    "age": age,
                    "start": start,
                    "published_at": dimensions.get("published_at"),
                },
            )
            point[metric] = _number(row.get("value"))
    return list(points.values())


def _cohorts(age: int, today: date) -> dict[str, tuple[date, date]]:
    """Publication days of the current and previous cohorts with ``age`` already closed."""
    last = today - timedelta(days=age + ANALYTICS_LAG_DAYS)
    return {
        "atual": (last - timedelta(days=COHORT_DAYS - 1), last),
        "anterior": (
            last - timedelta(days=2 * COHORT_DAYS - 1),
            last - timedelta(days=COHORT_DAYS),
        ),
    }


def _cell(points: list[dict], age: int, first: date, last: date) -> dict:
    rows = [point for point in points if point["age"] == age and first <= point["start"] <= last]
    views = [point["views"] for point in rows if point.get("views") is not None]
    minutes = [point["watch_time_min"] for point in rows if point.get("watch_time_min") is not None]
    return {
        "n": len(views),
        "mediana_views": round(median(views), 1) if views else None,
        "mediana_minutos": round(median(minutes), 1) if minutes else None,
        "sem_dado": sum(point.get("views") is None for point in rows),
    }


def _week(channel: dict, channel_id: str, start: date, end: date) -> tuple[dict, bool]:
    """Recorded channel totals of one week and whether anything was recorded for it."""
    evidence = _week_evidence(channel_id, start, end)
    values: dict[str, float | int | None] = {}
    found = False
    for metric in WEEK_METRICS:
        row = next(
            (
                item
                for item in _rows(channel.get(f"{channel_id}:weekly_{metric}"))
                if item.get("evidence_id") == f"{evidence}:{metric}"
            ),
            None,
        )
        found = found or row is not None
        values[metric] = _number(row.get("value")) if row else None
    minutes, gained, lost = values["watch_time_min"], values["subs_gained"], values["subs_lost"]
    totals = {
        "inicio": start.isoformat(),
        "fim": end.isoformat(),
        "views": values["views"],
        "horas": None if minutes is None else round(minutes / 60, 1),
        "inscritos_ganhos": gained,
        "inscritos_perdidos": lost,
        "inscritos_saldo": None if gained is None or lost is None else gained - lost,
    }
    return totals, found


def scoreboard(base_dir: Path | str, *, channel_id: str, today: date) -> dict:
    """Scoreboard read from the ledgers alone: nothing is written and gaps stay None.

    Channel totals of the last closed week and the one before; median views and
    minutes per format at each age, for the videos published in the last
    COHORT_DAYS with that age closed and in the COHORT_DAYS before them; the five
    best videos by seven-day views inside the lookback; and what is missing.
    """
    base = Path(base_dir)
    missing: list[str] = []
    channel = load_ledger("channel_performance", base_dir=base)
    weeks = {}
    for label, (start, end) in zip(("semana", "semana_anterior"), closed_weeks(today), strict=True):
        weeks[label], found = _week(channel, channel_id, start, end)
        if not found:
            missing.append(f"Canal de {start} a {end}: sem totais do Analytics.")

    titles = {
        video_id: (row.get("dimensions") or {}).get("title")
        for video_id, row in _age_rows(load_ledger("seo_packaging", base_dir=base), "views")
    }
    oldest = today - timedelta(days=LOOKBACK_DAYS)
    formats: dict[str, dict] = {}
    best: list[dict] = []
    for kind, name in FORMAT_LEDGERS.items():
        points = _points(load_ledger(name, base_dir=base))
        formats[kind] = {}
        for age in AGES:
            cells = {
                label: _cell(points, age, first, last)
                for label, (first, last) in _cohorts(age, today).items()
            }
            formats[kind][f"d{age}"] = cells
            if not cells["atual"]["n"]:
                missing.append(f"{FORMAT_LABELS[kind]} aos {age} dias: nenhum vídeo com dado.")
            if cells["atual"]["sem_dado"]:
                missing.append(
                    f"{FORMAT_LABELS[kind]} aos {age} dias: vídeos sem dado no Analytics: "
                    f"{cells['atual']['sem_dado']}."
                )
        best.extend(
            {
                "video_id": point["video_id"],
                "titulo": titles.get(point["video_id"]),
                "formato": kind,
                "publicado_em": point["published_at"],
                "views": point["views"],
            }
            for point in points
            if point["age"] == 7 and point.get("views") is not None and point["start"] >= oldest
        )
    best.sort(key=lambda row: (-row["views"], row["video_id"]))
    return {
        "calendario": ANALYTICS_TZ.key,
        "referencia": today.isoformat(),
        "canal": weeks,
        "coortes": {
            f"d{age}": {
                label: {"de": first.isoformat(), "ate": last.isoformat()}
                for label, (first, last) in _cohorts(age, today).items()
            }
            for age in AGES
        },
        "formatos": formats,
        "melhores_7_dias": best[:5],
        "faltando": missing,
    }


async def measure_channel(
    client: Any,
    analytics: Any,
    *,
    channel_id: str,
    base_dir: Path | str,
    today: date | None = None,
    max_queries: int = MAX_QUERIES,
) -> dict:
    """`medir o canal`: collect what is due, then the scoreboard; never writes to the channel."""
    today = today or datetime.now(ANALYTICS_TZ).date()
    collected = await collect_age_metrics(
        client,
        analytics,
        channel_id=channel_id,
        base_dir=base_dir,
        today=today,
        max_queries=max_queries,
    )
    failures = collected.pop("falhas")
    due = collected["janelas_devidas"]
    left = None if due is None else due - collected["janelas_gravadas"]
    warnings = []
    if failures:
        warnings.append(
            f"Leituras com falha: {len(failures)}. O que faltou será lido na próxima execução."
        )
    if left:
        warnings.append(
            f"Janelas de vídeo que ficaram para a próxima execução: {left}. "
            "Rode `medir o canal` de novo."
        )
    return {
        "status": "PARCIAL" if failures or left else "MEDIDO",
        "channel_id": channel_id,
        "coleta": {**collected, "janelas_pendentes": left},
        "falhas": failures,
        "avisos": warnings,
        "placar": scoreboard(base_dir, channel_id=channel_id, today=today),
    }
