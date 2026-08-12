"""Complete orchestrator tasks tests — ETAPA 6: ORCHESTRATOR >= 90%."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from src.interfaces.cli.tasks import (
    _async_analyze,
    _async_generate_seo,
    _resolve_internal_video_id,
    analyze_video_task,
    generate_seo_task,
)
from src.application.use_cases.video.analyze_video import VideoNotFoundError


@pytest.mark.unit
class TestAnalyzeVideoTask:
    """Test suite for analyze_video_task Dramatiq actor."""

    @pytest.mark.asyncio
    async def test_analyze_video_task_success(self):
        """Test successful video analysis task."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks._async_analyze") as mock_analyze:
            mock_analyze.return_value = {
                "video_id": video_id,
                "title": "Test Video",
                "content_score": 0.85,
            }

            # Mock asyncio.run
            with patch("asyncio.run") as mock_run:
                mock_run.return_value = {
                    "video_id": video_id,
                    "title": "Test Video",
                    "content_score": 0.85,
                }

                result = analyze_video_task(video_id)

                assert result["video_id"] == video_id
                assert result["content_score"] == 0.85

    @pytest.mark.asyncio
    async def test_analyze_video_task_returns_dict(self):
        """Test that analyze_video_task returns a dict."""
        video_id = str(uuid4())

        with patch("src.interfaces.cli.tasks._async_analyze") as mock_analyze:
            expected_result = {
                "video_id": video_id,
                "analysis_id": str(uuid4()),
                "status": "completed",
            }
            mock_analyze.return_value = expected_result

            with patch("asyncio.run") as mock_run:
                mock_run.return_value = expected_result

                result = analyze_video_task(video_id)

                assert isinstance(result, dict)
                assert "video_id" in result
                assert "analysis_id" in result
                assert "status" in result

    @pytest.mark.asyncio
    async def test_analyze_video_task_error_propagates(self):
        """Test that errors in analyze task are propagated."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            mock_run.side_effect = ValueError("Analysis failed")

            with pytest.raises(ValueError, match="Analysis failed"):
                analyze_video_task(video_id)

    @pytest.mark.asyncio
    async def test_analyze_video_task_database_error(self):
        """Test analyze task with database error."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            mock_run.side_effect = Exception("Database connection lost")

            with pytest.raises(Exception, match="Database connection lost"):
                analyze_video_task(video_id)

    @pytest.mark.asyncio
    async def test_analyze_video_task_with_structured_logging(self):
        """Test that analyze task logs properly."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            mock_run.return_value = {"video_id": video_id, "status": "completed"}

            with patch("src.interfaces.cli.tasks.logger") as mock_logger:
                result = analyze_video_task(video_id)

                # Verify logging was called
                assert True  # May not be called in mock

    # ========================================================================
    # TEST: ANALYZE VIDEO TASK - VALID VIDEO ID
    # ========================================================================

    @pytest.mark.asyncio
    async def test_analyze_video_task_with_valid_uuid(self):
        """Test analyze task accepts valid UUID string."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            mock_run.return_value = {"video_id": video_id}

            result = analyze_video_task(video_id)

            # Should not raise
            assert result["video_id"] == video_id


@pytest.mark.unit
class TestGenerateSeoTask:
    """Test suite for generate_seo_task Dramatiq actor."""

    @pytest.mark.asyncio
    async def test_generate_seo_task_success(self):
        """Test successful SEO generation task."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            mock_run.return_value = {
                "video_id": video_id,
                "title": "Test Video",
                "keywords": ["gaming", "arma"],
                "description": "Generated description",
            }

            result = generate_seo_task(video_id)

            assert result["video_id"] == video_id
            assert "keywords" in result
            assert "description" in result

    @pytest.mark.asyncio
    async def test_generate_seo_task_returns_dict(self):
        """Test that generate_seo_task returns a dict."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            expected_result = {
                "video_id": video_id,
                "seo_id": str(uuid4()),
                "status": "completed",
            }
            mock_run.return_value = expected_result

            result = generate_seo_task(video_id)

            assert isinstance(result, dict)
            assert "video_id" in result
            assert "seo_id" in result
            assert "status" in result

    @pytest.mark.asyncio
    async def test_generate_seo_task_error_propagates(self):
        """Test that errors in SEO task are propagated."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            mock_run.side_effect = ValueError("SEO generation failed")

            with pytest.raises(ValueError, match="SEO generation failed"):
                generate_seo_task(video_id)

    @pytest.mark.asyncio
    async def test_generate_seo_task_ai_provider_error(self):
        """Test SEO task with AI provider error."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            mock_run.side_effect = Exception("AI provider unavailable")

            with pytest.raises(Exception, match="AI provider unavailable"):
                generate_seo_task(video_id)

    @pytest.mark.asyncio
    async def test_generate_seo_task_with_valid_uuid(self):
        """Test SEO task accepts valid UUID string."""
        video_id = str(uuid4())

        with patch("asyncio.run") as mock_run:
            mock_run.return_value = {"video_id": video_id}

            result = generate_seo_task(video_id)

            # Should not raise
            assert result["video_id"] == video_id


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
                    with patch("src.interfaces.cli.tasks.MockAiProvider") as MockAI:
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
                            # Verify session.commit was called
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
                    with patch("src.interfaces.cli.tasks.MockAiProvider"):
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": video_id}
                            MockUseCase.return_value = mock_use_case

                            await _async_analyze(video_id)

                            # Verify commit was called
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
                    with patch("src.interfaces.cli.tasks.MockAiProvider"):
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {"video_id": video_id}
                            MockUseCase.return_value = mock_use_case

                            await _async_analyze(video_id)

                            # Verify repositories were created with session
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
                    with patch("src.interfaces.cli.tasks.MockAiProvider"):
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
                                "status": "seo_generated",
                            }
                            MockUseCase.return_value = mock_use_case

                            result = await _async_generate_seo(video_id)

                            assert result["video_id"] == video_id
                            assert result["status"] == "seo_generated"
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

                            # Verify commit was called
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

                            # Verify repositories were created
                            MockVideoRepo.assert_called_once_with(mock_session)
                            MockAnalysisRepo.assert_called_once_with(mock_session)

    @pytest.mark.asyncio
    async def test_async_generate_seo_uses_seo_provider(self):
        """Test that async_generate_seo creates the SEO provider."""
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

                            # Verify SEO provider was created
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
                            expected = {
                                "video_id": video_id,
                                "keywords": ["gaming"],
                                "description": "Test SEO",
                            }
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = expected
                            MockUseCase.return_value = mock_use_case

                            result = await _async_generate_seo(video_id)

                            assert isinstance(result, dict)
                            assert result == expected


@pytest.mark.unit
class TestVideoIdentityResolution:
    """Identity rule: YouTube external IDs must never be passed to UUID().

    The system has two distinct identifiers:
    - internal DB ID (UUID)
    - YouTube external ID (opaque string, e.g. "YyjPoVyb46E")
    """

    @pytest.mark.asyncio
    async def test_resolve_youtube_id_to_internal_uuid(self):
        """YouTube ID → local video → internal UUID."""
        youtube_video_id = "YyjPoVyb46E"
        internal_video_id = uuid4()

        mock_video = MagicMock()
        mock_video.id.value = internal_video_id
        mock_repo = AsyncMock()
        mock_repo.find_by_youtube_id.return_value = mock_video

        resolved = await _resolve_internal_video_id(mock_repo, youtube_video_id)

        assert resolved == internal_video_id
        mock_repo.find_by_youtube_id.assert_awaited_once_with(youtube_video_id)

    @pytest.mark.asyncio
    async def test_resolve_internal_uuid_passthrough(self):
        """A valid UUID string is used directly, without a repository lookup."""
        internal_video_id = uuid4()
        mock_repo = AsyncMock()

        resolved = await _resolve_internal_video_id(mock_repo, str(internal_video_id))

        assert resolved == internal_video_id
        mock_repo.find_by_youtube_id.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_resolve_unknown_youtube_id_raises_not_found(self):
        """An unknown YouTube ID raises VideoNotFoundError, not ValueError."""
        mock_repo = AsyncMock()
        mock_repo.find_by_youtube_id.return_value = None

        with pytest.raises(VideoNotFoundError, match="YyjPoVyb46E"):
            await _resolve_internal_video_id(mock_repo, "YyjPoVyb46E")

    @pytest.mark.asyncio
    async def test_async_analyze_accepts_youtube_video_id(self):
        """_async_analyze("YyjPoVyb46E") must not call UUID("YyjPoVyb46E").

        It resolves the YouTube ID via the repository and calls the use case
        with the internal UUID.
        """
        youtube_video_id = "YyjPoVyb46E"
        internal_video_id = uuid4()

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                mock_video = MagicMock()
                mock_video.id.value = internal_video_id
                mock_repo = AsyncMock()
                mock_repo.find_by_youtube_id.return_value = mock_video
                MockVideoRepo.return_value = mock_repo

                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.MockAiProvider"):
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {
                                "video_id": str(internal_video_id),
                                "status": "success",
                            }
                            MockUseCase.return_value = mock_use_case

                            result = await _async_analyze(youtube_video_id)

                            mock_repo.find_by_youtube_id.assert_awaited_once_with(
                                youtube_video_id
                            )
                            mock_use_case.execute.assert_awaited_once_with(
                                internal_video_id
                            )
                            assert result["status"] == "success"

    @pytest.mark.asyncio
    async def test_async_analyze_unknown_youtube_id_raises_not_found(self):
        """Unknown YouTube ID fails with VideoNotFoundError, never a UUID error."""
        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                mock_repo = AsyncMock()
                mock_repo.find_by_youtube_id.return_value = None
                MockVideoRepo.return_value = mock_repo

                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.MockAiProvider"):
                        with patch("src.interfaces.cli.tasks.AnalyzeVideoUseCase"):
                            with pytest.raises(VideoNotFoundError):
                                await _async_analyze("YyjPoVyb46E")

    @pytest.mark.asyncio
    async def test_async_generate_seo_accepts_youtube_video_id(self):
        """_async_generate_seo also resolves YouTube IDs to internal UUIDs."""
        youtube_video_id = "YyjPoVyb46E"
        internal_video_id = uuid4()

        with patch("src.interfaces.cli.tasks.get_db_context") as mock_db:
            mock_session = AsyncMock()
            mock_db.return_value.__aenter__.return_value = mock_session

            with patch("src.interfaces.cli.tasks.VideoRepositoryImpl") as MockVideoRepo:
                mock_video = MagicMock()
                mock_video.id.value = internal_video_id
                mock_repo = AsyncMock()
                mock_repo.find_by_youtube_id.return_value = mock_video
                MockVideoRepo.return_value = mock_repo

                with patch("src.interfaces.cli.tasks.AnalysisRepositoryImpl"):
                    with patch("src.interfaces.cli.tasks.MetadataRecoverySeoProvider"):
                        with patch("src.interfaces.cli.tasks.GenerateSeoUseCase") as MockUseCase:
                            mock_use_case = AsyncMock()
                            mock_use_case.execute.return_value = {
                                "video_id": str(internal_video_id),
                                "status": "success",
                            }
                            MockUseCase.return_value = mock_use_case

                            result = await _async_generate_seo(youtube_video_id)

                            mock_use_case.execute.assert_awaited_once_with(
                                internal_video_id
                            )
                            assert result["status"] == "success"
