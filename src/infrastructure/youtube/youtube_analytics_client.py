"""YouTube Analytics API v2 client for metrics, traffic sources, and retention."""

from __future__ import annotations

from datetime import date, timedelta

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

    async def get_video_metrics(self, video_ids: list[str], start: date, end: date) -> list[dict]:
        """
        Fetch video metrics (views, watch time, retention, engagement).

        ``impressions``/``impressionsClickThroughRate`` are not valid identifiers
        for this report (the API answers ``400 Unknown identifier``), so they are
        not requested here and stay absent instead of being reported as zero.

        Args:
            video_ids: List of video IDs to fetch metrics for
            start: Start date (inclusive)
            end: End date (inclusive)

        Returns:
            List of dicts mapping column names to values for each video

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                dimensions="video",
                filters="video==" + ",".join(video_ids),
                metrics=(
                    "views,estimatedMinutesWatched,averageViewDuration,"
                    "averageViewPercentage,subscribersGained,likes,comments,shares"
                ),
            )
            .execute()
        )

        # Map column headers to row values
        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result = []
        for row in rows:
            row_dict = dict(zip(column_headers, row, strict=False))
            result.append(row_dict)

        return result

    async def get_short_social_metrics(self, video_id: str, start: date, end: date) -> dict:
        """Return early retention and sharing evidence for a confirmed Short."""
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                dimensions="video",
                filters=f"video=={video_id};creatorContentType==shorts",
                metrics="views,engagedViews,averageViewDuration,averageViewPercentage,shares",
            )
            .execute()
        )
        rows = response.get("rows") or []
        if not rows:
            return {}
        return dict(
            zip((column["name"] for column in response["columnHeaders"]), rows[0], strict=True)
        )

    async def get_top_shorts(self, start: date, end: date, *, max_results: int = 50) -> list[dict]:
        """Rank the channel's own Shorts by views in the period (best first).

        Uses the official ``creatorContentType==shorts`` classification, not a duration
        guess. The API caps ``maxResults`` at 200 for this dimension.
        """
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                dimensions="video",
                filters="creatorContentType==shorts",
                metrics="views,averageViewDuration,averageViewPercentage",
                sort="-views",
                maxResults=max(1, min(int(max_results), 200)),
            )
            .execute()
        )
        headers = [column["name"] for column in response.get("columnHeaders", [])]
        return [dict(zip(headers, row, strict=True)) for row in response.get("rows") or []]

    async def get_channel_totals(self, start: date, end: date) -> dict:
        """
        Fetch channel-wide totals for a period: views, minutes and subscribers gained/lost.

        No dimension is requested, so the API answers with a single row.

        Args:
            start: Start date (inclusive)
            end: End date (inclusive)

        Returns:
            Dict mapping column names to values; empty when the API returns no row

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                metrics="views,estimatedMinutesWatched,subscribersGained,subscribersLost",
            )
            .execute()
        )
        rows = response.get("rows") or []
        if not rows:
            return {}
        return dict(
            zip((column["name"] for column in response["columnHeaders"]), rows[0], strict=True)
        )

    async def get_search_terms(
        self, start: date, end: date, *, max_results: int = 25
    ) -> list[dict]:
        """
        Fetch top search terms (channel-wide) that drove YouTube search traffic.

        Args:
            start: Start date (inclusive)
            end: End date (inclusive)
            max_results: Max number of rows to return

        Returns:
            List of dicts mapping column names to values

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                dimensions="insightTrafficSourceDetail",
                filters="insightTrafficSourceType==YT_SEARCH",
                metrics="views",
                sort="-views",
                maxResults=max_results,
            )
            .execute()
        )

        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result = []
        for row in rows:
            row_dict = dict(zip(column_headers, row, strict=False))
            result.append(row_dict)

        return result

    async def get_channel_traffic_sources(self, start: date, end: date) -> list[dict]:
        """
        Fetch channel-wide traffic source breakdown (not scoped to a single video).

        Args:
            start: Start date (inclusive)
            end: End date (inclusive)

        Returns:
            List of dicts mapping column names to values

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                dimensions="insightTrafficSourceType",
                metrics="views,estimatedMinutesWatched",
                sort="-views",
            )
            .execute()
        )

        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result = []
        for row in rows:
            row_dict = dict(zip(column_headers, row, strict=False))
            result.append(row_dict)

        return result

    async def get_device_types(self, start: date, end: date) -> list[dict]:
        """
        Fetch channel-wide device type breakdown.

        Args:
            start: Start date (inclusive)
            end: End date (inclusive)

        Returns:
            List of dicts mapping column names to values

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                dimensions="deviceType",
                metrics="views",
                sort="-views",
            )
            .execute()
        )

        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result = []
        for row in rows:
            row_dict = dict(zip(column_headers, row, strict=False))
            result.append(row_dict)

        return result

    async def get_recent_video_performance(
        self, video_ids: list[str], start: date, end: date
    ) -> list[dict]:
        """
        Named entry point for fetching recent per-video performance, used by evidence
        providers. Thin wrapper around get_video_metrics (same underlying query).

        Args:
            video_ids: List of video IDs
            start: Start date (inclusive)
            end: End date (inclusive)

        Returns:
            List of dicts mapping column names to values for each video

        Raises:
            Exception: If API call fails (exceptions propagate)
        """
        return await self.get_video_metrics(video_ids, start, end)

    async def get_traffic_sources(self, video_id: str, start: date, end: date) -> dict:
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
        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                dimensions="insightTrafficSourceType",
                filters="video==" + video_id,
                metrics="views",
            )
            .execute()
        )

        # Map column headers to row values
        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result_rows = []
        for row in rows:
            row_dict = dict(zip(column_headers, row, strict=False))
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

        response = (
            self._service.reports()
            .query(
                ids="channel==MINE",
                startDate=start_date.isoformat(),
                endDate=end_date.isoformat(),
                dimensions="elapsedVideoTimeRatio",
                filters="video==" + video_id,
                metrics="audienceWatchRatio",
            )
            .execute()
        )

        # Map column headers to row values
        column_headers = [col["name"] for col in response.get("columnHeaders", [])]
        rows = response.get("rows", [])

        result = []
        for row in rows:
            row_dict = dict(zip(column_headers, row, strict=False))
            result.append(row_dict)

        return result
