"""Regression tests for ClaudeVisionProvider.analyze_video result shape.

The provider must return domain objects (KeyMoment, PacingIssue), not raw
dicts, because VideoAnalysisService.create_edit_plan_from_analysis accesses
attributes like `.timestamp.milliseconds` and `.start.milliseconds` on them.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.application.ports.ai_provider import KeyMoment, PacingIssue
from src.domain.services.video_analysis_service import VideoAnalysisService
from src.infrastructure.ai.claude_vision_provider import ClaudeVisionProvider


class FakeSecretProvider:
    async def get(self, key: str) -> str:
        return "fake-api-key"

    async def set(self, key: str, value: str) -> None:
        pass

    async def exists(self, key: str) -> bool:
        return True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_analyze_video_returns_domain_objects_not_dicts():
    provider = ClaudeVisionProvider(FakeSecretProvider())

    batch_result = {
        "scenes": [
            {
                "start_seconds": 0,
                "end_seconds": 10,
                "tension_score": 0.1,
            }
        ],
        "key_moments": [
            {
                "timestamp_seconds": 5,
                "description": "Big kill",
                "moment_type": "kill",
                "hook_strength": 0.9,
            }
        ],
        "engagement_score": 0.7,
    }

    with (
        patch.object(ClaudeVisionProvider, "_get_client", new=AsyncMock(return_value=object())),
        patch.object(
            ClaudeVisionProvider, "_analyze_frame_batch", new=AsyncMock(return_value=batch_result)
        ),
    ):
        result = await provider.analyze_video(
            transcript="some transcript",
            metadata={"video_duration_seconds": 20},
            frames_analysis={"frame_paths": ["frame_0.png"]},
        )

    assert len(result.key_moments) == 1
    assert isinstance(result.key_moments[0], KeyMoment)
    assert result.key_moments[0].timestamp.milliseconds == 5000
    assert result.key_moments[0].moment_type == "kill"

    assert len(result.pacing_issues) == 1
    assert isinstance(result.pacing_issues[0], PacingIssue)
    assert result.pacing_issues[0].start.milliseconds == 0
    assert result.pacing_issues[0].end.milliseconds == 10000


@pytest.mark.unit
@pytest.mark.asyncio
async def test_analyze_video_result_feeds_edit_plan_without_crashing():
    """The exact downstream consumer that crashed on raw dicts before the fix."""
    provider = ClaudeVisionProvider(FakeSecretProvider())

    batch_result = {
        "scenes": [{"start_seconds": 0, "end_seconds": 10, "tension_score": 0.1}],
        "key_moments": [
            {
                "timestamp_seconds": 15,
                "description": "Clutch moment",
                "moment_type": "kill",
                "hook_strength": 0.95,
            }
        ],
        "engagement_score": 0.8,
    }

    with (
        patch.object(ClaudeVisionProvider, "_get_client", new=AsyncMock(return_value=object())),
        patch.object(
            ClaudeVisionProvider, "_analyze_frame_batch", new=AsyncMock(return_value=batch_result)
        ),
    ):
        analysis = await provider.analyze_video(
            transcript="some transcript",
            metadata={"video_duration_seconds": 30},
            frames_analysis={"frame_paths": ["frame_0.png"]},
        )

    edit_plan = VideoAnalysisService.create_edit_plan_from_analysis(
        "video-id", analysis, video_duration_seconds=30.0
    )

    assert edit_plan.segments
