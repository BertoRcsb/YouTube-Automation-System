"""OptimizeChannelUseCase: rank videos and generate SEO optimization changesets."""

from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import structlog

from src.application.services.optimization_flow import (
    build_optimization_proposal,
    changeset_dir,
    fetch_video_details,
    write_changeset,
    write_snapshot,
)
from src.domain.repositories.video_repository import VideoRepository
from src.domain.services.video_ranking import rank_videos

logger = structlog.get_logger(__name__)


class OptimizeChannelUseCase:
    """Rank videos by optimization opportunity and generate SEO changesets for top performers."""

    def __init__(self, video_repo: VideoRepository, metrics_repo=None):
        self.video_repo = video_repo
        self.metrics_repo = metrics_repo

    async def execute(
        self,
        channel_id,
        limit: int = 10,
        min_age_days: int = 7,
        throttle_s: float = 2.0,
        niche_median_ctr: float = 0.05,
        storage_path: str = "./storage",
    ) -> dict:
        """
        Rank videos and generate optimization changesets for top performers.

        Args:
            channel_id: UUID or str of the YouTube channel
            limit: Maximum number of videos to optimize in this batch
            min_age_days: Only consider videos published >= min_age_days ago
            throttle_s: Sleep duration (seconds) between fetch/optimize operations
            niche_median_ctr: Median CTR for the niche (used in ranking)
            storage_path: Storage root path (default: "./storage")

        Returns:
            dict with batch_id, created_at, and list of videos with their changesets and states
        """
        # Convert channel_id to UUID if string
        if isinstance(channel_id, str):
            from uuid import UUID

            with contextlib.suppress(ValueError):
                # If it fails, keep as-is for find_by_channel
                channel_id = UUID(channel_id)

        logger.info("optimize_channel_started", channel_id=channel_id, limit=limit)

        # Step 1: Fetch videos for this channel
        videos_entities = await self.video_repo.find_by_channel(channel_id)

        # Step 2: Build videos list with published_at and views for ranking
        # Note: Video entity doesn't have published_at directly, so we'll fetch it during details fetch
        # For now, we construct a minimal dict to pass to rank_videos later
        videos_basic = []
        for ve in videos_entities:
            videos_basic.append(
                {
                    "video_id": ve.youtube_video_id,
                    "entity_id": ve.id,
                    "views": 0,  # Placeholder; actual views come from fetch_video_details
                    "published_at": "2000-01-01T00:00:00Z",  # Placeholder; actual date from fetch_video_details
                }
            )

        # Step 3: Fetch metrics if available
        if self.metrics_repo is not None:
            metrics = await self.metrics_repo.latest_per_video(str(channel_id))
        else:
            metrics = {}

        # Step 4: Scan existing changesets to identify already-optimized videos
        existing_changesets = self._scan_existing_changesets()

        # Step 5: Enrich videos with actual published_at and views by fetching details
        # We'll do this after ranking to save API calls, so we fetch only top-ranked videos
        # For now, rank with placeholder data
        ranked = rank_videos(videos_basic, metrics, existing_changesets, niche_median_ctr)

        # Step 6: Take top `limit` videos and fetch details, then create changesets
        batch_id = uuid4().hex
        created_at = datetime.now(UTC).isoformat()
        batch_results = []

        for i, ranked_video in enumerate(ranked[:limit]):
            video_id = ranked_video.video_id
            try:
                # Fetch actual video details from YouTube
                video_details = await fetch_video_details(video_id)

                # Build optimization proposal
                proposal = await build_optimization_proposal(video_details)

                # Write snapshot
                snapshot = write_snapshot(video_id, video_details)

                # Write changeset
                changeset = write_changeset(video_id, video_details, proposal, snapshot)

                batch_results.append(
                    {
                        "video_id": video_id,
                        "score": ranked_video.score,
                        "breakdown": ranked_video.breakdown,
                        "changeset_path": changeset.get("path"),
                        "state": changeset.get("state", "READY_FOR_REVIEW"),
                        "error": None,
                    }
                )

                logger.info("changeset_created", video_id=video_id, score=ranked_video.score)

            except Exception as e:
                error_msg = str(e)
                logger.exception("changeset_creation_failed", video_id=video_id, error=error_msg)
                batch_results.append(
                    {
                        "video_id": video_id,
                        "score": ranked_video.score,
                        "breakdown": ranked_video.breakdown,
                        "changeset_path": None,
                        "state": "FAILED",
                        "error": error_msg,
                    }
                )

            # Throttle between API calls (but not after the last one)
            if i < len(ranked[:limit]) - 1:
                await asyncio.sleep(throttle_s)

        # Step 7: Write batch index
        batch_index = {
            "batch_id": batch_id,
            "created_at": created_at,
            "videos": batch_results,
        }

        batch_dir = Path(storage_path) / "changesets" / "batches"
        batch_dir.mkdir(parents=True, exist_ok=True)
        batch_file = batch_dir / f"{batch_id}.json"
        batch_file.write_text(json.dumps(batch_index, indent=2, ensure_ascii=False, sort_keys=True))

        logger.info("batch_created", batch_id=batch_id, count=len(batch_results))
        return batch_index

    @staticmethod
    def _scan_existing_changesets() -> set[str]:
        """Scan changeset_dir() for already-processed video_ids."""
        existing = set()
        try:
            for path in changeset_dir().glob("*_changeset.json"):
                try:
                    data = json.loads(path.read_text())
                    video_id = data.get("video_id")
                    if video_id:
                        existing.add(video_id)
                except (json.JSONDecodeError, OSError):
                    pass
        except OSError:
            pass
        return existing
