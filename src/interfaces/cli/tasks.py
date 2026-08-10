import asyncio
import os
from uuid import UUID

import dramatiq
from dramatiq.brokers.redis import RedisBroker
import structlog

from src.application.use_cases.channel.sync_channel import SyncChannelUseCase
from src.application.use_cases.seo.generate_seo import GenerateSeoUseCase
from src.application.use_cases.video.analyze_video import (
    AnalyzeVideoUseCase,
    VideoNotFoundError,
)
from src.infrastructure.ai.mock_ai_provider import MockAiProvider
from src.infrastructure.ai.mock_seo_provider import MockSeoProvider
from src.infrastructure.persistence.database import get_db_context
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.channel_repository_impl import (
    ChannelRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

logger = structlog.get_logger(__name__)

broker = RedisBroker(url=os.getenv("REDIS_URL", "redis://redis:6379/0"))
dramatiq.set_broker(broker)


@dramatiq.actor(max_retries=3, min_backoff=1000, max_backoff=30000)
def sync_channel_task() -> dict[str, object]:
    """Dramatiq task to sync YouTube channel videos."""
    try:
        result = asyncio.run(_async_sync_channel())
        logger.info("task_complete", task="sync_channel")
        return result.to_dict()
    except Exception as e:
        logger.error("task_failed", task="sync_channel", error=str(e))
        raise


@dramatiq.actor(max_retries=3, min_backoff=1000, max_backoff=30000)
def analyze_video_task(video_id: str) -> dict:
    """Dramatiq task to analyze a video.

    Accepts either an internal UUID string or a YouTube video ID
    (e.g. "YyjPoVyb46E"); external IDs are resolved to the internal
    UUID before the use case runs.
    """
    try:
        result = asyncio.run(_async_analyze(video_id))
        logger.info("task_complete", task="analyze", video_id=video_id)
        return result
    except Exception as e:
        logger.error("task_failed", task="analyze", video_id=video_id, error=str(e))
        raise


@dramatiq.actor(max_retries=3, min_backoff=1000, max_backoff=30000)
def generate_seo_task(video_id: str) -> dict:
    """Dramatiq task to generate SEO metadata.

    Accepts either an internal UUID string or a YouTube video ID.
    """
    try:
        result = asyncio.run(_async_generate_seo(video_id))
        logger.info("task_complete", task="seo", video_id=video_id)
        return result
    except Exception as e:
        logger.error("task_failed", task="seo", video_id=video_id, error=str(e))
        raise


async def _resolve_internal_video_id(
    video_repo: VideoRepositoryImpl, video_id: str
) -> UUID:
    """Resolve a video identifier to the internal UUID.

    The system has two distinct identifiers:
    - internal DB ID: a UUID
    - YouTube external ID: an opaque string (e.g. "YyjPoVyb46E")

    A YouTube ID must never be passed to UUID(); it is looked up via
    the repository instead.
    """
    try:
        return UUID(video_id)
    except ValueError:
        pass

    youtube_video_id = video_id
    video = await video_repo.find_by_youtube_id(youtube_video_id)
    if video is None:
        raise VideoNotFoundError(
            f"No video found with YouTube ID '{youtube_video_id}'"
        )
    internal_video_id = video.id.value
    logger.info(
        "video_id_resolved",
        youtube_video_id=youtube_video_id,
        internal_video_id=str(internal_video_id),
    )
    return internal_video_id


async def _async_analyze(video_id: str) -> dict[str, object]:
    """Async wrapper for analysis.

    Accepts an internal UUID string or a YouTube video ID.
    """
    async with get_db_context() as session:
        video_repo = VideoRepositoryImpl(session)
        analysis_repo = AnalysisRepositoryImpl(session)
        ai_provider = MockAiProvider()

        use_case = AnalyzeVideoUseCase(
            video_repo=video_repo,
            analysis_repo=analysis_repo,
            ai_provider=ai_provider,
        )

        internal_video_id = await _resolve_internal_video_id(video_repo, video_id)
        result = await use_case.execute(internal_video_id)
        await session.commit()
        return result


async def _async_generate_seo(video_id: str) -> dict[str, object]:
    """Async wrapper for SEO generation.

    Accepts an internal UUID string or a YouTube video ID.
    """
    async with get_db_context() as session:
        video_repo = VideoRepositoryImpl(session)
        analysis_repo = AnalysisRepositoryImpl(session)
        seo_provider = MockSeoProvider()

        use_case = GenerateSeoUseCase(
            video_repo=video_repo,
            analysis_repo=analysis_repo,
            seo_provider=seo_provider,
        )

        internal_video_id = await _resolve_internal_video_id(video_repo, video_id)
        result = await use_case.execute(internal_video_id)
        await session.commit()
        return result


async def _async_sync_channel() -> dict[str, object]:
    """Async wrapper for channel sync."""
    from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider

    async with get_db_context() as session:
        # Get OAuth credentials
        secret_provider = KeyringSecretProvider()
        oauth_client = YouTubeOAuthClient(secret_provider)
        credentials = await oauth_client.get_authenticated_service()

        # Create YouTube client
        youtube_client = YouTubeClient(credentials)

        # Create repositories
        channel_repo = ChannelRepositoryImpl(session)
        video_repo = VideoRepositoryImpl(session)

        # Create and execute use case
        use_case = SyncChannelUseCase(youtube_client, channel_repo, video_repo)
        result = await use_case.execute()

        await session.commit()
        return result
