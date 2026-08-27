import os
from uuid import UUID

import dramatiq
import structlog
from dramatiq.brokers.redis import RedisBroker
from dramatiq.middleware import AsyncIO

from src.application.use_cases.channel.sync_channel import SyncChannelUseCase
from src.application.use_cases.seo.generate_seo import GenerateSeoUseCase
from src.application.use_cases.video.analyze_video import (
    AnalysisError,
    AnalyzeVideoUseCase,
    DeterministicAnalysisError,
    ProviderCapabilityError,
    VideoNotFoundError,
)
from src.domain.enums.video_asset_type import VideoAssetType
from src.infrastructure.ai.provider_factory import build_ai_provider
from src.infrastructure.ai.real_seo_provider import MetadataRecoverySeoProvider
from src.infrastructure.persistence.database import get_db_context
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.channel_repository_impl import (
    ChannelRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_asset_repository_impl import (
    VideoAssetRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)
from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

logger = structlog.get_logger(__name__)

broker = RedisBroker(url=os.getenv("REDIS_URL", "redis://redis:6379/0"))
broker.add_middleware(AsyncIO())
dramatiq.set_broker(broker)


@dramatiq.actor(max_retries=3, min_backoff=1000, max_backoff=30000)
async def sync_channel_task() -> dict[str, object]:
    """Dramatiq task to sync YouTube channel videos."""
    try:
        result = await _async_sync_channel()
        logger.info("task_complete", task="sync_channel")
        return result
    except Exception as e:
        logger.error("task_failed", task="sync_channel", error=str(e))
        raise


@dramatiq.actor(
    max_retries=3,
    min_backoff=1000,
    max_backoff=30000,
    throws=(
        VideoNotFoundError,
        DeterministicAnalysisError,
        ProviderCapabilityError,
        AnalysisError,
    ),
)
async def analyze_video_task(video_id: str) -> dict:
    """Dramatiq task to analyze a video.

    Accepts either an internal UUID string or a YouTube video ID
    (e.g. "YyjPoVyb46E"); external IDs are resolved to the internal
    UUID before the use case runs.
    """
    try:
        result = await _async_analyze(video_id)
        logger.info("task_complete", task="analyze", video_id=video_id)
        return result
    except Exception as e:
        logger.error("task_failed", task="analyze", video_id=video_id, error=str(e))
        raise


@dramatiq.actor(max_retries=0, time_limit=3_600_000)
async def vidiq_analysis_task(
    youtube_video_id: str,
    internal_video_id: str,
    source: str,
    run_id: str,
    allow_credits: bool = False,
    private: bool = False,
    allow_paid_job_retry: bool = False,
) -> dict:
    """Run the full vidIQ MCP analysis pipeline for one AnalysisRun.

    max_retries=0: paid submissions must never be repeated by the queue.
    Resume/poll idempotency is handled by the VidIQJobStore.
    """
    from src.application.services.local_content_analysis import run_local_content_analysis
    from src.application.use_cases.video.vidiq_analysis_pipeline import VidIQAnalysisPipeline
    from src.infrastructure.analysis.run_store import AnalysisRunStore
    from src.infrastructure.video.local_asset_resolver import LocalVideoAssetResolver
    from src.interfaces.cli.vidiq_commands import build_vidiq_client, build_vidiq_provider

    store = AnalysisRunStore()
    run = store.get(youtube_video_id, run_id)
    if run is None:
        run = store.create(youtube_video_id, internal_video_id, source)
        run.run_id = run_id
        store.save(run)

    client = build_vidiq_client()
    provider = build_vidiq_provider(
        client,
        allow_credits=allow_credits,
        allow_paid_job_retry=allow_paid_job_retry,
    )

    # Build local content analyzer (best-effort, optional)
    local_content_analyzer = None
    storage_path = "./storage"
    try:
        async with get_db_context() as session:
            video_repo = VideoRepositoryImpl(session)
            video_asset_repo = VideoAssetRepositoryImpl(session)

            async def _local_analyzer(vid_id: str):
                """Best-effort local content analysis for this video."""
                try:
                    video = await video_repo.find_by_youtube_id(vid_id)
                    if not video:
                        logger.debug("local_analyzer_video_not_found", video_id=vid_id)
                        return None

                    metadata = {
                        "title": video.title.value if video.title else "Untitled",
                        "description": video.description or "",
                        "game": video.game or "",
                        "source": video.source,
                        "youtube_video_id": video.youtube_video_id,
                    }

                    local_resolver = LocalVideoAssetResolver(storage_path)
                    assets = await video_asset_repo.find_by_video_and_type(
                        video.id.value, VideoAssetType.ORIGINAL
                    )
                    local_asset = local_resolver.resolve(video, assets)
                    if not local_asset:
                        logger.debug("local_analyzer_no_asset", video_id=vid_id)
                        return None

                    ai_provider = build_ai_provider(KeyringSecretProvider())

                    return await run_local_content_analysis(
                        video_path=str(local_asset.path),
                        storage_path=storage_path,
                        video_id=vid_id,
                        metadata=metadata,
                        ai_provider=ai_provider,
                    )
                except Exception as exc:
                    logger.warning("local_analyzer_error", video_id=vid_id, error=str(exc))
                    return None

            local_content_analyzer = _local_analyzer
    except Exception as exc:
        logger.debug("local_analyzer_init_failed", error=str(exc))

    pipeline = VidIQAnalysisPipeline(
        client, provider, store,
        local_content_analyzer=local_content_analyzer,
        local_asset_resolver=LocalVideoAssetResolver(storage_path),
        storage_path=storage_path,
    )
    result = await pipeline.execute(run, private=private)
    logger.info(
        "task_complete",
        task="vidiq_analysis",
        run_id=run_id,
        status=result.status,
        blocker=result.blocker,
    )
    return {"run_id": result.run_id, "status": result.status, "blocker": result.blocker}


@dramatiq.actor(max_retries=3, min_backoff=1000, max_backoff=30000)
async def generate_seo_task(video_id: str) -> dict:
    """Dramatiq task to generate SEO metadata.

    Accepts either an internal UUID string or a YouTube video ID.
    """
    try:
        result = await _async_generate_seo(video_id)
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


def _build_video_understanding_provider(source: str):
    """Production composition root for video understanding.

    source == youtube* -> the REAL VidIQVideoUnderstandingProvider.
    source == local_file -> None (local ffmpeg/ffprobe analyzer is used).
    Mock providers are never constructed here.
    """
    if (source or "").lower() not in {"youtube", "youtube_private", "youtube_live"}:
        return None
    from src.interfaces.cli.vidiq_commands import build_vidiq_client, build_vidiq_provider

    client = build_vidiq_client()
    return build_vidiq_provider(client, allow_credits=False)


async def _async_analyze(video_id: str) -> dict[str, object]:
    """Async wrapper for analysis.

    Accepts an internal UUID string or a YouTube video ID.
    """
    async with get_db_context() as session:
        video_repo = VideoRepositoryImpl(session)
        video_asset_repo = VideoAssetRepositoryImpl(session)
        analysis_repo = AnalysisRepositoryImpl(session)
        ai_provider = build_ai_provider(KeyringSecretProvider())

        internal_video_id = await _resolve_internal_video_id(video_repo, video_id)
        try:
            video = await video_repo.find_by_id(internal_video_id)
            source = video.source if video else ""
        except Exception:
            source = ""
        provider = _build_video_understanding_provider(source)

        use_case = AnalyzeVideoUseCase(
            video_repo=video_repo,
            analysis_repo=analysis_repo,
            ai_provider=ai_provider,
            video_understanding_provider=provider,
            video_asset_repo=video_asset_repo,
        )

        result = await use_case.execute(internal_video_id)
        await session.commit()
        return result


async def _async_generate_seo(video_id: str) -> dict[str, object]:
    """Async wrapper for SEO generation.

    Accepts an internal UUID string or a YouTube video ID.
    Uses METADATA_RECOVERY provider for real SEO generation.
    """
    async with get_db_context() as session:
        video_repo = VideoRepositoryImpl(session)
        analysis_repo = AnalysisRepositoryImpl(session)

        # Real SEO provider: metadata recovery from YouTube API + channel history
        seo_provider = MetadataRecoverySeoProvider(
            youtube_client=None,  # Not needed for metadata recovery mode
            video_repo=video_repo,
            channel_repo=None,  # Optional for future channel history analysis
        )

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
        return result.to_dict()
