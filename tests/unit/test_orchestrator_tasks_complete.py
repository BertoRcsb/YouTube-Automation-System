"""Complete orchestrator tasks tests — ETAPA 6: ORCHESTRATOR >= 90%."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from src.interfaces.cli.tasks import (
    _async_analyze,
    _async_generate_seo,
    _resolve_internal_video_id,
)
from src.application.use_cases.video.analyze_video import VideoNotFoundError


@pytest.mark.unit
class TestAsyncAnalyzeWrapper:
    """Test suite for _async_analyze wrapper function."""

    @pytest.mark.asyncio
    async def test_async_analyze_success(self):
        """Test successful async analysis."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl") as MockAnalysisRepo:
                    with patch("src.interfaces.cli.tasks.ClaudeVisionProvider") as MockAI:
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {
                                "video_id": video_id,
                                "status": "analyzed",
                            }
                            MockUseCase.return_value = mock_use_case

                            result = await _async_analyze(video_id)

                            assert result["video_id"] == video_id
                            assert result["status"] == "analyzed"
                            assert mock_session.commit.called

    @pytest.mark.asyncio
    async def test_async_analyze_commits_transaction(self):
        """Test that async_analyze commits the database transaction."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl"):
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.ClaudeVisionProvider"):
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": video_id}
                            MockUseCase.return_value = mock_use_case

                            await _async_analyze(video_id)

                            mock_session.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_analyze_creates_repositories(self):
        """Test that async_analyze creates required repositories."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl") as MockAnalysisRepo:
                    with patch("src.interfaces.cli.tasks.ClaudeVisionProvider"):
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": video_id}
                            MockUseCase.return_value = mock_use_case

                            await _async_analyze(video_id)

                            MockVideoRepo.assert_called_once_with(mock_session)
                            MockAnalysisRepo.assert_called_once_with(mock_session)

    @pytest.mark.asyncio
    async def test_async_analyze_error_propagates(self):
        """Test that errors in async_analyze are propagated."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_db.return_value.__aenter__.side_effect = Exception("DB error")

            with pytest.raises(Exception, match="DB error"):
                await _async_analyze(video_id)

    @pytest.mark.asyncio
    async def test_async_analyze_returns_dict(self):
        """Test that async_analyze returns a dict."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl"):
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.ClaudeVisionProvider"):
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase") as MockUseCase:
                            expected = {"video_id": video_id, "score": 0.85}
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = expected
                            MockUseCase.return_value = mock_use_case

                            result = await _async_analyze(video_id)

                            assert isinstance(result, dict)
                            assert result == expected


@pytest.mark.unit
class TestAsyncGenerateSeoWrapper:
    """Test suite for _async_generate_seo wrapper function."""

    @pytest.mark.asyncio
    async def test_async_generate_seo_success(self):
        """Test successful async SEO generation."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl") as MockAnalysisRepo:
                    with patch("src.interfaces.cli.tasks.MetadataRecoverySeoProvider") as MockSEO:
                        with patch("src.interfaces.cli.tasks.GenerateSeoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {
                                "video_id": video_id,
                                "seo_id": str(uuid4()),
                            }
                            MockUseCase.return_value = mock_use_case

                            result = await _async_generate_seo(video_id)

                            assert result["video_id"] == video_id
                            assert "seo_id" in result
                            assert mock_session.commit.called

    @pytest.mark.asyncio
    async def test_async_generate_seo_commits_transaction(self):
        """Test that async_generate_seo commits the database transaction."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl"):
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.MetadataRecoverySeoProvider"):
                        with patch("src.interfaces.cli.tasks.GenerateSeoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": video_id}
                            MockUseCase.return_value = mock_use_case

                            await _async_generate_seo(video_id)

                            mock_session.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_generate_seo_creates_repositories(self):
        """Test that async_generate_seo creates required repositories."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl") as MockAnalysisRepo:
                    with patch("src.interfaces.cli.tasks.MetadataRecoverySeoProvider"):
                        with patch("src.interfaces.cli.tasks.GenerateSeoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": video_id}
                            MockUseCase.return_value = mock_use_case

                            await _async_generate_seo(video_id)

                            MockVideoRepo.assert_called_once_with(mock_session)
                            MockAnalysisRepo.assert_called_once_with(mock_session)

    @pytest.mark.asyncio
    async def test_async_generate_seo_uses_seo_provider(self):
        """Test that async_generate_seo creates the correct SEO provider."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl"):
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.MetadataRecoverySeoProvider") as MockSEO:
                        with patch("src.interfaces.cli.tasks.GenerateSeoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": video_id}
                            MockUseCase.return_value = mock_use_case

                            await _async_generate_seo(video_id)

                            MockSEO.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_generate_seo_error_propagates(self):
        """Test that errors in async_generate_seo are propagated."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_db.return_value.__aenter__.side_effect = Exception("DB error")

            with pytest.raises(Exception, match="DB error"):
                await _async_generate_seo(video_id)

    @pytest.mark.asyncio
    async def test_async_generate_seo_returns_dict(self):
        """Test that async_generate_seo returns a dict."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl"):
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.MetadataRecoverySeoProvider"):
                        with patch("src.interfaces.cli.tasks.GenerateSeoUseCase") as MockUseCase:
                            expected = {"video_id": video_id, "seo_score": 0.92}
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = expected
                            MockUseCase.return_value = mock_use_case

                            result = await _async_generate_seo(video_id)

                            assert isinstance(result, dict)
                            assert result == expected


@pytest.mark.unit
class TestVideoIdentityResolution:
    """Test suite for video ID resolution."""

    @pytest.mark.asyncio
    async def test_resolve_youtube_id_to_internal_uuid(self):
        """Test resolving YouTube ID to internal UUID."""
        youtube_id = "YyjPoVyb46E"
        internal_id = uuid4()

        mock_video_repo = AsyncMock()
        mock_video_repo.find_by_youtube_id.return_value = MagicMock(id=MagicMock(value=internal_id))

        result = await _resolve_internal_video_id(mock_video_repo, youtube_id)

        assert result == internal_id
        mock_video_repo.find_by_youtube_id.assert_called_once_with(youtube_id)

    @pytest.mark.asyncio
    async def test_resolve_internal_uuid_passthrough(self):
        """Test that internal UUIDs are returned as-is."""
        internal_id = uuid4()

        mock_video_repo = AsyncMock()
        result = await _resolve_internal_video_id(mock_video_repo, str(internal_id))

        assert result == internal_id
        mock_video_repo.find_by_youtube_id.assert_not_called()

    @pytest.mark.asyncio
    async def test_resolve_unknown_youtube_id_raises_not_found(self):
        """Test that unknown YouTube ID raises VideoNotFoundError."""
        youtube_id = "UnknownYtId"

        mock_video_repo = AsyncMock()
        mock_video_repo.find_by_youtube_id.return_value = None

        with pytest.raises(VideoNotFoundError):
            await _resolve_internal_video_id(mock_video_repo, youtube_id)

    @pytest.mark.asyncio
    async def test_async_analyze_accepts_youtube_video_id(self):
        """Test that async_analyze accepts YouTube video ID."""
        youtube_id = "YyjPoVyb46E"
        internal_id = uuid4()

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.ClaudeVisionProvider"):
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase") as MockUseCase:
                            mock_video_repo = AsyncMock()
                            mock_video_repo.find_by_youtube_id.return_value = MagicMock(id=MagicMock(value=internal_id))
                            mock_video_repo.find_by_id.return_value = MagicMock(source="youtube")
                            MockVideoRepo.return_value = mock_video_repo

                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": youtube_id}
                            MockUseCase.return_value = mock_use_case

                            result = await _async_analyze(youtube_id)

                            assert result["video_id"] == youtube_id
                            mock_video_repo.find_by_youtube_id.assert_called()

    @pytest.mark.asyncio
    async def test_async_analyze_unknown_youtube_id_raises_not_found(self):
        """Test that async_analyze raises for unknown YouTube ID."""
        youtube_id = "UnknownYtId"

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                mock_video_repo = AsyncMock()
                mock_video_repo.find_by_youtube_id.return_value = None
                MockVideoRepo.return_value = mock_video_repo

                with pytest.raises(VideoNotFoundError):
                    await _async_analyze(youtube_id)

    @pytest.mark.asyncio
    async def test_async_generate_seo_accepts_youtube_video_id(self):
        """Test that async_generate_seo accepts YouTube video ID."""
        youtube_id = "YyjPoVyb46E"
        internal_id = uuid4()

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.MetadataRecoverySeoProvider"):
                        with patch("src.interfaces.cli.tasks.GenerateSeoUseCase") as MockUseCase:
                            mock_video_repo = AsyncMock()
                            mock_video_repo.find_by_youtube_id.return_value = MagicMock(id=MagicMock(value=internal_id))
                            MockVideoRepo.return_value = mock_video_repo

                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": youtube_id, "seo_id": str(uuid4())}
                            MockUseCase.return_value = mock_use_case

                            result = await _async_generate_seo(youtube_id)

                            assert result["video_id"] == youtube_id
                            mock_video_repo.find_by_youtube_id.assert_called()
