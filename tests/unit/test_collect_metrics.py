"""Unit tests for CollectMetricsUseCase with fake implementations."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest

from src.application.use_cases.analytics.collect_analytics import CollectMetricsUseCase
from src.domain.entities.video import Video
from src.domain.value_objects.title import Title
from src.infrastructure.persistence.repositories.metrics_repository_impl import MetricsRepositoryImpl

if TYPE_CHECKING:
    from collections.abc import Awaitable


# Fake implementations
class FakeAnalyticsPort:
    """Fake analytics implementation."""

    def __init__(self, fail_on_batch: int | None = None):
        self.fail_on_batch = fail_on_batch
        self.call_count = 0

    async def get_video_metrics(
        self, video_ids: list[str], start: date, end: date
    ) -> list[dict]:
        """Return fixed test data or raise exception."""
        if self.fail_on_batch is not None and self.call_count == self.fail_on_batch:
            self.call_count += 1
            raise Exception("Simulated API failure")

        self.call_count += 1

        # Return mock metrics for each video_id
        result = []
        for vid in video_ids:
            result.append(
                {
                    "video": vid,
                    "views": 100 + len(vid),
                    "impressions": 200 + len(vid),
                    "impressionsClickThroughRate": 0.05,
                    "averageViewDuration": 120.5,
                    "averageViewPercentage": 45.0,
                    "estimatedMinutesWatched": 5000.0,
                    "subscribersGained": 10,
                }
            )
        return result

    async def get_traffic_sources(self, video_id: str, start: date, end: date) -> dict:
        """Stub traffic sources."""
        return {"video_id": video_id, "rows": []}

    async def get_retention(self, video_id: str) -> list[dict]:
        """Stub retention."""
        return []


class FakeMetricsRepository:
    """Fake metrics repository implementation."""

    def __init__(self):
        self.snapshots = []

    async def save_snapshots(self, snapshots: list[dict]) -> int:
        """Store snapshots in memory."""
        self.snapshots.extend(snapshots)
        return len(snapshots)

    async def latest_per_video(self, channel_id: str) -> dict[str, dict]:
        """Return latest per video."""
        result = {}
        for snap in self.snapshots:
            vid = snap["video_id"]
            result[vid] = snap  # Just get the last one for simplicity
        return result

    async def history(self, video_id: str) -> list[dict]:
        """Return history for a video."""
        return [s for s in self.snapshots if s["video_id"] == video_id]


class FakeVideoRepository:
    """Fake video repository implementation."""

    def __init__(self, videos: list[Video] | None = None):
        self.videos = videos or []

    async def save(self, video: Video) -> None:
        """Stub save."""
        pass

    async def bulk_upsert(self, videos: list[Video]) -> None:
        """Stub bulk upsert."""
        pass

    async def find_by_id(self, video_id: UUID) -> Video | None:
        """Stub find by id."""
        return None

    async def find_by_youtube_id(self, youtube_video_id: str) -> Video | None:
        """Stub find by youtube id."""
        return None

    async def find_by_channel(self, channel_id: UUID) -> list[Video]:
        """Return stored videos."""
        return self.videos

    async def delete(self, video_id: UUID) -> None:
        """Stub delete."""
        pass


# Tests
class TestCollectMetricsUseCase:
    """Tests for CollectMetricsUseCase."""

    @pytest.mark.asyncio
    async def test_processes_single_batch_correctly(self, tmp_path: Path):
        """Test that a single batch is processed and counts are correct."""
        # Setup
        analytics = FakeAnalyticsPort()
        metrics_repo = FakeMetricsRepository()
        video_repo = FakeVideoRepository(
            videos=[
                Video(
                    channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                    youtube_video_id="vid1",
                    title=Title("Video 1"),
                ),
                Video(
                    channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                    youtube_video_id="vid2",
                    title=Title("Video 2"),
                ),
            ]
        )

        use_case = CollectMetricsUseCase(analytics, metrics_repo, video_repo)
        channel_id = UUID("11111111-1111-1111-1111-111111111111")

        # Execute
        result = await use_case.execute(
            channel_id=channel_id,
            days=28,
            video_ids=None,
            throttle_qps=1.0,
            storage_path=str(tmp_path),
        )

        # Assert
        assert result["videos"] == 2
        assert result["snapshots"] == 2
        assert len(result["failures"]) == 0
        assert len(metrics_repo.snapshots) == 2
        assert len(result["snapshots_detail"]) == 2
        assert result["snapshots_detail"][0]["ctr"] == 0.05

    def test_build_snapshot_preserves_unavailable_metrics_as_none(self):
        snapshot = CollectMetricsUseCase._build_snapshot(
            {"video": "vid1", "views": 12}, date(2026, 1, 1), date(2026, 1, 2)
        )

        assert snapshot["views"] == 12
        assert snapshot["ctr"] is None
        assert snapshot["avg_view_pct"] is None
        assert snapshot["watch_time_min"] is None

    @pytest.mark.asyncio
    async def test_repository_skips_rows_with_unavailable_non_nullable_columns(self):
        class CaptureSession:
            def __init__(self):
                self.added = []

            def add(self, model):
                self.added.append(model)

            async def flush(self):
                return None

        session = CaptureSession()
        repo = MetricsRepositoryImpl(session)
        complete = {
            "video_id": "observed",
            "views": 5,
            "impressions": 20,
            "ctr": 0.25,
            "avg_view_duration_s": 10,
            "avg_view_pct": 50,
            "watch_time_min": 1,
            "subs_gained": 0,
        }

        inserted = await repo.save_snapshots([complete, {**complete, "ctr": None}])

        assert inserted == 1
        assert len(session.added) == 1
        assert session.added[0].video_id == "observed"

    @pytest.mark.asyncio
    async def test_writes_jsonl_with_correct_content(self, tmp_path: Path):
        """Test that snapshots are written to JSONL with correct content."""
        # Setup
        analytics = FakeAnalyticsPort()
        metrics_repo = FakeMetricsRepository()
        video_repo = FakeVideoRepository(
            videos=[
                Video(
                    channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                    youtube_video_id="test_vid",
                    title=Title("Test Video"),
                ),
            ]
        )

        use_case = CollectMetricsUseCase(analytics, metrics_repo, video_repo)
        channel_id = UUID("11111111-1111-1111-1111-111111111111")

        # Execute
        storage_path = str(tmp_path)
        result = await use_case.execute(
            channel_id=channel_id,
            days=28,
            video_ids=None,
            throttle_qps=1.0,
            storage_path=storage_path,
        )

        # Assert
        jsonl_file = tmp_path / "analytics" / "test_vid" / "snapshots.jsonl"
        assert jsonl_file.exists()

        # Read and validate JSONL content
        with jsonl_file.open("r") as f:
            line = f.readline().strip()
            data = json.loads(line)

        assert data["video_id"] == "test_vid"
        assert data["views"] > 0
        assert data["impressions"] > 0
        assert "collected_at" in data
        assert data["period_start"]
        assert data["period_end"]

    @pytest.mark.asyncio
    async def test_default_storage_follows_storage_path_env(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        """Test that execute() without storage_path writes under STORAGE_PATH."""
        # Setup
        env_storage = tmp_path / "env"
        # A regression to the literal "./storage" default lands in tmp_path, never in the repo
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("STORAGE_PATH", str(env_storage))
        analytics = FakeAnalyticsPort()
        metrics_repo = FakeMetricsRepository()
        video_repo = FakeVideoRepository(
            videos=[
                Video(
                    channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                    youtube_video_id="env_vid",
                    title=Title("Env Video"),
                ),
            ]
        )

        use_case = CollectMetricsUseCase(analytics, metrics_repo, video_repo)
        channel_id = UUID("11111111-1111-1111-1111-111111111111")

        # Execute
        result = await use_case.execute(
            channel_id=channel_id, days=28, video_ids=None, throttle_qps=1.0
        )

        # Assert
        assert result["snapshots"] == 1
        assert (env_storage / "analytics" / "env_vid" / "snapshots.jsonl").is_file()
        ledger_file = env_storage / "learning" / "video_performance.json"
        assert ledger_file.is_file()
        assert "env_vid:views" in json.loads(ledger_file.read_text(encoding="utf-8"))
        assert not (tmp_path / "storage").exists()

    @pytest.mark.asyncio
    async def test_throttle_sleep_between_batches(self, tmp_path: Path):
        """Test that asyncio.sleep is called between batches."""
        # Setup
        analytics = FakeAnalyticsPort()
        metrics_repo = FakeMetricsRepository()

        # Create 60 videos to force multiple batches (batch size is 50)
        videos = [
            Video(
                channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i}"),
            )
            for i in range(60)
        ]
        video_repo = FakeVideoRepository(videos=videos)

        use_case = CollectMetricsUseCase(analytics, metrics_repo, video_repo)
        channel_id = UUID("11111111-1111-1111-1111-111111111111")

        # Execute with mocked sleep
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            result = await use_case.execute(
                channel_id=channel_id,
                days=28,
                video_ids=None,
                throttle_qps=1.0,
                storage_path=str(tmp_path),
            )

        # Assert
        # Should be called once between the two batches
        assert mock_sleep.call_count == 1
        mock_sleep.assert_called_with(1.0)

    @pytest.mark.asyncio
    async def test_multiple_batches(self, tmp_path: Path):
        """Test that multiple batches are processed correctly."""
        # Setup - create 120 videos to force 3 batches
        videos = [
            Video(
                channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i}"),
            )
            for i in range(120)
        ]
        video_repo = FakeVideoRepository(videos=videos)
        analytics = FakeAnalyticsPort()
        metrics_repo = FakeMetricsRepository()

        use_case = CollectMetricsUseCase(analytics, metrics_repo, video_repo)
        channel_id = UUID("11111111-1111-1111-1111-111111111111")

        # Execute
        result = await use_case.execute(
            channel_id=channel_id,
            days=28,
            video_ids=None,
            throttle_qps=1.0,
            storage_path=str(tmp_path),
        )

        # Assert
        assert result["videos"] == 120
        assert result["snapshots"] == 120
        # Should have called analytics 3 times (3 batches of 50 each)
        assert analytics.call_count == 3

    @pytest.mark.asyncio
    async def test_batch_failure_does_not_stop_processing(self, tmp_path: Path):
        """Test that a failure in one batch doesn't prevent other batches from processing."""
        # Setup - fail on first batch (batch index 0)
        videos = [
            Video(
                channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                youtube_video_id=f"vid_{i}",
                title=Title(f"Video {i}"),
            )
            for i in range(60)
        ]
        video_repo = FakeVideoRepository(videos=videos)
        analytics = FakeAnalyticsPort(fail_on_batch=0)  # Fail first batch
        metrics_repo = FakeMetricsRepository()

        use_case = CollectMetricsUseCase(analytics, metrics_repo, video_repo)
        channel_id = UUID("11111111-1111-1111-1111-111111111111")

        # Execute
        result = await use_case.execute(
            channel_id=channel_id,
            days=28,
            video_ids=None,
            throttle_qps=1.0,
            storage_path=str(tmp_path),
        )

        # Assert
        # First batch fails (50 videos), second batch succeeds (10 videos)
        assert result["videos"] == 60
        assert result["snapshots"] == 10  # Only second batch succeeded
        assert len(result["failures"]) == 50  # All 50 from first batch failed
        assert result["failures"][0]["video_id"].startswith("vid_")

    @pytest.mark.asyncio
    async def test_specific_video_ids_override_channel_videos(self, tmp_path: Path):
        """Test that explicit video_ids are used instead of fetching from channel."""
        # Setup
        videos = [
            Video(
                channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                youtube_video_id="ignored1",
                title=Title("Ignored 1"),
            ),
            Video(
                channel_id=UUID("11111111-1111-1111-1111-111111111111"),
                youtube_video_id="ignored2",
                title=Title("Ignored 2"),
            ),
        ]
        video_repo = FakeVideoRepository(videos=videos)
        analytics = FakeAnalyticsPort()
        metrics_repo = FakeMetricsRepository()

        use_case = CollectMetricsUseCase(analytics, metrics_repo, video_repo)
        channel_id = UUID("11111111-1111-1111-1111-111111111111")

        # Execute with explicit video IDs
        result = await use_case.execute(
            channel_id=channel_id,
            days=28,
            video_ids=["explicit_1", "explicit_2"],
            throttle_qps=1.0,
            storage_path=str(tmp_path),
        )

        # Assert
        assert result["videos"] == 2
        assert result["snapshots"] == 2
        # Should have used explicit IDs, not the ones from video_repo
        assert any(s["video_id"] == "explicit_1" for s in metrics_repo.snapshots)
        assert any(s["video_id"] == "explicit_2" for s in metrics_repo.snapshots)

    @pytest.mark.asyncio
    async def test_returns_empty_result_when_no_videos(self):
        """Test that empty result is returned when there are no videos."""
        # Setup
        video_repo = FakeVideoRepository(videos=[])
        analytics = FakeAnalyticsPort()
        metrics_repo = FakeMetricsRepository()

        use_case = CollectMetricsUseCase(analytics, metrics_repo, video_repo)
        channel_id = UUID("11111111-1111-1111-1111-111111111111")

        # Execute
        result = await use_case.execute(
            channel_id=channel_id, days=28, video_ids=None, throttle_qps=1.0
        )

        # Assert
        assert result["videos"] == 0
        assert result["snapshots"] == 0
        assert result["failures"] == []


def test_suite_storage_path_is_not_the_repository_storage():
    """tests/conftest.py must keep storage defaults away from the real ./storage."""
    configured = os.getenv("STORAGE_PATH")
    assert configured, "STORAGE_PATH is unset: storage defaults would resolve to the real ./storage"

    repository_storage = (Path(__file__).resolve().parents[2] / "storage").resolve()
    session_storage = Path(configured).resolve()
    assert session_storage != repository_storage
    assert repository_storage not in session_storage.parents


def test_storage_path_lives_inside_the_test_tmp_path(tmp_path: Path):
    """tests/conftest.py gives a test that owns a tmp_path its storage root inside it."""
    assert Path(os.environ["STORAGE_PATH"]) == tmp_path / "storage"
    # Only the variable is set: tests asserting that nothing was written still hold
    assert not (tmp_path / "storage").exists()
