"""Use case for collecting real YouTube Analytics metrics and persisting snapshots."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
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
        storage_path: str | None = None,
    ) -> dict:
        """
        Collect metrics for channel videos.

        Args:
            channel_id: UUID of the channel
            days: Number of days to look back (default 28)
            video_ids: Specific video IDs to collect; if None/empty, collect all from channel
            throttle_qps: Queries per second throttle
            storage_path: Base path for JSONL storage; if None, uses the STORAGE_PATH
                env var or './storage'

        Returns:
            Dict with keys: videos (count), snapshots (count), failures (list of dicts)
        """
        if not storage_path:
            storage_path = os.getenv("STORAGE_PATH", "./storage")

        # Determine which videos to collect
        video_entities = []
        if not video_ids:
            videos = await self.video_repo.find_by_channel(channel_id)
            video_entities = videos
            video_ids = [v.youtube_video_id for v in videos]
        else:
            video_ids = list(video_ids)
            # Use repository metadata only when it is already available; format
            # stays unknown unless explicitly recorded on the entity.
            finder = getattr(self.video_repo, "find_by_youtube_id", None)
            if finder is not None:
                for video_id in video_ids:
                    entity = await finder(video_id)
                    if entity is not None:
                        video_entities.append(entity)

        if not video_ids:
            logger.info("no_videos_to_collect", channel_id=str(channel_id))
            return {"videos": 0, "video_ids": [], "snapshots": 0, "failures": []}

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

        # Persist only returned Analytics evidence. Stable evidence IDs make
        # retries idempotent; absent dimensions are retained as JSON nulls.
        from src.application.services.learning.ledger_store import (
            ensure_all_ledgers_exist,
            record_observation,
        )

        learning_dir = Path(storage_path) / "learning"
        ensure_all_ledgers_exist(base_dir=learning_dir)
        entity_by_id = {item.youtube_video_id: item for item in video_entities}
        for snapshot in all_snapshots:
            collected_at = snapshot["collected_at"]
            entity = entity_by_id.get(snapshot["video_id"])
            explicit_format = getattr(entity, "content_format", None) or getattr(
                entity, "format", None
            )
            format_ledger = {
                "live": "live_performance",
                "short": "shorts_performance",
                "shorts": "shorts_performance",
            }.get(str(explicit_format).lower())
            for metric in (
                "views",
                "impressions",
                "ctr",
                "avg_view_duration_s",
                "avg_view_pct",
                "watch_time_min",
                "subs_gained",
            ):
                evidence_id = hashlib.sha256(
                    f"youtube-analytics:{snapshot['video_id']}:{snapshot['period_start']}:{snapshot['period_end']}:{metric}".encode()
                ).hexdigest()
                dimensions = {
                    "channel_id": str(channel_id),
                    "period_start": snapshot["period_start"].isoformat(),
                    "period_end": snapshot["period_end"].isoformat(),
                    "format": str(explicit_format).lower() if explicit_format else None,
                }
                evidence = {
                    "value": snapshot.get(metric),
                    "source": "youtube_analytics",
                    "evidence_id": evidence_id,
                    "observed_at": collected_at,
                    "dimensions": dimensions,
                    "base_dir": learning_dir,
                }
                record_observation(
                    "video_performance", f"{snapshot['video_id']}:{metric}", **evidence
                )
                record_observation("channel_performance", f"{channel_id}:{metric}", **evidence)
                if format_ledger:
                    record_observation(
                        format_ledger, f"{snapshot['video_id']}:{metric}", **evidence
                    )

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
            "video_ids": video_ids,
            "snapshots": len(all_snapshots),
            "failures": failures,
            # Return the exact rows collected in this run so the optional
            # learning step can consume the same evidence that was persisted.
            # Missing API dimensions stay None; callers must not infer zero.
            "snapshots_detail": all_snapshots,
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
            "views": metric_row.get("views"),
            "impressions": metric_row.get("impressions"),
            "ctr": metric_row.get("impressionsClickThroughRate"),
            "avg_view_duration_s": metric_row.get("averageViewDuration"),
            "avg_view_pct": metric_row.get("averageViewPercentage"),
            "watch_time_min": metric_row.get("estimatedMinutesWatched"),
            "subs_gained": metric_row.get("subscribersGained"),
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
