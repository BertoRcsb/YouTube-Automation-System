"""Use case for collecting real YouTube Analytics metrics and persisting snapshots."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

import structlog

if TYPE_CHECKING:
    from src.application.ports.analytics_port import AnalyticsPort
    from src.application.ports.metrics_repository import MetricsRepositoryPort
    from src.domain.repositories.video_repository import VideoRepository

logger = structlog.get_logger(__name__)


class CollectMetricsUseCase:
    """Collect real YouTube Analytics metrics for channel videos."""

    def __init__(
        self,
        analytics: AnalyticsPort,
        metrics_repo: MetricsRepositoryPort,
        video_repo: VideoRepository,
    ):
        self.analytics = analytics
        self.metrics_repo = metrics_repo
        self.video_repo = video_repo

    async def execute(
        self,
        channel_id: UUID,
        days: int = 28,
        video_ids: list[str] | None = None,
        throttle_qps: float = 1.0,
        storage_path: str = "./storage",
    ) -> dict:
        """
        Collect metrics for channel videos.

        Args:
            channel_id: UUID of the channel
            days: Number of days to look back (default 28)
            video_ids: Specific video IDs to collect; if None/empty, collect all from channel
            throttle_qps: Queries per second throttle
            storage_path: Base path for JSONL storage

        Returns:
            Dict with keys: videos (count), snapshots (count), failures (list of dicts)
        """
        # Determine which videos to collect
        if not video_ids:
            videos = await self.video_repo.find_by_channel(channel_id)
            video_ids = [v.youtube_video_id for v in videos]
        else:
            video_ids = list(video_ids)

        if not video_ids:
            logger.info("no_videos_to_collect", channel_id=str(channel_id))
            return {"videos": 0, "snapshots": 0, "failures": []}

        # Calculate date range
        end_date = date.today()
        start_date = end_date - timedelta(days=days)

        logger.info(
            "collecting_metrics",
            channel_id=str(channel_id),
            video_count=len(video_ids),
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
        )

        # Batch processing
        batch_size = 50
        all_snapshots = []
        failures = []
        total_videos = len(video_ids)

        for batch_idx in range(0, len(video_ids), batch_size):
            batch = video_ids[batch_idx : batch_idx + batch_size]

            try:
                logger.debug(
                    "fetching_batch",
                    batch_num=batch_idx // batch_size + 1,
                    batch_size=len(batch),
                )

                # Fetch metrics for this batch
                metrics = await self.analytics.get_video_metrics(batch, start_date, end_date)

                # Process each metric row
                for metric_row in metrics:
                    snapshot = self._build_snapshot(metric_row, start_date, end_date)
                    all_snapshots.append(snapshot)

            except Exception as e:
                logger.error(
                    "batch_collection_failed",
                    batch=batch,
                    error=str(e),
                )
                # Record all video IDs from this batch as failed
                for vid in batch:
                    failures.append({"video_id": vid, "error": str(e)})

            # Throttle between batches (but not after the last one)
            if batch_idx + batch_size < len(video_ids):
                await asyncio.sleep(1.0 / throttle_qps)

        # Save all snapshots to database
        if all_snapshots:
            await self.metrics_repo.save_snapshots(all_snapshots)

        # Write snapshots to JSONL files
        for snapshot in all_snapshots:
            self._write_snapshot_jsonl(snapshot, storage_path)

        logger.info(
            "metrics_collection_complete",
            videos_processed=total_videos,
            snapshots_saved=len(all_snapshots),
            failures=len(failures),
        )

        return {
            "videos": total_videos,
            "snapshots": len(all_snapshots),
            "failures": failures,
        }

    @staticmethod
    def _build_snapshot(metric_row: dict, start_date: date, end_date: date) -> dict:
        """Build a snapshot dict from a metrics API row."""
        video_id = metric_row.get("video", "")

        return {
            "video_id": video_id,
            "collected_at": datetime.now(UTC),
            "period_start": start_date,
            "period_end": end_date,
            "views": metric_row.get("views", 0),
            "impressions": metric_row.get("impressions", 0),
            "ctr": metric_row.get("impressionsClickThroughRate", 0.0),
            "avg_view_duration_s": metric_row.get("averageViewDuration", 0.0),
            "avg_view_pct": metric_row.get("averageViewPercentage", 0.0),
            "watch_time_min": metric_row.get("estimatedMinutesWatched", 0.0),
            "subs_gained": metric_row.get("subscribersGained", 0),
            "traffic_sources": None,
            "retention_curve": None,
            "extra": {},
        }

    @staticmethod
    def _write_snapshot_jsonl(snapshot: dict, storage_path: str) -> None:
        """Write a single snapshot to JSONL file."""
        video_id = snapshot["video_id"]
        out_dir = Path(storage_path) / "analytics" / video_id
        out_dir.mkdir(parents=True, exist_ok=True)

        # Convert datetime to ISO string for JSON serialization
        snapshot_copy = snapshot.copy()
        snapshot_copy["collected_at"] = snapshot_copy["collected_at"].isoformat()
        snapshot_copy["period_start"] = snapshot_copy["period_start"].isoformat()
        snapshot_copy["period_end"] = snapshot_copy["period_end"].isoformat()

        jsonl_file = out_dir / "snapshots.jsonl"
        with jsonl_file.open("a") as f:
            f.write(json.dumps(snapshot_copy) + "\n")
