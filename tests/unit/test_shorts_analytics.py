"""Regression for the official Shorts filter used in per-video Analytics."""

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient


@pytest.mark.asyncio
async def test_short_social_metrics_uses_official_lowercase_filter():
    with patch("src.infrastructure.youtube.youtube_analytics_client.build") as build:
        service = MagicMock()
        build.return_value = service
        query = service.reports.return_value.query
        columns = [
            "video",
            "views",
            "engagedViews",
            "averageViewDuration",
            "averageViewPercentage",
            "shares",
        ]
        query.return_value.execute.return_value = {
            "columnHeaders": [{"name": column} for column in columns],
            "rows": [["short123456", 100, 50, 15, 75, 0]],
        }
        client = YouTubeAnalyticsClient(MagicMock())
        metrics = await client.get_short_social_metrics(
            "short123456", date(2026, 12, 1), date(2026, 12, 8)
        )
        assert query.call_args.kwargs == {
            "ids": "channel==MINE",
            "startDate": "2026-12-01",
            "endDate": "2026-12-08",
            "dimensions": "video",
            "filters": "video==short123456;creatorContentType==shorts",
            "metrics": ",".join(columns[1:]),
        }
        assert metrics == dict(zip(columns, ["short123456", 100, 50, 15, 75, 0], strict=True))
        query.return_value.execute.return_value = {"rows": []}
        assert (
            await client.get_short_social_metrics(
                "short123456", date(2026, 12, 1), date(2026, 12, 8)
            )
            == {}
        )
