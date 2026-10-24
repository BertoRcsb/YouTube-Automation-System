"""Tests for YouTubeAnalyticsEvidenceProvider (Phase 7)."""

from __future__ import annotations

import pytest

from src.domain.entities.evidence import EvidenceSource, EvidenceStatus
from src.infrastructure.trends.youtube_analytics_provider import (
    YouTubeAnalyticsEvidenceProvider,
)

pytestmark = pytest.mark.unit


class _FakeResp:
    def __init__(self, status: int):
        self.status = status


class _FakeHttpError(Exception):
    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.resp = _FakeResp(status)


class _FakeAnalyticsClient:
    def __init__(
        self,
        search_terms=None,
        traffic_sources=None,
        device_types=None,
        recent_videos=None,
        fail_method: str | None = None,
        fail_exc: Exception | None = None,
    ):
        self._search_terms = search_terms or []
        self._traffic_sources = traffic_sources or []
        self._device_types = device_types or []
        self._recent_videos = recent_videos or []
        self._fail_method = fail_method
        self._fail_exc = fail_exc

    async def get_search_terms(self, start, end, *, max_results=25):
        if self._fail_method == "get_search_terms":
            raise self._fail_exc
        return self._search_terms

    async def get_channel_traffic_sources(self, start, end):
        if self._fail_method == "get_channel_traffic_sources":
            raise self._fail_exc
        return self._traffic_sources

    async def get_device_types(self, start, end):
        if self._fail_method == "get_device_types":
            raise self._fail_exc
        return self._device_types

    async def get_recent_video_performance(self, video_ids, start, end):
        if self._fail_method == "get_recent_video_performance":
            raise self._fail_exc
        return self._recent_videos


@pytest.mark.asyncio
async def test_happy_path_all_available():
    client = _FakeAnalyticsClient(
        search_terms=[{"insightTrafficSourceDetail": "foo", "views": 10}],
        traffic_sources=[{"insightTrafficSourceType": "YT_SEARCH", "views": 10, "estimatedMinutesWatched": 5}],
        device_types=[{"deviceType": "MOBILE", "views": 10}],
        recent_videos=[{"video": "vid1", "views": 100, "estimatedMinutesWatched": 50}],
    )
    provider = YouTubeAnalyticsEvidenceProvider(client)
    record = await provider.collect("vid1")

    assert record.status == EvidenceStatus.AVAILABLE
    assert record.source == EvidenceSource.YOUTUBE_ANALYTICS
    assert record.provider == "YouTubeAnalyticsEvidenceProvider"
    for key in ("search_terms", "traffic_sources", "device_types", "recent_videos", "window_days"):
        assert key in record.payload
    assert record.payload["recent_videos"][0]["video_id"] == "vid1"


@pytest.mark.asyncio
async def test_all_empty_returns_empty_status():
    client = _FakeAnalyticsClient()
    provider = YouTubeAnalyticsEvidenceProvider(client)
    record = await provider.collect("vid1")

    assert record.status == EvidenceStatus.EMPTY
    assert record.payload["search_terms"] == []
    assert record.payload["recent_videos"] == []


@pytest.mark.asyncio
async def test_scope_error_returns_unavailable():
    client = _FakeAnalyticsClient(
        fail_method="get_search_terms", fail_exc=_FakeHttpError(403)
    )
    provider = YouTubeAnalyticsEvidenceProvider(client)
    record = await provider.collect("vid1")

    assert record.status == EvidenceStatus.UNAVAILABLE
    assert record.reason == "ANALYTICS_SCOPE_MISSING"


@pytest.mark.asyncio
async def test_scope_error_401_also_detected():
    client = _FakeAnalyticsClient(
        fail_method="get_device_types", fail_exc=_FakeHttpError(401)
    )
    provider = YouTubeAnalyticsEvidenceProvider(client)
    record = await provider.collect("vid1")

    assert record.status == EvidenceStatus.UNAVAILABLE
    assert record.reason == "ANALYTICS_SCOPE_MISSING"


@pytest.mark.asyncio
async def test_unrelated_error_in_one_call_does_not_abort():
    client = _FakeAnalyticsClient(
        search_terms=[{"insightTrafficSourceDetail": "foo", "views": 10}],
        recent_videos=[{"video": "vid1", "views": 100}],
        fail_method="get_device_types",
        fail_exc=RuntimeError("unexpected boom"),
    )
    provider = YouTubeAnalyticsEvidenceProvider(client)
    record = await provider.collect("vid1")

    assert record.status == EvidenceStatus.AVAILABLE
    assert record.payload["search_terms"] != []
    assert record.payload["recent_videos"] != []
    assert record.payload["device_types"] == []
