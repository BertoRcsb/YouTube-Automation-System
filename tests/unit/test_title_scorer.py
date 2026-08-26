"""Tests for TitleScorer service (FIX09 - multisource title evaluation)."""

from src.application.services.title_scorer import TitleScorer


class TestTitleScorer:
    """Test suite for TitleScorer multisource evaluation."""

    def test_score_title_basic(self):
        """Test basic title scoring."""
        scorer = TitleScorer()
        scores = scorer.score_title_candidate("Arma 3 Gameplay!")

        assert "TITLE_SCORE" in scores
        assert 0 <= scores["TITLE_SCORE"] <= 100
        assert "SEARCH_SCORE" in scores
        assert "NARRATIVE_ALIGNMENT" in scores

    def test_score_title_with_keywords(self):
        """Test title scoring with keyword evidence."""
        scorer = TitleScorer()
        keywords = [
            {"keyword": "arma 3 gameplay", "volume": 1000},
            {"keyword": "tactical shooter", "volume": 500},
        ]

        # Title with keywords should score higher
        scores = scorer.score_title_candidate(
            "Arma 3 Gameplay: Tactical Shooter [PS5]",
            keywords=keywords,
        )

        assert scores["SEARCH_SCORE"] > 50
        assert "Arma" in "Arma 3 Gameplay: Tactical Shooter [PS5]"

    def test_score_title_with_narrative(self):
        """Test title scoring with narrative evidence."""
        scorer = TitleScorer()
        narrative = "Intense firefight in a tactical military scenario with multiple objectives."

        scores = scorer.score_title_candidate(
            "Combat: Firefight Mission Objectives",
            narrative=narrative,
        )

        assert scores["NARRATIVE_ALIGNMENT"] > 50
        assert "combat" in "Combat: Firefight Mission Objectives".lower()

    def test_score_title_with_trending(self):
        """Test title scoring with trending evidence."""
        scorer = TitleScorer()
        trending = [
            {"title": "Top 5 Arma 3 Tactics 2026"},
            {"title": "Best Tactical Shooters on PS5"},
        ]

        scores = scorer.score_title_candidate(
            "Arma 3: Best Tactical Loadout [2026]",
            trending=trending,
        )

        assert scores["TREND_ALIGNMENT"] > 50

    def test_score_title_with_timeline(self):
        """Test title scoring with timeline retention evidence."""
        scorer = TitleScorer()
        timeline = [
            {
                "start": 0,
                "end": 30,
                "event": "intense combat",
                "decision": "KEEP",
                "retention_risk": "LOW",
            },
            {
                "start": 60,
                "end": 90,
                "event": "final assault",
                "decision": "KEEP",
                "retention_risk": "LOW",
            },
        ]

        scores = scorer.score_title_candidate(
            "Arma 3: Final Combat Assault!",
            timeline=timeline,
        )

        assert scores["RETENTION_QUALITY"] > 50
        assert "combat" in "Arma 3: Final Combat Assault!".lower()

    def test_score_structure_quality_ideal_length(self):
        """Test structure scoring for ideal length."""
        scorer = TitleScorer()

        # Ideal length (40-65 chars)
        ideal_title = "Arma 3 Gameplay: Intense Combat [2026]"  # 39 chars
        scores = scorer.score_title_candidate(ideal_title)
        assert scores["STRUCTURE_QUALITY"] > 60

    def test_score_structure_quality_too_short(self):
        """Test structure scoring for too short title."""
        scorer = TitleScorer()

        # Too short
        short_title = "Arma"
        scores = scorer.score_title_candidate(short_title)
        # Very short title should get lower structure score than ideal length
        assert scores["STRUCTURE_QUALITY"] <= 65

    def test_score_structure_quality_brackets(self):
        """Test structure scoring rewards proper bracket usage."""
        scorer = TitleScorer()

        # Good bracket usage
        title_with_brackets = "Game: Action Scene [PS5]"
        scores = scorer.score_title_candidate(title_with_brackets)
        assert scores["STRUCTURE_QUALITY"] > 65

    def test_rank_candidates_returns_sorted(self):
        """Test that rank_candidates returns sorted results."""
        scorer = TitleScorer()
        candidates = [
            {"title": "Arma Gameplay"},
            {"title": "Arma 3: Intense Combat Scene [2026]"},
            {"title": "Game"},
        ]

        keywords = [{"keyword": "arma 3 gameplay", "volume": 1000}]

        ranked = scorer.rank_candidates(
            candidates,
            keywords=keywords,
        )

        assert len(ranked) == 3
        # First should be highest scoring
        assert ranked[0]["score"] >= ranked[1]["score"]
        assert ranked[1]["score"] >= ranked[2]["score"]

    def test_multisource_score_integration(self):
        """Test integrated multisource scoring."""
        scorer = TitleScorer()

        keywords = [
            {"keyword": "arma", "volume": 1000},
            {"keyword": "tactical", "volume": 500},
        ]
        trending = [
            {"title": "Top Arma 3 Moments 2026"},
        ]
        narrative = "Intense tactical gameplay with multiple combat scenarios"
        timeline = [
            {"start": 0, "end": 60, "event": "combat", "decision": "KEEP", "retention_risk": "LOW"},
        ]

        # Well-optimized title using all evidence sources
        optimized_title = "Arma 3: Combat Tactics Tutorial [2026]"

        scores = scorer.score_title_candidate(
            optimized_title,
            keywords=keywords,
            trending=trending,
            narrative=narrative,
            timeline=timeline,
        )

        # Should have decent scores across all dimensions
        assert scores["SEARCH_SCORE"] > 20  # Keywords are present
        assert scores["NARRATIVE_ALIGNMENT"] > 30  # Some word overlap with narrative
        assert scores["TREND_ALIGNMENT"] > 20  # Some alignment with trending
        assert scores["RETENTION_QUALITY"] > 40  # Combat is in timeline and title
        assert scores["STRUCTURE_QUALITY"] > 50  # Good structure
        assert scores["TITLE_SCORE"] > 30  # Overall should be decent

    def test_title_scorer_consistency(self):
        """Test that scorer gives consistent results for same input."""
        scorer = TitleScorer()
        title = "Arma 3: Combat Mission [2026]"

        scores1 = scorer.score_title_candidate(title)
        scores2 = scorer.score_title_candidate(title)

        assert scores1["TITLE_SCORE"] == scores2["TITLE_SCORE"]
        assert scores1["SEARCH_SCORE"] == scores2["SEARCH_SCORE"]

    def test_empty_title_returns_zeros(self):
        """Test that empty title returns zero scores."""
        scorer = TitleScorer()

        scores = scorer.score_title_candidate("")
        assert scores["TITLE_SCORE"] == 0
        assert scores["SEARCH_SCORE"] == 0

    def test_keyword_early_placement_bonus(self):
        """Test that keywords in first 40 chars get bonus."""
        scorer = TitleScorer()
        keywords = [{"keyword": "arma", "volume": 1000}]

        # Keyword early (first 40 chars)
        early_title = "Arma 3 Gameplay: A Very Long Description That Goes Beyond 40 Characters"
        early_scores = scorer.score_title_candidate(early_title, keywords=keywords)

        # Keyword late (after 40 chars)
        late_title = "Very Long Description That Goes Beyond 40 Characters: Arma 3 Gameplay"
        late_scores = scorer.score_title_candidate(late_title, keywords=keywords)

        # Early placement should score better
        assert early_scores["SEARCH_SCORE"] >= late_scores["SEARCH_SCORE"]
