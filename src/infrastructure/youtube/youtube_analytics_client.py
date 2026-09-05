"""YouTube Analytics API v2 client for metrics, traffic sources, and retention."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import structlog
from googleapiclient.discovery import build

from src.application.ports.analytics_port import AnalyticsPort

logger = structlog.get_logger(__name__)


class YouTubeAnalyticsClient(AnalyticsPort):
    """YouTube Analytics API v2 client."""

    def __init__(self, credentials):
        """
        Initialize YouTube Analytics client.

        Args:
            credentials: Google OAuth 2.0 credentials with analytics scope
        """
        self.credentials = credentials
        self._service = build("youtubeAnalytics", "v2", credentials=credentials)

    async def get_video_metrics(
        self, video_ids: list[str], start: date, end: date
    ) -> list[dict]:
        """
        Fetch video metrics (views, watch time, engagement, impressions, CTR).

        Args:
            video_ids: List of video IDs to fetch metrics for
            start: Start date (inclusive)
            end: End date (inclusive)

        Returns:
            List of dicts mapping column names to values for each video

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        response = self._service.reports().query(
            ids="channel==MINE",
            startDate=start.isoformat(),
            endDate=end.isoformat(),
            dimensions="video",
            filters="video==" + ",".join(video_ids),
            metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,impressions,impressionsClickThroughRate,subscribersGained",
        ).execute()

        # Map column headers to row values
        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result = []
        for row in rows:
            row_dict = dict(zip(column_headers, row))
            result.append(row_dict)

        return result

    async def get_traffic_sources(
        self, video_id: str, start: date, end: date
    ) -> dict:
        """
        Fetch traffic sources for a video.

        Args:
            video_id: The video ID
            start: Start date (inclusive)
            end: End date (inclusive)

        Returns:
            Dict with video_id and rows (list of dicts mapping column names to values)

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        response = self._service.reports().query(
            ids="channel==MINE",
            startDate=start.isoformat(),
            endDate=end.isoformat(),
            dimensions="insightTrafficSourceType",
            filters="video==" + video_id,
            metrics="views",
        ).execute()

        # Map column headers to row values
        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result_rows = []
        for row in rows:
            row_dict = dict(zip(column_headers, row))
            result_rows.append(row_dict)

        return {"video_id": video_id, "rows": result_rows}

    async def get_retention(self, video_id: str) -> list[dict]:
        """
        Fetch audience retention curve for a video.

        Args:
            video_id: The video ID

        Returns:
            List of dicts mapping column names to values

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        # Use a 90-day window ending today
        end_date = date.today()
        start_date = end_date - timedelta(days=90)

        response = self._service.reports().query(
            ids="channel==MINE",
            startDate=start_date.isoformat(),
            endDate=end_date.isoformat(),
            dimensions="elapsedVideoTimeRatio",
            filters="video==" + video_id,
            metrics="audienceWatchRatio",
        ).execute()

        # Map column headers to row values
        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result = []
        for row in rows:
            row_dict = dict(zip(column_headers, row))
            result.append(row_dict)

        return result
