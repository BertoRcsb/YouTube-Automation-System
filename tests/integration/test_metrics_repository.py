"""PostgreSQL integration tests for MetricsRepositoryImpl."""

from datetime import UTC, date, datetime

import pytest

from src.infrastructure.persistence.repositories.metrics_repository_impl import (
    MetricsRepositoryImpl,
)


@pytest.mark.integration
@pytest.mark.asyncio
class TestMetricsRepository:
    """Test suite for MetricsRepositoryImpl."""

    async def test_save_snapshots_returns_count(self, db_session):
        """Test saving snapshots returns the count of inserted records."""
        repo = MetricsRepositoryImpl(db_session)

        snapshots = [
            {
                "video_id": "vid_001",
                "collected_at": datetime(2026, 9, 1, 12, 0, 0, tzinfo=UTC),
                "period_start": date(2026, 9, 1),
                "period_end": date(2026, 9, 1),
                "views": 100,
                "impressions": 200,
                "ctr": 0.50,
                "avg_view_duration_s": 120.5,
                "avg_view_pct": 75.0,
                "watch_time_min": 200.0,
                "subs_gained": 5,
                "traffic_sources": {"organic": 80, "suggested": 20},
            },
            {
                "video_id": "vid_001",
                "collected_at": datetime(2026, 9, 2, 12, 0, 0, tzinfo=UTC),
                "period_start": date(2026, 9, 2),
                "period_end": date(2026, 9, 2),
                "views": 150,
                "impressions": 300,
                "ctr": 0.50,
                "avg_view_duration_s": 125.0,
                "avg_view_pct": 76.0,
                "watch_time_min": 250.0,
                "subs_gained": 8,
            },
        ]

        count = await repo.save_snapshots(snapshots)
        assert count == 2

    async def test_latest_per_video_returns_most_recent(self, db_session):
        """Test latest_per_video returns the most recent snapshot per video."""
        repo = MetricsRepositoryImpl(db_session)

        snapshots = [
            {
                "video_id": "vid_001",
                "collected_at": datetime(2026, 9, 1, 12, 0, 0, tzinfo=UTC),
                "period_start": date(2026, 9, 1),
                "period_end": date(2026, 9, 1),
                "views": 100,
                "impressions": 200,
                "ctr": 0.50,
                "avg_view_duration_s": 120.5,
                "avg_view_pct": 75.0,
                "watch_time_min": 200.0,
                "subs_gained": 5,
            },
            {
                "video_id": "vid_001",
                "collected_at": datetime(2026, 9, 2, 12, 0, 0, tzinfo=UTC),
                "period_start": date(2026, 9, 2),
                "period_end": date(2026, 9, 2),
                "views": 150,
                "impressions": 300,
                "ctr": 0.50,
                "avg_view_duration_s": 125.0,
                "avg_view_pct": 76.0,
                "watch_time_min": 250.0,
                "subs_gained": 8,
            },
        ]

        await repo.save_snapshots(snapshots)

        latest = await repo.latest_per_video("channel_001")
        assert "vid_001" in latest
        assert latest["vid_001"]["views"] == 150
        assert latest["vid_001"]["collected_at"] == datetime(2026, 9, 2, 12, 0, 0, tzinfo=UTC)

    async def test_history_returns_ordered_snapshots(self, db_session):
        """Test history returns all snapshots for a video ordered by collected_at ascending."""
        repo = MetricsRepositoryImpl(db_session)

        snapshots = [
            {
                "video_id": "vid_001",
                "collected_at": datetime(2026, 9, 2, 12, 0, 0, tzinfo=UTC),
                "period_start": date(2026, 9, 2),
                "period_end": date(2026, 9, 2),
                "views": 150,
                "impressions": 300,
                "ctr": 0.50,
                "avg_view_duration_s": 125.0,
                "avg_view_pct": 76.0,
                "watch_time_min": 250.0,
                "subs_gained": 8,
            },
            {
                "video_id": "vid_001",
                "collected_at": datetime(2026, 9, 1, 12, 0, 0, tzinfo=UTC),
                "period_start": date(2026, 9, 1),
                "period_end": date(2026, 9, 1),
                "views": 100,
                "impressions": 200,
                "ctr": 0.50,
                "avg_view_duration_s": 120.5,
                "avg_view_pct": 75.0,
                "watch_time_min": 200.0,
                "subs_gained": 5,
            },
        ]

        await repo.save_snapshots(snapshots)

        history = await repo.history("vid_001")
        assert len(history) == 2
        assert history[0]["collected_at"] == datetime(2026, 9, 1, 12, 0, 0, tzinfo=UTC)
        assert history[1]["collected_at"] == datetime(2026, 9, 2, 12, 0, 0, tzinfo=UTC)
        assert history[0]["views"] == 100
        assert history[1]["views"] == 150
