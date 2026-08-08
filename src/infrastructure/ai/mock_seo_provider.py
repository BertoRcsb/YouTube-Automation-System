import re
import structlog

from src.application.ports.seo_provider import SeoGenerationResult, SeoProvider

logger = structlog.get_logger(__name__)


class MockSeoProvider:
    """Mock SEO provider for development."""

    async def generate_seo(
        self,
        title: str,
        transcript: str,
        metadata: dict,
        analysis: dict | None = None,
    ) -> SeoGenerationResult:
        """Generate SEO metadata using keyword analysis."""
        logger.info("seo_generation_start", title=title)

        game = metadata.get("game", "").lower()
        description = metadata.get("description", "")

        # Extract keywords from title and transcript
        keywords = self._extract_keywords(title, transcript, game)

        # Generate title candidates
        title_candidates = self._generate_titles(title, keywords, game)

        # Generate description
        generated_description = self._generate_description(
            title, transcript, keywords, metadata
        )

        # Generate tags
        tags = self._generate_tags(keywords, game)

        # Generate hashtags
        hashtags = self._generate_hashtags(keywords, game)

        # Determine search intent
        search_intent = self._determine_intent(title, transcript)

        # Calculate SEO score
        seo_score = self._calculate_seo_score(
            title_candidates[0] if title_candidates else title,
            generated_description,
            tags,
            keywords,
        )

        # Analyze competition
        competition_info = await self.analyze_competition(keywords, game)

        # Generate recommendations
        recommendations = self._generate_recommendations(
            seo_score, game, keywords
        )

        logger.info(
            "seo_generation_complete",
            seo_score=seo_score,
            keywords_count=len(keywords),
            tags_count=len(tags),
        )

        return SeoGenerationResult(
            title_candidates=title_candidates,
            description=generated_description,
            tags=tags,
            hashtags=hashtags,
            keywords=keywords,
            search_intent=search_intent,
            seo_score=seo_score,
            competition_info=competition_info,
            recommendations=recommendations,
        )

    async def analyze_competition(
        self,
        keywords: list[str],
        game: str | None = None,
    ) -> dict:
        """Analyze competition for keywords."""
        return {
            "difficulty": "medium",
            "search_volume": len(keywords) * 1000,
            "cpc": 0.50,
            "trending": any(k in ["viral", "trending", "new"] for k in keywords),
            "seasonality": "stable",
        }

    @staticmethod
    def _extract_keywords(title: str, transcript: str, game: str) -> list[str]:
        """Extract keywords from content."""
        keywords = set()

        # Game-specific keywords
        if game:
            keywords.add(game)
            keywords.update(game.split())

        # Title keywords
        words = title.lower().split()
        for word in words:
            if len(word) > 3:
                keywords.add(word)

        # Transcript keywords (first 20 words that are long enough)
        transcript_words = transcript.lower().split()
        for word in transcript_words[:50]:
            clean_word = re.sub(r"[^\w]", "", word)
            if len(clean_word) > 4:
                keywords.add(clean_word)

        # Common gaming keywords
        gaming_keywords = [
            "gameplay",
            "highlights",
            "moments",
            "best plays",
            "clutch",
            "epic",
        ]
        keywords.update(gaming_keywords)

        return sorted(list(keywords))[:15]

    @staticmethod
    def _generate_titles(title: str, keywords: list[str], game: str) -> list[str]:
        """Generate title candidates."""
        candidates = []

        # Keep original
        candidates.append(title[:60])

        # Add main keyword at start
        if keywords:
            main_kw = keywords[0]
            if main_kw not in title.lower():
                candidates.append(f"{main_kw.title()} - {title[:50]}")

        # Add "Best of" variant
        candidates.append(f"Best {game.title() if game else 'Gaming'} Moments - {title[:35]}")

        # Add "Epic" variant
        candidates.append(f"Epic {title[:45]} | {game.title() if game else 'Gameplay'}")

        # Add "Highlights" variant
        candidates.append(f"{title[:50]} Highlights & Best Moments")

        return [t[:60] for t in candidates][:5]

    @staticmethod
    def _generate_description(
        title: str, transcript: str, keywords: list[str], metadata: dict
    ) -> str:
        """Generate optimized description."""
        game = metadata.get("game", "")
        duration = metadata.get("duration_seconds", 0)

        parts = []

        # Hook
        parts.append(
            f"Watch {title}! In this video, we showcase incredible moments and gameplay."
        )
        parts.append("")

        # Content description
        if transcript:
            first_sentence = transcript.split(".")[0]
            parts.append(f"{first_sentence}.")
        parts.append("")

        # Keywords
        if keywords:
            parts.append(f"🎮 Topics: {', '.join(keywords[:5])}")
        parts.append("")

        # Engagement CTA
        parts.append("👍 Like and subscribe for more amazing content!")
        parts.append("📺 Turn on notifications so you don't miss uploads")
        parts.append("")

        # Video info
        minutes = int(duration // 60)
        if minutes > 0:
            parts.append(f"⏱️ Video Length: {minutes} minutes")
        if game:
            parts.append(f"🎯 Game: {game}")
        parts.append("")

        # Timestamps for chapters
        parts.append("⏰ Timestamps:")
        parts.append("0:00 - Intro")
        parts.append("0:30 - Main Content")
        if minutes > 5:
            parts.append(f"{minutes//2}:00 - Peak Moments")
        parts.append(f"{minutes}:00 - Outro")

        return "\n".join(parts)

    @staticmethod
    def _generate_tags(keywords: list[str], game: str) -> list[str]:
        """Generate tags from keywords."""
        tags = set()

        # Add keywords as tags
        tags.update(keywords)

        # Add game-specific tags
        if game:
            tags.add(game)
            if "arma" in game.lower():
                tags.update(["tactical", "strategy", "multiplayer", "pvp"])
            elif "racing" in game.lower():
                tags.update(["racing", "competitive", "cars", "speed"])
            elif "fps" in game.lower():
                tags.update(["fps", "shooter", "combat"])

        # Add generic gaming tags
        tags.update(
            [
                "gaming",
                "gameplay",
                "highlights",
                "moments",
                "gaming channel",
            ]
        )

        return sorted(list(tags))[:30]

    @staticmethod
    def _generate_hashtags(keywords: list[str], game: str) -> list[str]:
        """Generate hashtags."""
        hashtags = set()

        # Top keywords as hashtags
        for kw in keywords[:5]:
            hashtags.add(f"#{kw.replace(' ', '')}")

        # Game hashtag
        if game:
            hashtags.add(f"#{game.replace(' ', '')}")

        # Generic hashtags
        hashtags.update(
            [
                "#gaming",
                "#gameplay",
                "#gamingcommunity",
                "#twitch",
                "#youtube",
                "#gamingmoments",
                "#highlights",
            ]
        )

        return sorted(list(hashtags))[:10]

    @staticmethod
    def _determine_intent(title: str, transcript: str) -> str:
        """Determine search intent."""
        content = (title + " " + transcript).lower()

        if any(w in content for w in ["how to", "tutorial", "guide", "tips"]):
            return "informational"
        elif any(w in content for w in ["best", "top", "epic", "amazing"]):
            return "entertainment"
        elif any(w in content for w in ["vs", "versus", "comparison"]):
            return "comparison"
        else:
            return "entertainment"

    @staticmethod
    def _calculate_seo_score(
        title: str, description: str, tags: list[str], keywords: list[str]
    ) -> float:
        """Calculate overall SEO score."""
        score = 0.0

        # Title quality (25 points)
        if 30 <= len(title) <= 60:
            score += 15
        if any(kw in title.lower() for kw in keywords):
            score += 10

        # Description quality (25 points)
        if len(description) >= 150:
            score += 15
        if keywords and sum(1 for kw in keywords if kw in description.lower()) >= 3:
            score += 10

        # Tags (25 points)
        if 5 <= len(tags) <= 30:
            score += 15
        if keywords and any(kw in tags for kw in keywords[:3]):
            score += 10

        # Keywords (25 points)
        if len(keywords) >= 5:
            score += 25

        return min(100.0, score)

    @staticmethod
    def _generate_recommendations(
        seo_score: float, game: str, keywords: list[str]
    ) -> list[str]:
        """Generate SEO improvement recommendations."""
        recommendations = []

        if seo_score < 80:
            recommendations.append("Include primary keywords in the first 100 characters")
            recommendations.append("Add timestamps in description for better ranking")

        if len(keywords) < 5:
            recommendations.append("Research and add more relevant keywords")

        recommendations.append("Create consistent thumbnails for brand recognition")
        recommendations.append("Use calls-to-action in first 30 seconds")
        recommendations.append("Add community tab posts linking to new videos")

        if game:
            recommendations.append(f"Collaborate with other {game} creators")

        return recommendations[:5]
