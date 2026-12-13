"""Spec 007 RF-12: `medir o canal` — metrics at fixed ages in the ledgers and the scoreboard."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.application.ports.youtube_gateway import YouTubeChannelData, YouTubeVideoData
from src.application.services.learning.age_metrics import (
    MAX_CONSECUTIVE_FAILURES,
    closed_weeks,
    due_windows,
    measure_channel,
    scoreboard,
    video_format,
)
from src.application.services.learning.ledger_store import load_ledger, save_ledger
from src.application.services.learning.ledgers import LEDGER_NAMES

CHANNEL = "UC_canal_do_dono"
TODAY = date(2026, 12, 20)  # date of the run in the Analytics calendar
LAST_WEEK = (date(2026, 12, 11), date(2026, 12, 17))
WEEK_BEFORE = (date(2026, 12, 4), date(2026, 12, 10))
READS = {
    "get_authenticated_channel",
    "list_channel_videos",
    "enrich_video_metadata",
    "list_live_broadcasts",
}
VIDEO_METRICS = {"views", "watch_time_min", "avg_view_duration_s", "avg_view_pct", "subs_gained"}


def _published(days_ago: int) -> str:
    # 20:00 UTC is midday in the Pacific calendar Analytics uses: same day in both.
    moment = datetime.combine(TODAY - timedelta(days=days_ago), time(20), tzinfo=UTC)
    return moment.isoformat().replace("+00:00", "Z")


def _video(
    video_id: str, *, days_ago: int, seconds: float, privacy: str = "public", **extra
) -> YouTubeVideoData:
    return YouTubeVideoData(
        youtube_video_id=video_id,
        title=f"Título de {video_id}",
        published_at=_published(days_ago),
        duration_seconds=seconds,
        privacy_status=privacy,
        live_broadcast_content="none",
        **extra,
    )


def _row(views: int, minutes: float) -> dict:
    return {
        "views": views,
        "estimatedMinutesWatched": minutes,
        "averageViewDuration": 21,
        "averageViewPercentage": 61.5,
        "subscribersGained": 0,
        # Returned by the same report and not kept in the ledgers.
        "likes": 3,
        "comments": 1,
        "shares": 2,
    }


class FakeYouTube:
    """Only the four read calls exist: touching any write method fails the test."""

    def __init__(self, videos, *, channel_id: str = CHANNEL, lives: dict | None = None):
        self.videos = list(videos)
        self.channel_id = channel_id
        self.lives = lives or {}
        self.calls: list[str] = []

    async def get_authenticated_channel(self):
        self.calls.append("get_authenticated_channel")
        return YouTubeChannelData(
            youtube_channel_id=self.channel_id, name="Canal", uploads_playlist_id="UU_envios"
        )

    async def list_channel_videos(self, uploads_playlist_id):
        self.calls.append("list_channel_videos")
        assert uploads_playlist_id == "UU_envios"
        listed = [
            YouTubeVideoData(youtube_video_id=video.youtube_video_id, title=video.title)
            for video in self.videos
        ]
        return listed, 1

    async def enrich_video_metadata(self, video_ids):
        self.calls.append("enrich_video_metadata")
        return {
            video.youtube_video_id: video
            for video in self.videos
            if video.youtube_video_id in video_ids
        }

    async def list_live_broadcasts(
        self, *, broadcast_status="active", max_results=10, broadcast_id=None
    ):
        self.calls.append("list_live_broadcasts")
        wanted = set((broadcast_id or "").split(","))
        assert len(wanted) <= max_results
        return [
            {"broadcast_id": video_id, "actual_start": started}
            for video_id, started in self.lives.items()
            if video_id in wanted
        ]


class FakeAnalytics:
    def __init__(self, rows: dict | None = None, *, totals: dict | None = None, fails=None):
        self.rows = rows or {}  # video_id -> {age: row}
        self.totals = totals  # (start, end) -> row; None answers every week
        self.fails = fails or (lambda kind, start, end: False)
        self.video_queries: list[tuple] = []
        self.total_queries: list[tuple] = []

    async def get_video_metrics(self, video_ids, start, end):
        self.video_queries.append((tuple(video_ids), start, end))
        if self.fails("videos", start, end):
            raise RuntimeError("quota do Analytics esgotada")
        age = (end - start).days
        return [
            {"video": video_id, **self.rows[video_id][age]}
            for video_id in video_ids
            if age in self.rows.get(video_id, {})
        ]

    async def get_channel_totals(self, start, end):
        self.total_queries.append((start, end))
        if self.fails("semana", start, end):
            raise RuntimeError("quota do Analytics esgotada")
        if self.totals is None:
            return {
                "views": 100,
                "estimatedMinutesWatched": 600,
                "subscribersGained": 2,
                "subscribersLost": 1,
            }
        return self.totals.get((start, end), {})


async def _measure(learning, youtube, analytics, **options) -> dict:
    return await measure_channel(
        youtube, analytics, channel_id=CHANNEL, base_dir=learning, today=TODAY, **options
    )


def _files(learning) -> dict:
    return {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in sorted(learning.glob("*.json"))
    }


def _values(learning, ledger: str, key: str) -> list:
    return [row["value"] for row in load_ledger(ledger, base_dir=learning)[key]["observations"]]


@pytest.mark.parametrize(
    ("video", "expected"),
    [
        ({"duration_seconds": 26.0}, "short"),
        ({"duration_seconds": 180.0}, "short"),
        ({"duration_seconds": 180.5}, "video"),
        ({"duration_seconds": 1380.0}, "video"),
        ({"duration_seconds": 6180.0, "broadcast_started_at": "2026-12-09T01:30:00+00:00"}, "live"),
        # A broadcast that happened is a live even when it was cut short.
        ({"duration_seconds": 95.0, "broadcast_started_at": "2026-12-09T01:30:00+00:00"}, "live"),
        # Without a measured duration the format is unknown, never guessed.
        ({"duration_seconds": None}, None),
        ({"duration_seconds": 0.0}, None),
        ({}, None),
    ],
)
def test_one_rule_decides_the_format(video, expected):
    assert video_format(video) == expected


def test_closed_weeks_are_the_last_seven_settled_days_and_the_seven_before():
    assert closed_weeks(TODAY) == [LAST_WEEK, WEEK_BEFORE]


def test_due_windows_need_a_closed_window_and_no_earlier_observation():
    day = TODAY - timedelta(days=10)
    video = {
        "video_id": "short-10d",
        "privacy_status": "public",
        "published_at": _published(10),
        "duration_seconds": 26.0,
    }

    due = due_windows([video], {}, TODAY)
    assert [(row["age"], row["format"], row["start"], row["end"]) for row in due] == [
        (2, "short", day, day + timedelta(days=2)),
        (7, "short", day, day + timedelta(days=7)),
    ]
    # One day earlier the seven-day window still lacks the three days Analytics needs.
    assert [row["age"] for row in due_windows([video], {}, TODAY - timedelta(days=1))] == [2]

    observed = {
        "shorts_performance": {
            "short-10d:views": {
                "observations": [{"evidence_id": "youtube_analytics_age:short-10d:d2:views"}]
            }
        }
    }
    assert [row["age"] for row in due_windows([video], observed, TODAY)] == [7]

    for change in (
        {"privacy_status": "private"},
        {"privacy_status": "unlisted"},
        {"duration_seconds": None},
        {"published_at": None},
        {"published_at": _published(120)},  # older than the 90-day lookback
    ):
        assert due_windows([{**video, **change}], {}, TODAY) == []


async def test_public_video_ten_days_old_gets_two_and_seven_days_but_not_twenty_eight(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube([_video("short-10d", days_ago=10, seconds=26.0)])
    analytics = FakeAnalytics(
        {"short-10d": {2: _row(120, 31), 7: _row(175, 44.5), 28: _row(999, 999)}}
    )

    result = await _measure(learning, youtube, analytics)

    day = TODAY - timedelta(days=10)
    assert analytics.video_queries == [
        (("short-10d",), day, day + timedelta(days=2)),
        (("short-10d",), day, day + timedelta(days=7)),
    ]
    ledger = load_ledger("shorts_performance", base_dir=learning)
    views = ledger["short-10d:views"]["observations"]
    assert [(row["dimensions"]["age_days"], row["value"]) for row in views] == [(2, 120), (7, 175)]
    assert _values(learning, "shorts_performance", "short-10d:watch_time_min") == [31, 44.5]
    assert views[0]["source"] == "youtube_analytics_age"
    assert views[0]["dimensions"] == {
        "channel_id": CHANNEL,
        "format": "short",
        "age_days": 2,
        "published_at": datetime.combine(day, time(20), tzinfo=UTC).isoformat(),
        "period_start": day.isoformat(),
        "period_end": (day + timedelta(days=2)).isoformat(),
    }
    assert datetime.fromisoformat(views[0]["observed_at"]).tzinfo is not None
    assert {key.split(":")[1] for key in ledger} == VIDEO_METRICS
    # A zero that Analytics really returned is a number, not missing data.
    assert _values(learning, "shorts_performance", "short-10d:subs_gained") == [0, 0]

    assert result["status"] == "MEDIDO"
    assert result["channel_id"] == CHANNEL
    assert result["falhas"] == []
    assert result["avisos"] == []
    assert result["coleta"] == {
        "videos_publicos": 1,
        "janelas_devidas": 2,
        "janelas_gravadas": 2,
        "janelas_pendentes": 0,
        "semanas_gravadas": 2,
        # Two windows of five metrics, their two packaging rows and two weeks of four totals.
        "observacoes_gravadas": 2 * 5 + 2 + 2 * 4,
        "consultas": 4,
    }
    # The channel is only read.
    assert set(youtube.calls) == READS


async def test_measurement_keeps_the_six_ledgers_and_what_other_writers_recorded(tmp_path):
    learning = tmp_path / "learning"
    daily = {
        "daily:abc": {
            "observations": [
                {
                    "value": None,
                    "source": "VERIFIED_PUBLICATION",
                    "evidence_id": "sha",
                    "observed_at": "2026-12-02T11:36:19+00:00",
                    "dimensions": {"format": "shorts"},
                }
            ]
        }
    }
    # The legacy pattern analysis rewrites this ledger with its own top-level shape.
    legacy = {
        "status": "OK",
        "sample_size": 12,
        "ctr_by_title_length": {"short": 0.05},
        "observations": {},
    }
    save_ledger("shorts_performance", daily, base_dir=learning)
    save_ledger("seo_packaging", legacy, base_dir=learning)
    youtube = FakeYouTube([_video("short-10d", days_ago=10, seconds=26.0)])
    analytics = FakeAnalytics({"short-10d": {2: _row(120, 31), 7: _row(175, 44.5)}})

    result = await _measure(learning, youtube, analytics)

    assert sorted(path.name for path in learning.glob("*.json")) == sorted(
        f"{name}.json" for name in LEDGER_NAMES
    )
    assert load_ledger("market_benchmarks", base_dir=learning) == {}
    assert load_ledger("shorts_performance", base_dir=learning)["daily:abc"] == daily["daily:abc"]
    packaging = load_ledger("seo_packaging", base_dir=learning)
    assert {key: packaging[key] for key in legacy} == legacy
    rows = packaging["short-10d:views"]["observations"]
    assert [
        (row["value"], row["dimensions"]["age_days"], row["dimensions"]["title"]) for row in rows
    ] == [(120, 2, "Título de short-10d"), (175, 7, "Título de short-10d")]
    assert result["placar"]["melhores_7_dias"] == [
        {
            "video_id": "short-10d",
            "titulo": "Título de short-10d",
            "formato": "short",
            "publicado_em": datetime.combine(
                TODAY - timedelta(days=10), time(20), tzinfo=UTC
            ).isoformat(),
            "views": 175,
        }
    ]


async def test_second_run_records_nothing_new(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube(
        [
            _video("short-10d", days_ago=10, seconds=26.0),
            # Both windows are past the grace period, so the absence is recorded once.
            _video("sem-linha", days_ago=20, seconds=40.0),
        ]
    )
    analytics = FakeAnalytics({"short-10d": {2: _row(120, 31), 7: _row(175, 44.5)}})
    first = await _measure(learning, youtube, analytics)
    before = _files(learning)
    asked = (len(analytics.video_queries), len(analytics.total_queries))

    second = await _measure(learning, youtube, analytics)

    assert _files(learning) == before
    # Nothing is asked again, including the window that came back without a row.
    assert (len(analytics.video_queries), len(analytics.total_queries)) == asked
    assert second["status"] == "MEDIDO"
    assert second["coleta"]["janelas_devidas"] == 0
    assert second["coleta"]["observacoes_gravadas"] == 0
    assert second["coleta"]["consultas"] == 0
    assert second["placar"] == first["placar"]


async def test_interrupted_run_is_redone_without_duplicating_what_it_had_saved(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube([_video("short-10d", days_ago=10, seconds=26.0)])
    analytics = FakeAnalytics({"short-10d": {2: _row(120, 31), 7: _row(175, 44.5)}})
    await _measure(learning, youtube, analytics)
    packaging = load_ledger("seo_packaging", base_dir=learning)
    channel = load_ledger("channel_performance", base_dir=learning)
    # As if the run had stopped after the other ledgers and before the format ledger.
    save_ledger("shorts_performance", {}, base_dir=learning)

    result = await _measure(learning, youtube, analytics)

    # The windows are read again and only the rows that were missing are added.
    assert result["status"] == "MEDIDO"
    assert result["coleta"]["janelas_gravadas"] == 2
    assert result["coleta"]["observacoes_gravadas"] == 2 * 5
    assert _values(learning, "shorts_performance", "short-10d:views") == [120, 175]
    assert load_ledger("seo_packaging", base_dir=learning) == packaging
    assert load_ledger("channel_performance", base_dir=learning) == channel


async def test_private_scheduled_unlisted_and_unclassified_videos_are_ignored(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube(
        [
            _video("publico", days_ago=10, seconds=26.0),
            _video("privado", days_ago=10, seconds=26.0, privacy="private"),
            _video(
                "agendado",
                days_ago=10,
                seconds=600.0,
                privacy="private",
                scheduled_publish_at="2026-12-25T20:00:00Z",
            ),
            _video("nao-listado", days_ago=10, seconds=600.0, privacy="unlisted"),
            # A broadcast created but never started has no duration and no start.
            _video("live-marcada", days_ago=10, seconds=0.0),
            _video("antigo", days_ago=120, seconds=26.0),
        ],
        lives={"live-marcada": None},
    )
    analytics = FakeAnalytics({"publico": {2: _row(120, 31), 7: _row(175, 44.5)}})

    result = await _measure(learning, youtube, analytics)

    assert {video_id for ids, _start, _end in analytics.video_queries for video_id in ids} == {
        "publico"
    }
    recorded = {
        key.split(":")[0] for name in LEDGER_NAMES for key in load_ledger(name, base_dir=learning)
    }
    assert recorded == {"publico", CHANNEL}
    # Counted inside the 90-day lookback: "publico" and the broadcast that never happened.
    assert result["coleta"]["videos_publicos"] == 2
    assert result["status"] == "MEDIDO"


async def test_missing_analytics_data_stays_none_never_zero(tmp_path):
    learning = tmp_path / "learning"
    # Old enough for the two-day window to be past the Analytics delay; the seven-day one is not.
    youtube = FakeYouTube(
        [
            _video("com-linha", days_ago=12, seconds=26.0),
            _video("sem-linha", days_ago=12, seconds=40.0),
        ]
    )
    row = _row(80, 20)
    del row["averageViewPercentage"]
    analytics = FakeAnalytics({"com-linha": {2: row, 7: _row(90, 25)}})

    result = await _measure(learning, youtube, analytics)

    assert len(analytics.video_queries) == 2  # one query per age for both videos
    assert _values(learning, "shorts_performance", "com-linha:views") == [80, 90]
    assert _values(learning, "shorts_performance", "com-linha:avg_view_pct") == [None, 61.5]
    for metric in VIDEO_METRICS:
        assert _values(learning, "shorts_performance", f"sem-linha:{metric}") == [None]
    assert _values(learning, "seo_packaging", "sem-linha:views") == [None]
    current = result["placar"]["formatos"]["short"]["d2"]["atual"]
    assert current == {"n": 1, "mediana_views": 80, "mediana_minutos": 20, "sem_dado": 1}
    assert "Shorts aos 2 dias: vídeos sem dado no Analytics: 1." in result["placar"]["faltando"]
    # The seven-day window of the video without a row is still waiting for Analytics.
    assert [f["video"] for f in result["falhas"]] == ["sem-linha"]
    assert result["status"] == "PARCIAL"


async def test_no_row_in_a_recent_window_is_not_recorded_and_stays_pending(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube([_video("atrasado", days_ago=6, seconds=26.0)])
    analytics = FakeAnalytics({})

    result = await _measure(learning, youtube, analytics)

    assert load_ledger("shorts_performance", base_dir=learning) == {}
    assert load_ledger("seo_packaging", base_dir=learning) == {}
    assert result["status"] == "PARCIAL"
    assert result["coleta"]["janelas_gravadas"] == 0
    assert result["coleta"]["janelas_pendentes"] == 1
    assert [(f["etapa"], f["video"], f["erro"]) for f in result["falhas"]] == [
        ("videos", "atrasado", "sem linha ainda")
    ]

    # The row arrives later: the next run records the real number.
    analytics.rows = {"atrasado": {2: _row(120, 31)}}
    result = await _measure(learning, youtube, analytics)

    assert _values(learning, "shorts_performance", "atrasado:views") == [120]
    assert result["status"] == "MEDIDO"
    assert result["falhas"] == []

    # And a window already observed is not read again.
    analytics.video_queries.clear()
    await _measure(learning, youtube, analytics)
    assert analytics.video_queries == []


async def test_no_row_in_an_old_window_records_none_after_the_grace_period(tmp_path):
    learning = tmp_path / "learning"
    # The two-day window closed ten days ago: three of Analytics delay plus seven of grace.
    youtube = FakeYouTube([_video("sumido", days_ago=12, seconds=26.0)])
    analytics = FakeAnalytics({"sumido": {7: _row(50, 9)}})

    result = await _measure(learning, youtube, analytics)

    for metric in VIDEO_METRICS:
        assert _values(learning, "shorts_performance", f"sumido:{metric}")[0] is None
    views = load_ledger("shorts_performance", base_dir=learning)["sumido:views"]["observations"]
    assert [(row["dimensions"]["age_days"], row["value"]) for row in views] == [(2, None), (7, 50)]
    assert result["status"] == "MEDIDO"

    # One day earlier the same window would still have been pending.
    other = tmp_path / "other"
    youtube = FakeYouTube([_video("quase", days_ago=11, seconds=26.0)])
    result = await _measure(other, youtube, FakeAnalytics({}))
    assert load_ledger("shorts_performance", base_dir=other) == {}
    assert result["coleta"]["janelas_pendentes"] == 2


async def test_analytics_failure_is_a_partial_status_and_only_the_failed_window_is_retried(
    tmp_path,
):
    learning = tmp_path / "learning"
    youtube = FakeYouTube([_video("short-10d", days_ago=10, seconds=26.0)])
    analytics = FakeAnalytics(
        {"short-10d": {2: _row(120, 31), 7: _row(175, 44.5)}},
        fails=lambda kind, start, end: kind == "videos" and (end - start).days == 7,
    )

    result = await _measure(learning, youtube, analytics)

    day = TODAY - timedelta(days=10)
    assert result["status"] == "PARCIAL"
    assert result["falhas"] == [
        {
            "etapa": "videos",
            "janela": f"{day}..{day + timedelta(days=7)}",
            "erro": "RuntimeError: quota do Analytics esgotada",
        }
    ]
    assert result["coleta"]["janelas_gravadas"] == 1
    assert result["coleta"]["janelas_pendentes"] == 1
    assert len(result["avisos"]) == 2
    # What Analytics did answer is kept: the two-day window and both weeks.
    assert _values(learning, "shorts_performance", "short-10d:views") == [120]
    assert result["placar"]["canal"]["semana"]["views"] == 100

    analytics.fails = lambda kind, start, end: False
    analytics.video_queries.clear()
    analytics.total_queries.clear()
    retry = await _measure(learning, youtube, analytics)

    assert analytics.video_queries == [(("short-10d",), day, day + timedelta(days=7))]
    assert analytics.total_queries == []
    assert retry["status"] == "MEDIDO"
    assert _values(learning, "shorts_performance", "short-10d:views") == [120, 175]


async def test_analytics_down_never_raises_and_stops_after_consecutive_failures(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube(
        [_video(f"short-{age}d", days_ago=age, seconds=26.0) for age in (6, 7, 8, 9, 40)]
    )
    analytics = FakeAnalytics(fails=lambda kind, start, end: True)

    result = await _measure(learning, youtube, analytics)

    assert result["status"] == "PARCIAL"
    assert len(analytics.total_queries) + len(analytics.video_queries) == MAX_CONSECUTIVE_FAILURES
    assert [row["etapa"] for row in result["falhas"]] == ["semana", "semana", "videos"]
    assert result["coleta"]["janelas_gravadas"] == 0
    assert result["coleta"]["observacoes_gravadas"] == 0
    assert all(load_ledger(name, base_dir=learning) == {} for name in LEDGER_NAMES)
    # Missing data is reported as missing, never as zero.
    assert result["placar"]["canal"]["semana"]["views"] is None
    assert result["placar"]["formatos"]["short"]["d2"]["atual"]["mediana_views"] is None


async def test_failure_report_keeps_the_api_reason_and_leaves_the_request_url_out(tmp_path):
    from googleapiclient.errors import HttpError

    # A Google API error prints the whole request URL before the reason.
    uri = (
        "https://youtubeanalytics.googleapis.com/v2/reports?ids=channel%3D%3DMINE"
        "&startDate=2026-12-11&endDate=2026-12-17"
        "&metrics=views%2CestimatedMinutesWatched%2CsubscribersGained%2CsubscribersLost&alt=json"
    )
    reason = "Request had insufficient authentication scopes."
    body = json.dumps({"error": {"code": 403, "message": reason}}).encode()

    class Forbidden(FakeAnalytics):
        async def get_channel_totals(self, start, end):
            self.total_queries.append((start, end))
            raise HttpError(SimpleNamespace(status=403, reason="Forbidden"), body, uri=uri)

    result = await _measure(tmp_path / "learning", FakeYouTube([]), Forbidden())

    assert result["status"] == "PARCIAL"
    assert [row["etapa"] for row in result["falhas"]] == ["semana", "semana"]
    for row in result["falhas"]:
        assert row["erro"].startswith("HttpError: <HttpError 403 ")
        assert reason in row["erro"]
        assert "http" not in row["erro"].casefold().replace("httperror", "")


async def test_week_without_a_row_is_not_recorded_and_is_asked_again(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube([])
    totals = {
        LAST_WEEK: {
            "views": 1800,
            "estimatedMinutesWatched": 2010,
            "subscribersGained": 5,
            "subscribersLost": 1,
        }
    }
    analytics = FakeAnalytics(totals=totals)

    result = await _measure(learning, youtube, analytics)

    assert result["status"] == "PARCIAL"
    assert result["falhas"] == [
        {
            "etapa": "semana",
            "janela": f"{WEEK_BEFORE[0]}..{WEEK_BEFORE[1]}",
            "erro": "sem linha no Analytics",
        }
    ]
    assert result["placar"]["canal"]["semana_anterior"]["views"] is None
    assert (
        f"Canal de {WEEK_BEFORE[0]} a {WEEK_BEFORE[1]}: sem totais do Analytics."
        in result["placar"]["faltando"]
    )

    analytics.total_queries.clear()
    await _measure(learning, youtube, analytics)
    assert analytics.total_queries == [WEEK_BEFORE]


async def test_analytics_unavailable_is_partial_and_still_returns_the_scoreboard(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube([_video("short-10d", days_ago=10, seconds=26.0)])

    result = await _measure(learning, youtube, None)

    assert result["status"] == "PARCIAL"
    assert [row["etapa"] for row in result["falhas"]] == ["analytics"]
    assert result["coleta"]["videos_publicos"] is None
    assert result["placar"]["melhores_7_dias"] == []


async def test_channel_reading_failures_are_partial_and_keep_what_could_be_measured(tmp_path):
    learning = tmp_path / "learning"

    class NoUploads(FakeYouTube):
        async def list_live_broadcasts(self, **_options):
            raise RuntimeError("liveBroadcasts indisponível")

    youtube = NoUploads([_video("short-10d", days_ago=10, seconds=26.0)])
    analytics = FakeAnalytics({"short-10d": {2: _row(120, 31)}})

    result = await _measure(learning, youtube, analytics)

    assert result["status"] == "PARCIAL"
    assert result["falhas"] == [
        {"etapa": "envios", "erro": "RuntimeError: liveBroadcasts indisponível"}
    ]
    # Without confirming the broadcasts no format is guessed: no video is read.
    assert analytics.video_queries == []
    assert result["coleta"]["videos_publicos"] is None
    assert result["coleta"]["janelas_pendentes"] is None
    assert result["coleta"]["semanas_gravadas"] == 2
    assert result["placar"]["canal"]["semana"]["views"] == 100

    class NoChannel(FakeYouTube):
        async def get_authenticated_channel(self):
            raise RuntimeError("quota da API de dados")

    analytics = FakeAnalytics()
    result = await _measure(tmp_path / "outro", NoChannel([]), analytics)
    assert result["status"] == "PARCIAL"
    assert [row["etapa"] for row in result["falhas"]] == ["canal"]
    # The channel was not confirmed, so Analytics is not asked about "MINE".
    assert analytics.total_queries == []


async def test_another_account_is_refused_before_any_analytics_read(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube(
        [_video("short-10d", days_ago=10, seconds=26.0)], channel_id="UC_outro_canal"
    )
    analytics = FakeAnalytics({"short-10d": {2: _row(120, 31)}})

    with pytest.raises(ValueError, match="outro canal"):
        await _measure(learning, youtube, analytics)

    assert analytics.total_queries == []
    assert analytics.video_queries == []
    assert not learning.exists()


async def test_live_counts_from_the_broadcast_start_in_the_analytics_calendar(tmp_path):
    learning = tmp_path / "learning"
    # Created days before; on air at 22:30 in Brasília: 01:30 UTC of the 9th, still the 8th
    # in the Pacific calendar.
    youtube = FakeYouTube(
        [_video("live-arma", days_ago=20, seconds=6180.0)],
        lives={"live-arma": "2026-12-09T01:30:00Z"},
    )
    analytics = FakeAnalytics({"live-arma": {2: _row(70, 1400), 7: _row(76, 1500)}})

    result = await _measure(learning, youtube, analytics)

    start = date(2026, 12, 8)
    assert analytics.video_queries == [
        (("live-arma",), start, date(2026, 12, 10)),
        (("live-arma",), start, date(2026, 12, 15)),
    ]
    row = load_ledger("live_performance", base_dir=learning)["live-arma:views"]["observations"][0]
    assert row["dimensions"]["format"] == "live"
    assert row["dimensions"]["published_at"] == "2026-12-09T01:30:00+00:00"
    assert row["dimensions"]["period_start"] == "2026-12-08"
    assert load_ledger("video_performance", base_dir=learning) == {}
    assert load_ledger("shorts_performance", base_dir=learning) == {}
    assert result["placar"]["formatos"]["live"]["d7"]["atual"]["mediana_views"] == 76


async def test_videos_of_the_same_day_share_one_query_and_land_in_their_format_ledger(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube(
        [
            _video("short-6d", days_ago=6, seconds=26.0),
            _video("video-6d", days_ago=6, seconds=1380.0),
        ]
    )
    analytics = FakeAnalytics({"short-6d": {2: _row(120, 31)}, "video-6d": {2: _row(42, 90)}})

    await _measure(learning, youtube, analytics)

    day = TODAY - timedelta(days=6)
    assert analytics.video_queries == [(("short-6d", "video-6d"), day, day + timedelta(days=2))]
    assert _values(learning, "shorts_performance", "short-6d:views") == [120]
    assert _values(learning, "video_performance", "video-6d:views") == [42]
    assert "video-6d:views" not in load_ledger("shorts_performance", base_dir=learning)
    assert load_ledger("live_performance", base_dir=learning) == {}


async def test_query_budget_reads_the_newest_windows_first_and_reports_the_rest(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube(
        [_video(f"short-{age}d", days_ago=age, seconds=26.0) for age in (40, 12, 6)]
    )
    rows = {
        f"short-{age}d": {2: _row(10, 2), 7: _row(20, 4), 28: _row(30, 6)} for age in (40, 12, 6)
    }
    analytics = FakeAnalytics(rows)

    result = await _measure(learning, youtube, analytics, max_queries=4)

    # Two queries go to the weeks; the other two to the most recent video windows.
    assert [(ids, (end - start).days) for ids, start, end in analytics.video_queries] == [
        (("short-6d",), 2),
        (("short-12d",), 2),
    ]
    assert result["status"] == "PARCIAL"
    assert result["falhas"] == []
    assert result["coleta"]["consultas"] == 4
    assert result["coleta"]["janelas_devidas"] == 6
    assert result["coleta"]["janelas_pendentes"] == 4
    assert any("medir o canal" in warning for warning in result["avisos"])

    result = await _measure(learning, youtube, analytics)

    assert result["status"] == "MEDIDO"
    assert result["coleta"]["janelas_gravadas"] == 4
    assert result["coleta"]["janelas_pendentes"] == 0
    assert _values(learning, "shorts_performance", "short-40d:views") == [10, 20, 30]


async def test_scoreboard_reads_weeks_medians_and_the_five_best_from_the_ledgers(tmp_path):
    learning = tmp_path / "learning"
    youtube = FakeYouTube(
        [
            _video("short-a", days_ago=12, seconds=26.0),
            _video("short-b", days_ago=14, seconds=40.0),
            _video("short-c", days_ago=16, seconds=15.0),
            _video("short-velho", days_ago=45, seconds=30.0),
            _video("video-a", days_ago=13, seconds=1380.0),
            _video("live-a", days_ago=12, seconds=6180.0),
        ],
        lives={"live-a": _published(12)},
    )
    analytics = FakeAnalytics(
        {
            "short-a": {2: _row(90, 18), 7: _row(200, 40)},
            "short-b": {2: _row(60, 12), 7: _row(100, 20)},
            "short-c": {2: _row(150, 30), 7: _row(300, 60)},
            "short-velho": {2: _row(20, 4), 7: _row(50, 10), 28: _row(70, 14)},
            "video-a": {2: _row(30, 60), 7: _row(42, 90)},
            "live-a": {2: _row(70, 1400), 7: _row(76, 1500)},
        },
        totals={
            LAST_WEEK: {
                "views": 1800,
                "estimatedMinutesWatched": 2010,
                "subscribersGained": 5,
                "subscribersLost": 1,
            },
            WEEK_BEFORE: {
                "views": 1500,
                "estimatedMinutesWatched": 1500,
                "subscribersGained": 3,
                "subscribersLost": 2,
            },
        },
    )
    result = await _measure(learning, youtube, analytics)
    assert result["status"] == "MEDIDO"
    before = _files(learning)

    board = scoreboard(learning, channel_id=CHANNEL, today=TODAY)

    assert _files(learning) == before  # pure reading
    assert board == result["placar"]
    assert board["calendario"] == "America/Los_Angeles"
    assert board["referencia"] == "2026-12-20"
    assert board["canal"] == {
        "semana": {
            "inicio": "2026-12-11",
            "fim": "2026-12-17",
            "views": 1800,
            "horas": 33.5,
            "inscritos_ganhos": 5,
            "inscritos_perdidos": 1,
            "inscritos_saldo": 4,
        },
        "semana_anterior": {
            "inicio": "2026-12-04",
            "fim": "2026-12-10",
            "views": 1500,
            "horas": 25.0,
            "inscritos_ganhos": 3,
            "inscritos_perdidos": 2,
            "inscritos_saldo": 1,
        },
    }
    # Cohorts: publication days whose window of that age is already closed.
    assert board["coortes"] == {
        "d2": {
            "atual": {"de": "2026-11-18", "ate": "2026-12-15"},
            "anterior": {"de": "2026-10-21", "ate": "2026-11-17"},
        },
        "d7": {
            "atual": {"de": "2026-11-13", "ate": "2026-12-10"},
            "anterior": {"de": "2026-10-16", "ate": "2026-11-12"},
        },
        "d28": {
            "atual": {"de": "2026-10-23", "ate": "2026-11-19"},
            "anterior": {"de": "2026-09-25", "ate": "2026-10-22"},
        },
    }
    empty = {"n": 0, "mediana_views": None, "mediana_minutos": None, "sem_dado": 0}
    assert board["formatos"]["short"] == {
        "d2": {
            "atual": {"n": 3, "mediana_views": 90, "mediana_minutos": 18, "sem_dado": 0},
            "anterior": {"n": 1, "mediana_views": 20, "mediana_minutos": 4, "sem_dado": 0},
        },
        "d7": {
            "atual": {"n": 3, "mediana_views": 200, "mediana_minutos": 40, "sem_dado": 0},
            "anterior": {"n": 1, "mediana_views": 50, "mediana_minutos": 10, "sem_dado": 0},
        },
        "d28": {
            "atual": {"n": 1, "mediana_views": 70, "mediana_minutos": 14, "sem_dado": 0},
            "anterior": empty,
        },
    }
    assert board["formatos"]["video"]["d7"] == {
        "atual": {"n": 1, "mediana_views": 42, "mediana_minutos": 90, "sem_dado": 0},
        "anterior": empty,
    }
    assert board["formatos"]["live"]["d7"]["atual"] == {
        "n": 1,
        "mediana_views": 76,
        "mediana_minutos": 1500,
        "sem_dado": 0,
    }
    assert [
        (row["video_id"], row["formato"], row["views"]) for row in board["melhores_7_dias"]
    ] == [
        ("short-c", "short", 300),
        ("short-a", "short", 200),
        ("short-b", "short", 100),
        ("live-a", "live", 76),
        ("short-velho", "short", 50),
    ]
    assert board["melhores_7_dias"][0]["titulo"] == "Título de short-c"
    assert board["faltando"] == [
        "Lives aos 28 dias: nenhum vídeo com dado.",
        "Vídeos aos 28 dias: nenhum vídeo com dado.",
    ]


def test_scoreboard_without_data_reports_none_and_what_is_missing(tmp_path):
    learning = tmp_path / "learning"

    board = scoreboard(learning, channel_id=CHANNEL, today=TODAY)

    assert board["canal"]["semana"] == {
        "inicio": "2026-12-11",
        "fim": "2026-12-17",
        "views": None,
        "horas": None,
        "inscritos_ganhos": None,
        "inscritos_perdidos": None,
        "inscritos_saldo": None,
    }
    empty = {"n": 0, "mediana_views": None, "mediana_minutos": None, "sem_dado": 0}
    for kind in ("short", "live", "video"):
        for age in ("d2", "d7", "d28"):
            assert board["formatos"][kind][age] == {"atual": empty, "anterior": empty}
    assert board["melhores_7_dias"] == []
    assert len(board["faltando"]) == 2 + 9
    assert "Canal de 2026-12-11 a 2026-12-17: sem totais do Analytics." in board["faltando"]
    assert "Shorts aos 7 dias: nenhum vídeo com dado." in board["faltando"]
    assert not learning.exists()  # reading creates nothing


def test_scoreboard_leaves_out_videos_older_than_the_lookback_and_other_sources(tmp_path):
    learning = tmp_path / "learning"

    def observation(video_id: str, days_ago: int, value: int, source: str) -> dict:
        day = TODAY - timedelta(days=days_ago)
        return {
            "value": value,
            "source": source,
            "evidence_id": f"{source}:{video_id}:d7:views",
            "observed_at": "2026-12-20T12:00:00+00:00",
            "dimensions": {
                "format": "short",
                "age_days": 7,
                "published_at": _published(days_ago),
                "period_start": day.isoformat(),
                "period_end": (day + timedelta(days=7)).isoformat(),
            },
        }

    save_ledger(
        "shorts_performance",
        {
            "recente:views": {
                "observations": [observation("recente", 12, 200, "youtube_analytics_age")]
            },
            "antigo:views": {
                "observations": [observation("antigo", 200, 99999, "youtube_analytics_age")]
            },
            # Rolling 28-day snapshots of the legacy collection are not age observations.
            "legado:views": {
                "observations": [observation("legado", 12, 88888, "youtube_analytics")]
            },
        },
        base_dir=learning,
    )

    board = scoreboard(learning, channel_id=CHANNEL, today=TODAY)

    assert [row["video_id"] for row in board["melhores_7_dias"]] == ["recente"]
    # No packaging observation for it: the title is unknown, not invented.
    assert board["melhores_7_dias"][0]["titulo"] is None
    assert board["formatos"]["short"]["d7"]["atual"]["n"] == 1
    assert board["formatos"]["short"]["d7"]["anterior"]["n"] == 0


async def test_measurement_only_reads_through_the_real_clients(tmp_path):
    """The real client classes over canned Google answers: the stand-ins above mirror them."""
    from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient
    from src.infrastructure.youtube.youtube_client import YouTubeClient

    def answer(payload: dict) -> MagicMock:
        return MagicMock(**{"execute.return_value": payload})

    def item(video_id: str, published: str, duration: str, privacy: str = "public") -> dict:
        return {
            "id": video_id,
            "snippet": {"title": f"Título de {video_id}", "publishedAt": published},
            "contentDetails": {"duration": duration},
            "status": {"privacyStatus": privacy},
        }

    with patch("src.infrastructure.youtube.youtube_client.build") as build:
        youtube = YouTubeClient(MagicMock())
    data = build.return_value
    data.channels.return_value.list.return_value = answer(
        {
            "items": [
                {
                    "id": CHANNEL,
                    "snippet": {"title": "Canal"},
                    "contentDetails": {"relatedPlaylists": {"uploads": "UU_envios"}},
                }
            ]
        }
    )
    data.playlistItems.return_value.list.return_value = answer(
        {
            "items": [
                {"contentDetails": {"videoId": video_id}}
                for video_id in ("short-10d", "live-arma", "privado")
            ]
        }
    )
    data.videos.return_value.list.return_value = answer(
        {
            "items": [
                item("short-10d", _published(10), "PT26S"),
                item("live-arma", _published(20), "PT1H43M"),
                item("privado", _published(10), "PT26S", "private"),
            ]
        }
    )
    data.liveBroadcasts.return_value.list.return_value = answer(
        {"items": [{"id": "live-arma", "snippet": {"actualStartTime": "2026-12-09T01:30:00Z"}}]}
    )

    def report(**query) -> MagicMock:
        columns = query["metrics"].split(",")
        if "dimensions" not in query:
            rows = [[1800, 2010, 5, 1]]
        else:
            columns = ["video", *columns]
            asked = query["filters"].removeprefix("video==").split(",")
            rows = [[video_id, 120, 31, 21, 61.5, 0, 3, 1, 2] for video_id in asked]
        return answer({"columnHeaders": [{"name": name} for name in columns], "rows": rows})

    with patch("src.infrastructure.youtube.youtube_analytics_client.build") as build:
        analytics = YouTubeAnalyticsClient(youtube.credentials)
    build.return_value.reports.return_value.query.side_effect = report
    learning = tmp_path / "learning"

    result = await _measure(learning, youtube, analytics)

    assert result["status"] == "MEDIDO"
    assert result["falhas"] == []
    assert result["coleta"]["videos_publicos"] == 2
    assert result["coleta"]["janelas_gravadas"] == 4
    assert result["placar"]["canal"]["semana"]["horas"] == 33.5
    assert _values(learning, "shorts_performance", "short-10d:views") == [120, 120]
    live = load_ledger("live_performance", base_dir=learning)["live-arma:views"]["observations"]
    assert [row["dimensions"]["period_start"] for row in live] == ["2026-12-08", "2026-12-08"]
    assert load_ledger("video_performance", base_dir=learning) == {}
    assert not any(
        "privado" in key for name in LEDGER_NAMES for key in load_ledger(name, base_dir=learning)
    )
    asked = data.liveBroadcasts.return_value.list.call_args.kwargs
    assert (asked["id"], asked["maxResults"]) == ("short-10d,live-arma,privado", 50)
    # Only list calls reach the Data API: nothing is inserted, updated or deleted.
    assert {name for name, _args, _kwargs in data.mock_calls if name.count(".") == 1} == {
        "channels().list",
        "playlistItems().list",
        "videos().list",
        "liveBroadcasts().list",
    }


async def test_channel_totals_ask_for_a_single_row_without_dimensions():
    from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient

    with patch("src.infrastructure.youtube.youtube_analytics_client.build") as build:
        client = YouTubeAnalyticsClient(MagicMock())
    query = build.return_value.reports.return_value.query
    query.return_value.execute.return_value = {
        "columnHeaders": [
            {"name": "views"},
            {"name": "estimatedMinutesWatched"},
            {"name": "subscribersGained"},
            {"name": "subscribersLost"},
        ],
        "rows": [[1800, 2010, 5, 1]],
    }

    totals = await client.get_channel_totals(*LAST_WEEK)

    assert totals == {
        "views": 1800,
        "estimatedMinutesWatched": 2010,
        "subscribersGained": 5,
        "subscribersLost": 1,
    }
    query.assert_called_once_with(
        ids="channel==MINE",
        startDate="2026-12-11",
        endDate="2026-12-17",
        metrics="views,estimatedMinutesWatched,subscribersGained,subscribersLost",
    )

    query.return_value.execute.return_value = {"columnHeaders": [{"name": "views"}]}
    assert await client.get_channel_totals(*WEEK_BEFORE) == {}
