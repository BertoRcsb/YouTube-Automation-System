from src.domain.entities.seo_analysis import SeoAnalysis
from src.domain.value_objects.seo_score import SeoScore


class SeoScoringService:
    """Calculate SEO score based on analysis components."""

    MIN_TITLE_LENGTH = 30
    MAX_TITLE_LENGTH = 60
    MIN_DESCRIPTION_LENGTH = 150
    MAX_DESCRIPTION_LENGTH = 5000
    OPTIMAL_TAG_COUNT = 15

    @staticmethod
    def calculate_score(analysis: SeoAnalysis) -> SeoScore:
        """Calculate overall SEO score."""
        score = 0.0

        score += SeoScoringService._score_title(analysis.title.value)
        score += SeoScoringService._score_description(analysis.description)
        score += SeoScoringService._score_tags(analysis.tags)
        score += SeoScoringService._score_keywords(analysis.keywords)

        return SeoScore(min(100.0, score))

    @staticmethod
    def _score_title(title: str) -> float:
        """Score title quality (0-25 points)."""
        score = 0.0
        length = len(title)

        if SeoScoringService.MIN_TITLE_LENGTH <= length <= SeoScoringService.MAX_TITLE_LENGTH:
            score += 15.0

        if length < SeoScoringService.MIN_TITLE_LENGTH:
            score += length / SeoScoringService.MIN_TITLE_LENGTH * 7.5

        if any(keyword in title.lower() for keyword in ["parte", "episódio", "ep"]):
            score += 10.0

        return min(25.0, score)

    @staticmethod
    def _score_description(description: str) -> float:
        """Score description quality (0-25 points)."""
        score = 0.0
        length = len(description)

        if length >= SeoScoringService.MIN_DESCRIPTION_LENGTH:
            score += 15.0

        if length > SeoScoringService.MAX_DESCRIPTION_LENGTH:
            score += 0.0
        else:
            score += min(10.0, length / SeoScoringService.MIN_DESCRIPTION_LENGTH * 10)

        if "\n" in description:
            score += 5.0

        return min(25.0, score)

    @staticmethod
    def _score_tags(tags) -> float:
        """Score tags (0-25 points)."""
        score = 0.0
        tag_count = len(tags)

        if 5 <= tag_count <= SeoScoringService.OPTIMAL_TAG_COUNT:
            score += 15.0
        elif tag_count > SeoScoringService.OPTIMAL_TAG_COUNT:
            score += 10.0
        elif tag_count > 0:
            score += tag_count / 5 * 10

        return min(25.0, score)

    @staticmethod
    def _score_keywords(keywords: list[str]) -> float:
        """Score keywords (0-25 points)."""
        score = 0.0

        if len(keywords) >= 5:
            score += 20.0
        elif keywords:
            score += len(keywords) / 5 * 20

        return min(25.0, score)
