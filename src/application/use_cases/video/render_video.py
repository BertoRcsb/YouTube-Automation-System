"""Use case for rendering a video based on an edit plan."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

import structlog

from src.domain.entities.rendered_video_asset import RenderedVideoAsset
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.video.render import RenderError, render_edit_plan, verify_rendered_video

logger = structlog.get_logger(__name__)


class RenderVideoError(Exception):
    """Base error for rendering failures."""


class EditPlanNotFoundError(RenderVideoError):
    """Raised when edit plan is not found for video."""


class RenderVideoUseCase:
    """Render a video based on its edit plan and persist the result."""

    def __init__(
        self,
        analysis_repo: AnalysisRepositoryImpl,
        output_dir: str = "./storage/rendered",
    ):
        self.analysis_repo = analysis_repo
        self.output_dir = output_dir

    async def execute(
        self,
        video_id: UUID,
        input_file: str,
        work_dir: str | None = None,
    ) -> dict:
        """Render a video based on its edit plan.

        Args:
            video_id: ID of the video to render
            input_file: Path to the input video file
            work_dir: Working directory for temporary files

        Returns:
            Dictionary with render results and RenderedVideoAsset metadata

        Raises:
            EditPlanNotFoundError: If no edit plan found for video
            RenderVideoError: If rendering fails
        """
        logger.info("render_video_start", video_id=str(video_id), input_file=input_file)

        # Retrieve edit plan
        edit_plan = await self.analysis_repo.find_edit_plan_by_video(video_id)
        if not edit_plan:
            raise EditPlanNotFoundError(f"No edit plan found for video {video_id}")

        # Extract KEEP segments (start and end in seconds)
        keep_segments = []
        for segment in edit_plan.segments:
            if segment.segment_type.value == "keep":
                start_sec = segment.start.milliseconds / 1000.0
                end_sec = segment.end.milliseconds / 1000.0
                keep_segments.append((start_sec, end_sec))

        if not keep_segments:
            raise RenderVideoError(f"No KEEP segments found in edit plan for video {video_id}")

        # Set up output directory and file path
        output_base = Path(self.output_dir) / str(video_id)
        output_file = output_base / "final.mp4"
        output_base.mkdir(parents=True, exist_ok=True)

        # Use provided work_dir or create temporary one
        if work_dir is None:
            work_dir = str(output_base / "work")

        try:
            # Render the video
            logger.info("render_video_rendering", segments_count=len(keep_segments))
            rendered_path = render_edit_plan(
                input_file=input_file,
                output_file=str(output_file),
                keep_segments=keep_segments,
                work_dir=work_dir,
            )

            # Verify the rendered video
            logger.info("render_video_verifying", rendered_path=rendered_path)
            probe_data = verify_rendered_video(rendered_path)

            # Create and persist RenderedVideoAsset
            asset = RenderedVideoAsset(
                video_id=video_id,
                file_path=probe_data["path"],
                duration_seconds=probe_data["duration_seconds"],
                width=probe_data["width"],
                height=probe_data["height"],
                codec_video=probe_data["codec_video"],
                codec_audio=probe_data["codec_audio"],
            )
            await self.analysis_repo.save_rendered_video_asset(asset)

            logger.info(
                "render_video_complete",
                video_id=str(video_id),
                output_file=rendered_path,
                duration_seconds=asset.duration_seconds,
                resolution=asset.resolution_str(),
            )

            return {
                "video_id": str(video_id),
                "status": "success",
                "output_file": rendered_path,
                "duration_seconds": asset.duration_seconds,
                "width": asset.width,
                "height": asset.height,
                "codec_video": asset.codec_video,
                "codec_audio": asset.codec_audio,
                "is_4k": asset.is_4k(),
                "asset_id": str(asset.id),
            }

        except RenderError as exc:
            logger.error("render_video_failed", video_id=str(video_id), error=str(exc))
            raise RenderVideoError(f"Rendering failed: {exc}") from exc
        except Exception as exc:
            logger.error(
                "render_video_unexpected_error",
                video_id=str(video_id),
                error=str(exc),
            )
            raise RenderVideoError(f"Unexpected error during rendering: {exc}") from exc
