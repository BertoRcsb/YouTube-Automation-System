"""Test that AnalysisRun correctly handles deterministic blockers."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.application.use_cases.video.vidiq_analysis_pipeline import VidIQAnalysisPipeline
from src.infrastructure.analysis.run_store import AnalysisRun, AnalysisRunStore
from src.infrastructure.vidiq.credit_guard import (
    CreditApprovalRequiredError,
    InsufficientCreditsError,
)
from src.infrastructure.vidiq.mcp_client import VidIQMcpDependencyError
from src.infrastructure.vidiq.oauth import VidIQAuthRequiredError
from src.infrastructure.vidiq.vidiq_video_understanding_provider import (
    PrivateVideoUnavailableError,
)


@pytest.mark.unit
class TestAnalysisRunBlocking:
    """Verify deterministic blockers transition run to BLOCKED state."""

    @pytest.mark.asyncio
    async def test_vidiq_auth_required_marks_run_blocked(self, tmp_path):
        """Auth error during connect() should mark run as BLOCKED."""
        store = AnalysisRunStore(str(tmp_path))
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
        )
        store.save(run)

        # Mock components
        mock_client = AsyncMock()
        mock_provider = AsyncMock()
        mock_client.connect.side_effect = VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED")
        mock_client.close = AsyncMock()

        pipeline = VidIQAnalysisPipeline(mock_client, mock_provider, store)
        result = await pipeline.execute(run)

        # Verify state transition
        assert result.status == "BLOCKED"
        assert result.blocker == "VIDIQ_AUTH_REQUIRED"
        assert result.error is not None

        # Verify persisted state
        loaded = store.get(run.youtube_video_id, run.run_id)
        assert loaded.status == "BLOCKED"
        assert loaded.blocker == "VIDIQ_AUTH_REQUIRED"

    @pytest.mark.asyncio
    async def test_credit_approval_required_marks_run_blocked(self, tmp_path):
        """Credit approval error should mark run as BLOCKED."""
        store = AnalysisRunStore(str(tmp_path))
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
        )
        store.save(run)

        mock_client = AsyncMock()
        mock_provider = AsyncMock()
        mock_client.connect = AsyncMock()
        mock_client.list_tools = AsyncMock()
        mock_provider.fetch_balance = AsyncMock(return_value=0)
        mock_provider.analyze_video.side_effect = CreditApprovalRequiredError("Need approval")
        mock_provider.guard = MagicMock(spent=0)
        mock_client.close = AsyncMock()

        pipeline = VidIQAnalysisPipeline(mock_client, mock_provider, store)
        result = await pipeline.execute(run)

        assert result.status == "BLOCKED"
        assert result.blocker == "VIDIQ_CREDIT_APPROVAL_REQUIRED"

    @pytest.mark.asyncio
    async def test_insufficient_credits_marks_run_blocked(self, tmp_path):
        """Insufficient credits error should mark run as BLOCKED."""
        store = AnalysisRunStore(str(tmp_path))
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
        )
        store.save(run)

        mock_client = AsyncMock()
        mock_provider = AsyncMock()
        mock_client.connect = AsyncMock()
        mock_client.list_tools = AsyncMock()
        mock_provider.fetch_balance = AsyncMock(return_value=0)
        mock_provider.analyze_video.side_effect = InsufficientCreditsError("Not enough credits")
        mock_provider.guard = MagicMock(spent=0)
        mock_client.close = AsyncMock()

        pipeline = VidIQAnalysisPipeline(mock_client, mock_provider, store)
        result = await pipeline.execute(run)

        assert result.status == "BLOCKED"
        assert result.blocker == "VIDIQ_CREDITS_INSUFFICIENT"

    @pytest.mark.asyncio
    async def test_private_video_marks_run_blocked(self, tmp_path):
        """Private video error should mark run as BLOCKED."""
        store = AnalysisRunStore(str(tmp_path))
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
        )
        store.save(run)

        mock_client = AsyncMock()
        mock_provider = AsyncMock()
        mock_client.connect = AsyncMock()
        mock_client.list_tools = AsyncMock()
        mock_provider.fetch_balance = AsyncMock(return_value=100)
        mock_provider.analyze_video.side_effect = PrivateVideoUnavailableError("Video is private")
        mock_provider.guard = MagicMock(spent=0)
        mock_client.close = AsyncMock()

        pipeline = VidIQAnalysisPipeline(mock_client, mock_provider, store)
        result = await pipeline.execute(run)

        assert result.status == "BLOCKED"
        assert result.blocker == "PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE"

    @pytest.mark.asyncio
    async def test_runtime_integration_error_marks_run_blocked(self, tmp_path):
        """Runtime integration error should mark run as BLOCKED."""
        store = AnalysisRunStore(str(tmp_path))
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
        )
        store.save(run)

        mock_client = AsyncMock()
        mock_provider = AsyncMock()
        mock_client.connect.side_effect = VidIQMcpDependencyError("MCP unavailable")
        mock_client.close = AsyncMock()

        pipeline = VidIQAnalysisPipeline(mock_client, mock_provider, store)
        result = await pipeline.execute(run)

        assert result.status == "BLOCKED"
        assert result.blocker == "VIDIQ_RUNTIME_INTEGRATION_REQUIRED"

    @pytest.mark.asyncio
    async def test_run_never_consumed_credits_on_blocker(self, tmp_path):
        """Blocked runs should report 0 credits used."""
        store = AnalysisRunStore(str(tmp_path))
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
        )
        store.save(run)

        mock_client = AsyncMock()
        mock_provider = AsyncMock()
        mock_client.connect.side_effect = VidIQAuthRequiredError("Auth required")
        mock_provider.guard = MagicMock(spent=0)
        mock_client.close = AsyncMock()

        pipeline = VidIQAnalysisPipeline(mock_client, mock_provider, store)
        result = await pipeline.execute(run)

        assert result.credits_used == 0.0

    @pytest.mark.asyncio
    async def test_run_always_closes_client_on_blocker(self, tmp_path):
        """Client must be closed even on blocker."""
        store = AnalysisRunStore(str(tmp_path))
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
        )
        store.save(run)

        mock_client = AsyncMock()
        mock_provider = AsyncMock()
        mock_client.connect.side_effect = VidIQAuthRequiredError("Auth required")
        mock_provider.guard = MagicMock(spent=0)
        mock_client.close = AsyncMock()

        pipeline = VidIQAnalysisPipeline(mock_client, mock_provider, store)
        await pipeline.execute(run)

        # Verify close was called even on error
        mock_client.close.assert_called_once()

    def test_analysis_run_is_terminal_when_blocked(self):
        """BLOCKED status should be recognized as terminal."""
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
            status="BLOCKED",
            blocker="VIDIQ_AUTH_REQUIRED",
        )

        assert run.is_terminal is True

    def test_blocker_validation_on_save(self, tmp_path):
        """Save should reject invalid blocker codes."""
        store = AnalysisRunStore(str(tmp_path))
        run = AnalysisRun(
            youtube_video_id="test_vid",
            internal_video_id=str(uuid4()),
            source="youtube",
            status="BLOCKED",
            blocker="INVALID_BLOCKER",
        )

        with pytest.raises(ValueError, match="Invalid AnalysisRun blocker"):
            store.save(run)

    def test_valid_blockers_can_be_saved(self, tmp_path):
        """All valid blockers should be saveable."""
        store = AnalysisRunStore(str(tmp_path))
        valid_blockers = [
            "VIDIQ_AUTH_REQUIRED",
            "VIDIQ_CREDIT_APPROVAL_REQUIRED",
            "VIDIQ_CREDITS_INSUFFICIENT",
            "PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE",
            "VIDIQ_RUNTIME_INTEGRATION_REQUIRED",
        ]

        for blocker in valid_blockers:
            run = AnalysisRun(
                youtube_video_id=f"test_vid_{blocker}",
                internal_video_id=str(uuid4()),
                source="youtube",
                status="BLOCKED",
                blocker=blocker,
            )
            store.save(run)

            loaded = store.get(run.youtube_video_id, run.run_id)
            assert loaded.status == "BLOCKED"
            assert loaded.blocker == blocker
