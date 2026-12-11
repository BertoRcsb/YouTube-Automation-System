"""Testes do coletor de outliers por canal (spec 018, T1). Sem rede: service falso."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from src.application.services import channel_outliers as co

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
OLD = "2026-12-01T10:00:00Z"  # ~10 dias antes de NOW
YOUNG = "2026-12-10T10:00:00Z"  # ~1 dia antes de NOW


class _Request:
    def __init__(self, handler: Callable[[dict[str, Any]], dict[str, Any]], kwargs: dict[str, Any]):
        self._handler = handler
        self.kwargs = kwargs

    def execute(self) -> dict[str, Any]:
        return self._handler(self.kwargs)


class _Resource:
    def __init__(self, owner: FakeService, name: str):
        self._owner = owner
        self._name = name

    def list(self, **kwargs: Any) -> _Request:
        self._owner.calls.append((self._name, kwargs))
        handler = self._owner.handlers.get(self._name, lambda _kwargs: {"items": []})
        return _Request(handler, kwargs)


class FakeService:
    def __init__(
        self, handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] | None = None
    ):
        self.handlers = handlers or {}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def channels(self) -> _Resource:
        return _Resource(self, "channels")

    def playlistItems(self) -> _Resource:  # noqa: N802 - nome da API do Google
        return _Resource(self, "playlistItems")

    def videos(self) -> _Resource:
        return _Resource(self, "videos")

    def search(self) -> _Resource:
        return _Resource(self, "search")

    def calls_for(self, name: str) -> list[dict[str, Any]]:
        return [kwargs for resource, kwargs in self.calls if resource == name]


def _video(
    video_id: str,
    *,
    channel_id: str = "UC1",
    published_at: str = OLD,
    duration: str | None = "PT10M",
    statistics: dict[str, str] | None = None,
    live: bool = False,
    thumbnails: dict[str, Any] | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    snippet: dict[str, Any] = {
        "channelId": channel_id,
        "channelTitle": "Canal",
        "title": f"Título {video_id}",
        "publishedAt": published_at,
        "thumbnails": thumbnails
        if thumbnails is not None
        else {"default": {"url": "https://t/d.jpg"}},
    }
    if tags is not None:
        snippet["tags"] = tags
    content: dict[str, Any] = {}
    if duration is not None:
        content["duration"] = duration
    item: dict[str, Any] = {
        "id": video_id,
        "snippet": snippet,
        "statistics": statistics
        if statistics is not None
        else {"viewCount": "100", "likeCount": "5", "commentCount": "2"},
        "contentDetails": content,
    }
    if live:
        item["liveStreamingDetails"] = {"actualStartTime": "2026-12-01T20:00:00Z"}
    return item


def _record(
    video_id: str,
    *,
    views: int | None,
    channel_id: str = "UC1",
    fmt_duration: str = "PT10M",
    published_at: str = OLD,
) -> dict[str, Any]:
    return {
        "video_id": video_id,
        "channel_id": channel_id,
        "format": co._video_format(co.parse_duration(fmt_duration), None),
        "published_at": co._coerce_datetime(published_at),
        "views": views,
    }


def test_parse_duration_iso_forms() -> None:
    assert co.parse_duration("PT1H2M3S") == 3723
    assert co.parse_duration("PT45S") == 45
    assert co.parse_duration("PT3M") == 180
    assert co.parse_duration("P1DT1S") == 86401
    assert co.parse_duration("PT10M") == 600


def test_parse_duration_missing_or_invalid_is_none_not_zero() -> None:
    assert co.parse_duration(None) is None
    assert co.parse_duration("") is None
    assert co.parse_duration("PT") is None
    assert co.parse_duration("P") is None
    assert co.parse_duration("lixo") is None


def test_fetch_channels_batches_of_50_with_part() -> None:
    ids = [f"UC{i:03d}" for i in range(120)]

    def channels(kwargs: dict[str, Any]) -> dict[str, Any]:
        return {"items": [{"id": i} for i in kwargs["id"].split(",")]}

    service = FakeService({"channels": channels})
    items = asyncio.run(co.fetch_channels(service, ids))

    calls = service.calls_for("channels")
    assert [len(call["id"].split(",")) for call in calls] == [50, 50, 20]
    assert all(call["part"] == "snippet,statistics,contentDetails" for call in calls)
    assert [item["id"] for item in items] == ids


def test_fetch_recent_videos_paginates_respects_limit_and_maps_fields() -> None:
    def playlist(kwargs: dict[str, Any]) -> dict[str, Any]:
        if kwargs.get("pageToken") == "p2":
            return {
                "items": [
                    {"contentDetails": {"videoId": "v3"}},
                    {"contentDetails": {"videoId": "v4"}},
                ]
            }
        return {
            "items": [{"contentDetails": {"videoId": "v1"}}, {"contentDetails": {"videoId": "v2"}}],
            "nextPageToken": "p2",
        }

    def videos(kwargs: dict[str, Any]) -> dict[str, Any]:
        return {
            "items": [
                _video(
                    "v1",
                    duration="PT10M",
                    thumbnails={
                        "default": {"url": "https://t/d.jpg"},
                        "maxres": {"url": "https://t/max.jpg"},
                    },
                    tags=["arma", "ps5"],
                ),
                _video("v2", duration="PT2M30S"),
                _video("v3", duration="PT3M"),
            ]
        }

    service = FakeService({"playlistItems": playlist, "videos": videos})
    records = asyncio.run(co.fetch_recent_videos(service, "UUabc", limit=3))

    playlist_calls = service.calls_for("playlistItems")
    assert playlist_calls[0]["playlistId"] == "UUabc"
    assert playlist_calls[0]["maxResults"] == 3
    assert playlist_calls[1]["pageToken"] == "p2"
    assert playlist_calls[1]["maxResults"] == 1

    video_calls = service.calls_for("videos")
    assert len(video_calls) == 1
    assert video_calls[0]["part"] == "snippet,statistics,contentDetails,liveStreamingDetails"
    assert video_calls[0]["id"] == "v1,v2,v3"

    assert [record["video_id"] for record in records] == ["v1", "v2", "v3"]
    first = records[0]
    assert first["thumbnail_url"] == "https://t/max.jpg"
    assert first["tags"] == ["arma", "ps5"]
    assert first["published_at"] == datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    assert first["published_at"].tzinfo is not None
    assert first["channel_id"] == "UC1"
    assert first["views"] == 100
    assert first["duration_seconds"] == 600


def test_video_format_live_short_long_with_boundary() -> None:
    def videos(_kwargs: dict[str, Any]) -> dict[str, Any]:
        return {
            "items": [
                _video("live", duration="PT3H", live=True),
                _video("short", duration="PT2M30S"),
                _video("boundary", duration="PT3M"),
                _video("long", duration="PT10M"),
            ]
        }

    def playlist(_kwargs: dict[str, Any]) -> dict[str, Any]:
        return {
            "items": [
                {"contentDetails": {"videoId": v}} for v in ("live", "short", "boundary", "long")
            ]
        }

    service = FakeService({"playlistItems": playlist, "videos": videos})
    records = {r["video_id"]: r for r in asyncio.run(co.fetch_recent_videos(service, "UU1"))}
    assert records["live"]["format"] == "live"
    assert records["short"]["format"] == "short"
    assert records["boundary"]["format"] == "short"
    assert records["long"]["format"] == "long"


def test_missing_statistics_stay_none_not_zero() -> None:
    def videos(_kwargs: dict[str, Any]) -> dict[str, Any]:
        return {"items": [_video("v1", statistics={}, thumbnails={})]}

    def playlist(_kwargs: dict[str, Any]) -> dict[str, Any]:
        return {"items": [{"contentDetails": {"videoId": "v1"}}]}

    service = FakeService({"playlistItems": playlist, "videos": videos})
    record = asyncio.run(co.fetch_recent_videos(service, "UU1"))[0]
    assert record["views"] is None
    assert record["likes"] is None
    assert record["comments"] is None
    assert record["thumbnail_url"] is None
    assert record["tags"] is None


def test_outlier_scores_flags_video_twice_the_channel_median() -> None:
    videos = [_record(f"v{i}", views=views) for i, views in enumerate([100, 100, 100, 100, 500])]
    scored = co.outlier_scores(videos, NOW)
    by_id = {v["video_id"]: v for v in scored}
    assert by_id["v4"]["channel_median"] == 100
    assert by_id["v4"]["ratio"] == 5
    assert by_id["v4"]["outlier"] is True
    assert by_id["v0"]["ratio"] == 1
    assert by_id["v0"]["outlier"] is False
    assert by_id["v0"]["age_days"] == 10


def test_outlier_scores_ratio_none_when_sample_under_five() -> None:
    videos = [_record(f"v{i}", views=views) for i, views in enumerate([100, 100, 900])]
    scored = co.outlier_scores(videos, NOW)
    assert all(v["ratio"] is None for v in scored)
    assert all(v["outlier"] is False for v in scored)


def test_outlier_scores_ratio_none_when_median_zero() -> None:
    videos = [_record(f"v{i}", views=views) for i, views in enumerate([0, 0, 0, 0, 50])]
    scored = co.outlier_scores(videos, NOW)
    assert all(v["ratio"] is None for v in scored)
    assert all(v["outlier"] is False for v in scored)


def test_outlier_scores_young_videos_excluded_from_median() -> None:
    videos = [_record(f"v{i}", views=100, published_at=OLD) for i in range(5)]
    videos.append(_record("young", views=10_000, published_at=YOUNG))
    scored = co.outlier_scores(videos, NOW)
    by_id = {v["video_id"]: v for v in scored}
    assert by_id["young"]["age_days"] == 1
    assert by_id["young"]["ratio"] is None
    assert by_id["young"]["outlier"] is False
    assert by_id["v0"]["channel_median"] == 100
    assert by_id["v0"]["ratio"] == 1


def test_outlier_scores_exactly_three_days_is_eligible() -> None:
    three_days_ago = (NOW - timedelta(days=3)).isoformat()
    videos = [_record(f"v{i}", views=100, published_at=three_days_ago) for i in range(5)]
    scored = co.outlier_scores(videos, NOW)
    assert all(v["age_days"] == 3 for v in scored)
    assert all(v["ratio"] == 1 for v in scored)


def test_outlier_scores_missing_views_out_of_median() -> None:
    videos = [_record(f"v{i}", views=100) for i in range(5)]
    videos.append(_record("nodata", views=None))
    scored = co.outlier_scores(videos, NOW)
    by_id = {v["video_id"]: v for v in scored}
    assert by_id["nodata"]["ratio"] is None
    assert by_id["nodata"]["outlier"] is False
    assert by_id["v0"]["channel_median"] == 100


def test_outlier_scores_groups_by_channel_and_format() -> None:
    long_videos = [_record(f"l{i}", views=100) for i in range(5)]
    short_videos = [_record(f"s{i}", views=10_000, fmt_duration="PT30S") for i in range(5)]
    other_channel = [_record(f"o{i}", views=1000, channel_id="UC2") for i in range(5)]
    scored = co.outlier_scores(long_videos + short_videos + other_channel, NOW)
    by_id = {v["video_id"]: v for v in scored}
    assert by_id["l0"]["channel_median"] == 100
    assert by_id["s0"]["channel_median"] == 10_000
    assert by_id["o0"]["channel_median"] == 1000
    assert by_id["l0"]["outlier"] is False


def test_outlier_scores_does_not_mutate_input() -> None:
    videos = [_record(f"v{i}", views=100) for i in range(5)]
    snapshot = [dict(v) for v in videos]
    co.outlier_scores(videos, NOW)
    assert videos == snapshot


def test_discover_channels_unique_in_order_with_optional_params() -> None:
    def search(_kwargs: dict[str, Any]) -> dict[str, Any]:
        return {
            "items": [
                {"snippet": {"channelId": "UCa"}},
                {"snippet": {"channelId": "UCb"}},
                {"snippet": {"channelId": "UCa"}},
            ]
        }

    service = FakeService({"search": search})
    queries = [
        {"q": "arma reforger", "regionCode": "BR", "relevanceLanguage": "pt"},
        {"q": "gran turismo 7"},
    ]
    result = asyncio.run(co.discover_channels(service, queries))
    assert result == ["UCa", "UCb"]

    calls = service.calls_for("search")
    assert len(calls) == 2
    assert calls[0]["type"] == "video"
    assert calls[0]["order"] == "viewCount"
    assert calls[0]["maxResults"] == 50
    assert calls[0]["regionCode"] == "BR"
    assert calls[0]["relevanceLanguage"] == "pt"
    assert "regionCode" not in calls[1]
    assert "relevanceLanguage" not in calls[1]
