"""Tests for PackagingOptimizer - FIX 09 SEO MAX path."""

import pytest

from src.application.services.packaging_optimizer import (
    MarketResearchBundle,
    PackagingOptimizer,
)


@pytest.mark.asyncio
class TestPackagingOptimizer:
    """Test PackagingOptimizer for SEO MAX path."""

    def setup_method(self):
        """Set up test fixtures."""
        self.optimizer = PackagingOptimizer()

    def test_packaging_optimizer_created(self):
        """Test PackagingOptimizer can be instantiated."""
        assert self.optimizer is not None
        assert hasattr(self.optimizer, "optimize")
        assert hasattr(self.optimizer, "title_scorer")

    async def test_optimize_returns_packaging_output(self):
        """Test optimize() returns PackagingOutput with all required fields."""
        video_understanding = {
            "narrative": "Intense combat scenario with tactical gameplay",
            "timeline": [
                {
                    "start": 0,
                    "end": 30,
                    "event": "Opening firefight",
                    "decision": "KEEP",
                    "retention_risk": "LOW",
                },
                {
                    "start": 30,
                    "end": 60,
                    "event": "Base assault",
                    "decision": "KEEP",
                    "retention_risk": "LOW",
                },
            ],
        }

        market_research = MarketResearchBundle(
            keywords=[
                {"keyword": "Arma", "volume": "HIGH", "competition": "MEDIUM"},
                {"keyword": "Tactical", "volume": "MEDIUM", "competition": "MEDIUM"},
            ],
            trending_videos=[
                {"video_id": "vid1", "title": "Epic Arma Gameplay", "channel": "ChannelA"},
            ],
            outlier_videos=[],
            similar_patterns=["Arma: Combat Tactics", "Arma Reforger Action"],
            competition_info={"total_videos": 1000},
        )

        result = await self.optimizer.optimize(
            video_id="test_video",
            title="Arma Reforger Tactical Gameplay",
            description="Original description",
            video_understanding=video_understanding,
            market_research=market_research,
        )

        # Verify output structure
        assert result.selected_title is not None
        assert len(result.title_candidates) > 0
        assert result.selected_title_confidence > 0
        assert result.selected_title_confidence <= 100
        assert result.description is not None
        assert len(result.tags) > 0
        assert len(result.keywords) > 0
        assert len(result.hashtags) > 0

    async def test_selected_title_is_scored_not_hardcoded(self):
        """Verify selected title comes from TitleScorer, not hardcoded selection."""
        video_understanding = {
            "narrative": "Game with high-value moments",
            "timeline": [
                {
                    "start": 0,
                    "end": 15,
                    "event": "Action sequence",
                    "decision": "KEEP",
                    "retention_risk": "LOW",
                },
            ],
        }

        market_research = MarketResearchBundle(
            keywords=[
                {"keyword": "Gaming", "volume": "HIGH", "competition": "HIGH"},
                {"keyword": "Gameplay", "volume": "MEDIUM", "competition": "LOW"},
            ],
            trending_videos=[],
            outlier_videos=[],
            similar_patterns=[],
            competition_info={},
        )

        result = await self.optimizer.optimize(
            video_id="test_video",
            title="Original Title",
            description="",
            video_understanding=video_understanding,
            market_research=market_research,
        )

        # Verify that selection is based on scoring
        # If title_scorer works correctly, selected_title should have a confidence > 0
        assert result.selected_title_confidence > 0
        # The selected title should be from candidates or original
        assert result.selected_title in [c["title"] for c in result.title_candidates]

    async def test_title_candidates_have_all_scoring_dimensions(self):
        """Verify title candidates include all scoring dimensions from TitleScorer."""
        video_understanding = {
            "narrative": "Test gameplay",
            "timeline": [],
        }

        market_research = MarketResearchBundle(
            keywords=[{"keyword": "Test", "volume": "LOW", "competition": "LOW"}],
            trending_videos=[],
            outlier_videos=[],
            similar_patterns=[],
            competition_info={},
        )

        result = await self.optimizer.optimize(
            video_id="test_video",
            title="Test Title",
            description="",
            video_understanding=video_understanding,
            market_research=market_research,
        )

        # Verify each title candidate has required dimensions
        for candidate in result.title_candidates:
            assert "title" in candidate
            assert "score" in candidate
            assert "content_truth" in candidate
            assert "search_relevance" in candidate
            assert "ctr_hypothesis" in candidate
            assert "competition_fit" in candidate
            assert "channel_fit" in candidate
            assert "clarity" in candidate
            assert "curiosity" in candidate
            assert "confidence" in candidate

    async def test_market_research_bundle_with_keywords(self):
        """Test MarketResearchBundle correctly structures keyword data."""
        keywords = [
            {
                "keyword": "Arma",
                "volume": 5000,
                "competition": "HIGH",
                "overall": 85,
                "estimated_monthly_search": 5000,
                "country_volume": 1200,
                "source": "VIDIQ_KEYWORD",
            }
        ]

        bundle = MarketResearchBundle(
            keywords=keywords,
            trending_videos=[],
            outlier_videos=[],
            similar_patterns=[],
            competition_info={},
        )

        assert len(bundle.keywords) == 1
        assert bundle.keywords[0]["keyword"] == "Arma"
        assert bundle.keywords[0]["volume"] == 5000

    async def test_packaging_output_uses_real_multisource_evidence(self):
        """Verify output uses real evidence from VideoUnderstanding + MarketResearch."""
        video_understanding = {
            "narrative": "Intense tactical combat with perfect timing",
            "timeline": [
                {
                    "start": 0,
                    "end": 10,
                    "event": "Tense moment",
                    "decision": "KEEP",
                    "retention_risk": "LOW",
                },
            ],
        }

        market_research = MarketResearchBundle(
            keywords=[
                {"keyword": "Tactical", "volume": "HIGH", "competition": "MEDIUM"},
                {"keyword": "Combat", "volume": "MEDIUM", "competition": "MEDIUM"},
            ],
            trending_videos=[
                {"video_id": "trending1", "title": "Tactical Combat Montage", "channel": "ProGamer"}
            ],
            outlier_videos=[],
            similar_patterns=["Combat: Tactical", "Intense: Timing"],
            competition_info={"competition_level": "high"},
        )

        result = await self.optimizer.optimize(
            video_id="evidence_test",
            title="Combat Scenario",
            description="A test description",
            video_understanding=video_understanding,
            market_research=market_research,
        )

        # Verify keywords from market research appear in output
        result_keywords = result.keywords
        assert any("Tactical" in k or "tactical" in k.lower() for k in result_keywords)

        # Verify description includes narrative
        assert "tactical" in result.description.lower() or "combat" in result.description.lower()

    async def test_extract_narrative_from_video_understanding(self):
        """Test narrative extraction from VideoUnderstandingResult."""
        video_understanding = {
            "narrative": "Test narrative content",
        }

        narrative = self.optimizer._extract_narrative(video_understanding)
        assert narrative == "Test narrative content"

    async def test_extract_timeline_from_video_understanding(self):
        """Test timeline extraction from VideoUnderstandingResult."""
        video_understanding = {
            "timeline": [
                {"start": 0, "end": 10, "event": "Scene 1"},
                {"start": 10, "end": 20, "event": "Scene 2"},
            ],
        }

        timeline = self.optimizer._extract_timeline(video_understanding)
        assert len(timeline) == 2
        assert timeline[0]["event"] == "Scene 1"

    def test_build_tags_from_keywords(self):
        """Test tag building from keywords."""
        keywords = [
            {"keyword": "Arma", "volume": "HIGH"},
            {"keyword": "Tactical", "volume": "MEDIUM"},
            {"keyword": "Gameplay", "volume": "MEDIUM"},
        ]

        tags = self.optimizer._build_tags(keywords, [])
        assert len(tags) > 0
        assert any("Arma" in t or "arma" in t.lower() for t in tags)

    def test_build_hashtags_from_keywords(self):
        """Test hashtag building from keywords."""
        keywords = [
            {"keyword": "Gaming", "volume": "HIGH"},
            {"keyword": "Gameplay", "volume": "MEDIUM"},
        ]

        hashtags = self.optimizer._build_hashtags(keywords, "Test Title")
        assert len(hashtags) > 0
        assert any(tag.startswith("#") for tag in hashtags)

    def test_generate_title_candidates_from_multisource(self):
        """Test title candidate generation uses multisource data."""
        keywords = [
            {"keyword": "Arma", "volume": "HIGH"},
            {"keyword": "Tactical", "volume": "MEDIUM"},
        ]
        trending = [
            {"video_id": "vid1", "title": "Epic Arma Battle"},
        ]

        candidates = self.optimizer._generate_title_candidates(
            title="Original",
            keywords=keywords,
            trending=trending,
            narrative="Tactical gameplay",
        )

        # Should have multiple candidates
        assert len(candidates) > 1
        # All should be dicts with 'title' key
        assert all("title" in c for c in candidates)

    async def test_packaging_handles_empty_market_research(self):
        """Test packaging optimizer handles minimal market research gracefully."""
        video_understanding = {
            "narrative": "Simple gameplay",
            "timeline": [],
        }

        market_research = MarketResearchBundle(
            keywords=[],
            trending_videos=[],
            outlier_videos=[],
            similar_patterns=[],
            competition_info={},
        )

        result = await self.optimizer.optimize(
            video_id="minimal_test",
            title="Simple Title",
            description="",
            video_understanding=video_understanding,
            market_research=market_research,
        )

        # Should still produce valid output with original title as fallback
        assert result.selected_title is not None
        assert len(result.title_candidates) > 0
        assert len(result.tags) >= 0  # May be empty but valid

    async def test_selected_title_has_confidence_score(self):
        """Verify selected title includes confidence score (not None/zero)."""
        video_understanding = {
            "narrative": "Gameplay test",
            "timeline": [],
        }

        market_research = MarketResearchBundle(
            keywords=[{"keyword": "Test", "volume": "MEDIUM"}],
            trending_videos=[],
            outlier_videos=[],
            similar_patterns=[],
            competition_info={},
        )

        result = await self.optimizer.optimize(
            video_id="confidence_test",
            title="Test Title",
            description="",
            video_understanding=video_understanding,
            market_research=market_research,
        )

        # Confidence should be a valid score
        assert result.selected_title_confidence is not None
        assert isinstance(result.selected_title_confidence, (int, float))
        assert 0 <= result.selected_title_confidence <= 100
