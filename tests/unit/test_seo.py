import pytest

from src.infrastructure.ai.mock_seo_provider import MockSeoProvider


class TestMockSeoProvider:
    @pytest.mark.asyncio
    async def test_generate_seo(self):
        """Test SEO generation."""
        provider = MockSeoProvider()

        result = await provider.generate_seo(
            title="Epic Gaming Moments",
            transcript="This is a great gaming video",
            metadata={
                "title": "Epic Gaming Moments",
                "game": "arma-reforger",
                "duration_seconds": 3600,
            },
        )

        assert len(result.title_candidates) > 0
        assert len(result.description) > 0
        assert len(result.tags) > 0
        assert len(result.hashtags) > 0
        assert len(result.keywords) > 0
        assert 0 <= result.seo_score <= 100
        assert len(result.recommendations) > 0

    @pytest.mark.asyncio
    async def test_analyze_competition(self):
        """Test competition analysis."""
        provider = MockSeoProvider()

        result = await provider.analyze_competition(
            keywords=["arma", "gaming"],
            game="arma-reforger",
        )

        assert "difficulty" in result
        assert "search_volume" in result
        assert "cpc" in result
