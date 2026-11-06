"""Tests for ensemble min mode in fallback.py."""

import asyncio
from typing import Any

import pytest

from src.application.ports.vision_provider import VisionProvider
from src.infrastructure.ai.fallback import EnsembleVisionJudge


class MockVisionProvider(VisionProvider):
    """Mock vision provider for testing."""

    def __init__(self, name: str, verdict: dict[str, Any]):
        self.name = name
        self.verdict = verdict

    async def analyze_images(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int = 800
    ) -> dict[str, Any]:
        return self.verdict


class TestEnsembleMinMode:
    """Test EnsembleVisionJudge with mode='min'."""

    @pytest.mark.asyncio
    async def test_min_mode_selects_minimum(self):
        """Mode 'min' should select minimum numeric values."""
        provider1 = MockVisionProvider("provider1", {"clarity": 5, "hook": 4})
        provider2 = MockVisionProvider("provider2", {"clarity": 3, "hook": 4})

        judge = EnsembleVisionJudge([provider1, provider2], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["clarity"] == 3  # min(5, 3)
        assert result["hook"] == 4  # min(4, 4)

    @pytest.mark.asyncio
    async def test_min_mode_all_verdicts_have_field(self):
        """Min is only applied if all verdicts have the field."""
        provider1 = MockVisionProvider("provider1", {"clarity": 5, "hook": 4, "risk": 2})
        provider2 = MockVisionProvider("provider2", {"clarity": 3, "hook": 4})  # No 'risk'

        judge = EnsembleVisionJudge([provider1, provider2], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["clarity"] == 3
        assert result["hook"] == 4
        # 'risk' should still be present from first verdict, but not averaged
        assert result["risk"] == 2

    @pytest.mark.asyncio
    async def test_min_mode_with_floats(self):
        """Min mode works with float values."""
        provider1 = MockVisionProvider("provider1", {"score": 4.5})
        provider2 = MockVisionProvider("provider2", {"score": 3.2})

        judge = EnsembleVisionJudge([provider1, provider2], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["score"] == 3.2

    @pytest.mark.asyncio
    async def test_min_mode_ignores_non_numeric(self):
        """Min mode ignores non-numeric fields."""
        provider1 = MockVisionProvider("provider1", {"clarity": 5, "note": "test1"})
        provider2 = MockVisionProvider("provider2", {"clarity": 3, "note": "test2"})

        judge = EnsembleVisionJudge([provider1, provider2], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["clarity"] == 3
        assert result["note"] == "test1"  # Keeps first verdict's value

    @pytest.mark.asyncio
    async def test_min_mode_ignores_booleans(self):
        """Min mode ignores boolean fields (not numeric for aggregation)."""
        provider1 = MockVisionProvider("provider1", {"score": 5, "passed": True})
        provider2 = MockVisionProvider("provider2", {"score": 3, "passed": False})

        judge = EnsembleVisionJudge([provider1, provider2], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["score"] == 3
        assert result["passed"] is True  # Not aggregated, keeps first

    @pytest.mark.asyncio
    async def test_min_mode_empty_verdicts(self):
        """Min mode returns empty dict if no verdicts succeed."""
        provider1 = MockVisionProvider("provider1", {})
        provider2 = MockVisionProvider("provider2", {})

        judge = EnsembleVisionJudge([provider1, provider2], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result == {}

    @pytest.mark.asyncio
    async def test_first_mode_unchanged(self):
        """Mode 'first' should still return first verdict unchanged."""
        provider1 = MockVisionProvider("provider1", {"clarity": 5, "hook": 4})
        provider2 = MockVisionProvider("provider2", {"clarity": 3, "hook": 4})

        judge = EnsembleVisionJudge([provider1, provider2], mode="first")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["clarity"] == 5
        assert result["hook"] == 4

    @pytest.mark.asyncio
    async def test_all_mode_unchanged(self):
        """Mode 'all' should still average numeric values (not min)."""
        provider1 = MockVisionProvider("provider1", {"clarity": 5, "hook": 4})
        provider2 = MockVisionProvider("provider2", {"clarity": 3, "hook": 4})

        judge = EnsembleVisionJudge([provider1, provider2], mode="all")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["clarity"] == 4.0  # average of 5 and 3
        assert result["hook"] == 4.0

    @pytest.mark.asyncio
    async def test_min_mode_three_providers(self):
        """Min mode works with more than 2 providers."""
        provider1 = MockVisionProvider("provider1", {"clarity": 5, "hook": 5})
        provider2 = MockVisionProvider("provider2", {"clarity": 3, "hook": 4})
        provider3 = MockVisionProvider("provider3", {"clarity": 4, "hook": 2})

        judge = EnsembleVisionJudge([provider1, provider2, provider3], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["clarity"] == 3  # min(5, 3, 4)
        assert result["hook"] == 2  # min(5, 4, 2)

    @pytest.mark.asyncio
    async def test_min_mode_with_zero_values(self):
        """Min mode handles zero values correctly."""
        provider1 = MockVisionProvider("provider1", {"clarity": 5})
        provider2 = MockVisionProvider("provider2", {"clarity": 0})

        judge = EnsembleVisionJudge([provider1, provider2], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["clarity"] == 0  # min(5, 0) = 0

    @pytest.mark.asyncio
    async def test_min_mode_with_negative_values(self):
        """Min mode handles negative values correctly."""
        provider1 = MockVisionProvider("provider1", {"score": 5})
        provider2 = MockVisionProvider("provider2", {"score": -3})

        judge = EnsembleVisionJudge([provider1, provider2], mode="min")
        result = await judge.analyze_images([], "test", max_tokens=800)

        assert result["score"] == -3  # min(5, -3) = -3
