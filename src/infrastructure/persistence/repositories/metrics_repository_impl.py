from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.persistence.models.metrics_models import VideoMetricSnapshotModel


class MetricsRepositoryImpl:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save_snapshots(self, snapshots: list[dict]) -> int:
        """Save multiple video metric snapshots to the database.

        Args:
            snapshots: List of dictionaries containing metric data

        Returns:
            Number of snapshots inserted
        """
        count = 0
        # The deployed table has NOT NULL numeric columns and no migration is
        # in this change's authorized scope. Do not coerce unavailable API
        # fields to zero to satisfy that legacy schema: keep the complete,
        # nullable evidence in the use case's JSONL snapshot and insert only
        # rows whose persisted numeric columns were actually observed.
        required_metrics = (
            "views",
            "impressions",
            "ctr",
            "avg_view_duration_s",
            "avg_view_pct",
            "watch_time_min",
            "subs_gained",
        )
        for snapshot_data in snapshots:
            if any(snapshot_data.get(field) is None for field in required_metrics):
                continue
            model = VideoMetricSnapshotModel(
                video_id=snapshot_data.get("video_id", ""),
                collected_at=snapshot_data.get("collected_at", datetime.now(UTC)),
                period_start=snapshot_data.get("period_start"),
                period_end=snapshot_data.get("period_end"),
                views=snapshot_data.get("views", 0),
                impressions=snapshot_data.get("impressions", 0),
                ctr=snapshot_data.get("ctr", 0.0),
                avg_view_duration_s=snapshot_data.get("avg_view_duration_s", 0.0),
                avg_view_pct=snapshot_data.get("avg_view_pct", 0.0),
                watch_time_min=snapshot_data.get("watch_time_min", 0.0),
                subs_gained=snapshot_data.get("subs_gained", 0),
                traffic_sources=snapshot_data.get("traffic_sources"),
                retention_curve=snapshot_data.get("retention_curve"),
                extra=snapshot_data.get("extra"),
                created_at=datetime.now(UTC),
            )
            self.session.add(model)
            count += 1

        await self.session.flush()
        return count

    async def latest_per_video(self, channel_id: str) -> dict[str, dict]:
        """Get the most recent metric snapshot for each video.

        Note: The video_metric_snapshots table does not have a channel_id column,
        so this method returns the latest snapshot for all videos in the table,
        ignoring the channel_id parameter.

        Args:
            channel_id: Ignored; included for protocol compatibility

        Returns:
            Dictionary mapping video_id to its most recent snapshot data as dict
        """
        result = await self.session.execute(
            select(VideoMetricSnapshotModel)
            .order_by(
                VideoMetricSnapshotModel.video_id, desc(VideoMetricSnapshotModel.collected_at)
            )
            .distinct(VideoMetricSnapshotModel.video_id)
        )

        models = result.scalars().all()
        latest_dict = {}
        for model in models:
            latest_dict[model.video_id] = self._model_to_dict(model)
        return latest_dict

    async def history(self, video_id: str) -> list[dict]:
        """Get all metric snapshots for a video, ordered by collection time.

        Args:
            video_id: The video ID to retrieve history for

        Returns:
            List of snapshots as dicts, ordered by collected_at ascending
        """
        result = await self.session.execute(
            select(VideoMetricSnapshotModel)
            .where(VideoMetricSnapshotModel.video_id == video_id)
            .order_by(VideoMetricSnapshotModel.collected_at)
        )

        models = result.scalars().all()
        return [self._model_to_dict(model) for model in models]

    @staticmethod
    def _model_to_dict(model: VideoMetricSnapshotModel) -> dict:
        """Convert a model instance to a dictionary."""
        return {
            "id": str(model.id),
            "video_id": model.video_id,
            "collected_at": model.collected_at,
            "period_start": model.period_start,
            "period_end": model.period_end,
            "views": model.views,
            "impressions": model.impressions,
            "ctr": model.ctr,
            "avg_view_duration_s": model.avg_view_duration_s,
            "avg_view_pct": model.avg_view_pct,
            "watch_time_min": model.watch_time_min,
            "subs_gained": model.subs_gained,
            "traffic_sources": model.traffic_sources,
            "retention_curve": model.retention_curve,
            "extra": model.extra,
            "created_at": model.created_at,
        }
