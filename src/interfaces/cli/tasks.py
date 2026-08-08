import asyncio
from uuid import UUID

import dramatiq
import structlog

from src.application.use_cases.seo.generate_seo import GenerateSeoUseCase
from src.application.use_cases.video.analyze_video import AnalyzeVideoUseCase
from src.infrastructure.ai.mock_ai_provider import MockAiProvider
from src.infrastructure.ai.mock_seo_provider import MockSeoProvider
from src.infrastructure.persistence.database import get_db_context
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)


@dramatiq.actor
def analyze_video_task(video_id: str) -> dict:
    """Dramatiq task to analyze a video."""
    try:
        result = asyncio.run(_async_analyze(video_id))
        logger.info("task_complete", task="analyze", video_id=video_id)
        return result
    except Exception as e:
        logger.error("task_failed", task="analyze", video_id=video_id, error=str(e))
        raise


@dramatiq.actor
def generate_seo_task(video_id: str) -> dict:
    """Dramatiq task to generate SEO metadata."""
    try:
        result = asyncio.run(_async_generate_seo(video_id))
        logger.info("task_complete", task="seo", video_id=video_id)
        return result
    except Exception as e:
        logger.error("task_failed", task="seo", video_id=video_id, error=str(e))
        raise


async def _async_analyze(video_id: str) -> dict:
    """Async wrapper for analysis."""
    async with get_db_context() as session:
        video_repo = VideoRepositoryImpl(session)
        analysis_repo = AnalysisRepositoryImpl(session)
        ai_provider = MockAiProvider()

        use_case = AnalyzeVideoUseCase(
            video_repo=video_repo,
            analysis_repo=analysis_repo,
            ai_provider=ai_provider,
        )

        result = await use_case.execute(UUID(video_id))
        await session.commit()
        return result


async def _async_generate_seo(video_id: str) -> dict:
    """Async wrapper for SEO generation."""
    async with get_db_context() as session:
        video_repo = VideoRepositoryImpl(session)
        analysis_repo = AnalysisRepositoryImpl(session)
        seo_provider = MockSeoProvider()

        use_case = GenerateSeoUseCase(
            video_repo=video_repo,
            analysis_repo=analysis_repo,
            seo_provider=seo_provider,
        )

        result = await use_case.execute(UUID(video_id))
        await session.commit()
        return result
