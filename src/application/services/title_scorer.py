"""Title scoring service for SEO MAX optimization level.

Calculates comprehensive title quality scores based on multisource evidence:
- Keyword integration (search volume, competition)
- Narrative alignment (content match)
- Trending video patterns
- Timeline evidence (action/tension quality)
- Niche-specific patterns (game name, platform, context)
"""

from typing import Any


class TitleScorer:
    """Score title candidates using multisource evidence."""

    # Constants for scoring
    MIN_TITLE_LENGTH = 40
    MAX_TITLE_LENGTH = 65
    IDEAL_TITLE_LENGTH = 55

    # Weights for multisource evidence
    KEYWORD_WEIGHT = 0.30  # Search opportunity
    NARRATIVE_WEIGHT = 0.25  # Content match
    TRENDING_WEIGHT = 0.20  # Trend alignment
    TIMELINE_WEIGHT = 0.15  # Retention quality
    STRUCTURE_WEIGHT = 0.10  # Format/readability

    def score_title_candidate(
        self,
        title: str,
        *,
        keywords: list[dict[str, Any]] | None = None,
        trending: list[dict[str, Any]] | None = None,
        narrative: str | None = None,
        timeline: list[dict[str, Any]] | None = None,
        original_title: str | None = None,
        learned_patterns: dict[str, Any] | None = None,
    ) -> dict[str, int | float]:
        """Score a single title candidate across multiple dimensions.

        Args:
            title: Title candidate to score
            keywords: List of keyword dicts with 'keyword' and 'volume' fields
            trending: List of trending video dicts with 'title' field
            narrative: Video narrative/description text
            timeline: List of timeline segments with retention scores
            original_title: Original video title for comparison
            learned_patterns: Optional output of
                src.application.services.niche_pattern_analyzer.analyze() (the
                channel's own learned correlations). When None/empty (default), scoring
                is 100% unchanged from the base multisource score. When provided, it
                contributes a bounded ±5-point PRIOR (a signal, not a rule) layered on
                top of the weighted base score — it never overrides the multisource
                evidence by more than that cap.

        Returns:
            Dict with component scores and final TITLE_SCORE (0-100)
        """
        if not title or not isinstance(title, str):
            return {
                "SEARCH_SCORE": 0,
                "NARRATIVE_ALIGNMENT": 0,
                "TREND_ALIGNMENT": 0,
                "RETENTION_QUALITY": 0,
                "STRUCTURE_QUALITY": 0,
                "TITLE_SCORE": 0,
            }

        keywords = keywords or []
        trending = trending or []
        timeline = timeline or []

        # Component scores (0-100)
        search_score = self._score_keyword_integration(title, keywords)
        narrative_score = self._score_narrative_alignment(title, narrative)
        trend_score = self._score_trending_alignment(title, trending)
        retention_score = self._score_timeline_retention(title, timeline)
        structure_score = self._score_structure_quality(title)

        # Weighted composite score
        final_score: float = round(
            (search_score * self.KEYWORD_WEIGHT)
            + (narrative_score * self.NARRATIVE_WEIGHT)
            + (trend_score * self.TRENDING_WEIGHT)
            + (retention_score * self.TIMELINE_WEIGHT)
            + (structure_score * self.STRUCTURE_WEIGHT)
        )

        # Bounded prior from learned channel patterns (signal, not a rule): at most
        # ±5 points, applied only when learned_patterns is a non-empty dict with
        # usable OK-status data from niche_pattern_analyzer.analyze(). Fully
        # backward-compatible no-op when learned_patterns is None/{} (default).
        final_score += self._learned_patterns_prior(title, learned_patterns)

        return {
            "SEARCH_SCORE": search_score,
            "NARRATIVE_ALIGNMENT": narrative_score,
            "TREND_ALIGNMENT": trend_score,
            "RETENTION_QUALITY": retention_score,
            "STRUCTURE_QUALITY": structure_score,
            "TITLE_SCORE": min(100, max(0, final_score)),  # Clamp 0-100
        }

    @staticmethod
    def _learned_patterns_prior(title: str, learned_patterns: dict[str, Any] | None) -> float:
        """Compute a bounded (±5) prior adjustment from learned_patterns, the output
        shape produced by src.application.services.niche_pattern_analyzer.analyze():
        {'status': 'OK'|'INSUFFICIENT_DATA', 'ctr_by_title_length': {'short'|'medium'
        |'long': float}, 'ctr_by_title_has_number': {'true'|'false': float}, ...}.

        Rule: for each available signal (title-length bucket, has-number bucket),
        compare this title's bucket CTR against the other bucket(s)' CTR. If this
        title's bucket is the best performing, add a small bonus; if worst, apply a
        small penalty. Sum is capped to [-5, +5]. This is a soft prior only — it can
        never override the base multisource score by more than 5 points either way.
        """
        if not learned_patterns or learned_patterns.get("status") != "OK":
            return 0.0

        adjustment = 0.0

        ctr_by_length = learned_patterns.get("ctr_by_title_length") or {}
        if len(ctr_by_length) >= 2:
            title_len = len(title)
            if title_len <= 40:
                bucket = "short"
            elif title_len <= 60:
                bucket = "medium"
            else:
                bucket = "long"
            bucket_ctr = ctr_by_length.get(bucket)
            if bucket_ctr is not None:
                other_ctrs = [v for k, v in ctr_by_length.items() if k != bucket and v is not None]
                if other_ctrs:
                    avg_other = sum(other_ctrs) / len(other_ctrs)
                    if bucket_ctr > avg_other:
                        adjustment += 2.5
                    elif bucket_ctr < avg_other:
                        adjustment -= 2.5

        ctr_by_number = learned_patterns.get("ctr_by_title_has_number") or {}
        if len(ctr_by_number) >= 2:
            has_digit = any(c.isdigit() for c in title)
            bucket_key = "true" if has_digit else "false"
            bucket_ctr = ctr_by_number.get(bucket_key)
            other_key = "false" if has_digit else "true"
            other_ctr = ctr_by_number.get(other_key)
            if bucket_ctr is not None and other_ctr is not None:
                if bucket_ctr > other_ctr:
                    adjustment += 2.5
                elif bucket_ctr < other_ctr:
                    adjustment -= 2.5

        return max(-5.0, min(5.0, adjustment))

    def _score_keyword_integration(self, title: str, keywords: list[dict[str, Any]]) -> int:
        """Score how well keywords are integrated in the title.

        Factors:
        - Presence of high-volume keywords
        - Early placement (first 40 chars = mobile view)
        - Competition metrics
        """
        if not keywords:
            return 50  # Neutral score if no keywords available

        title_lower = title.lower()
        score = 0.0
        keyword_count = len(keywords)

        # Check for top keywords in title
        top_keywords = keywords[:5]  # Consider top 5 keywords
        matched = 0
        for kw_dict in top_keywords:
            keyword = str(kw_dict.get("keyword", "")).lower()
            if not keyword:
                continue
            if keyword in title_lower:
                matched += 1
                # Bonus for early placement (first 40 chars)
                if title_lower.index(keyword) < 40:
                    score += 25  # High reward for mobile-visible placement
                else:
                    score += 15  # Standard reward for presence

        # Average the keyword presence score
        if keyword_count > 0:
            base_score = min(100.0, (matched / min(3, keyword_count)) * 75)
            score = min(100.0, score + base_score)
        else:
            score = min(100.0, score + 50)

        return int(min(100.0, score))

    def _score_narrative_alignment(self, title: str, narrative: str | None) -> int:
        """Score how well title reflects the video narrative.

        Factors:
        - Semantic similarity (word overlap)
        - Subject relevance
        - Emotional tone alignment
        """
        if not narrative:
            return 50  # Neutral if no narrative

        narrative_lower = str(narrative).lower()
        title_lower = title.lower()

        # Extract key terms from narrative (first 100 chars, split on punctuation)
        narrative_terms = {
            term.strip()
            for term in narrative_lower.replace(".", " ").replace(",", " ").split()
            if len(term) > 3
        }

        # Count how many narrative terms appear in title
        title_terms = set(title_lower.split())
        overlap = len(narrative_terms & title_terms)

        # Score based on overlap ratio
        if not narrative_terms:
            return 60
        overlap_ratio = overlap / min(len(narrative_terms), 10)
        return min(100, int(60 + (overlap_ratio * 40)))

    def _score_trending_alignment(self, title: str, trending: list[dict[str, Any]]) -> int:
        """Score alignment with trending videos.

        Factors:
        - Presence of trending video titles/keywords
        - Pattern matching (e.g., "game name: hook" pattern)
        - Relevance to popular content
        """
        if not trending:
            return 50  # Neutral without trending data

        title_lower = title.lower()
        score = 50.0  # Base score

        # Check for common trending patterns
        trending_titles = [str(t.get("title", "")).lower() for t in trending[:5]]

        # Extract key terms from trending titles
        trending_terms = set()
        for t_title in trending_titles:
            words = {w.strip() for w in t_title.replace(":", " ").split() if len(w) > 3}
            trending_terms.update(words)

        # Count term overlap
        title_words = set(title_lower.split())
        overlap = len(trending_terms & title_words)

        # Bonus for common patterns (game: hook, etc)
        if ":" in title:
            score += 10
        if "(" in title and ")" in title:
            score += 8  # Pattern like "Game: Hook (context)"

        # Add overlap bonus
        if trending_terms:
            overlap_bonus = min(20.0, (overlap / len(trending_terms)) * 20)
            score += overlap_bonus

        return int(min(100.0, score))

    def _score_timeline_retention(self, title: str, timeline: list[dict[str, Any]]) -> int:
        """Score alignment with high-retention timeline segments.

        Factors:
        - Presence of action/tension keywords
        - Match with kept segments
        - Excitement level implied by title
        """
        if not timeline:
            return 50  # Neutral without timeline

        # Extract high-value segments
        high_value_segments = [
            s
            for s in timeline
            if s.get("decision") == "KEEP" and s.get("retention_risk") in ("LOW", "MEDIUM")
        ]

        if not high_value_segments:
            return 50

        # Keywords indicating high retention
        action_keywords = {
            "combat",
            "fight",
            "battle",
            "action",
            "intense",
            "explosive",
            "raid",
            "assault",
            "confronto",
            "combate",
            "confrontação",
            "luta",
            "tiroteio",
            "explosivo",
        }

        title_lower = title.lower()
        score = 50

        # Check for action/tension keywords
        action_count = sum(1 for kw in action_keywords if kw in title_lower)
        score += min(25, action_count * 8)

        # Check for exclamation/urgency markers
        if "!" in title or "???" in title or "..." in title:
            score += 10

        # Check for climactic keywords
        climax_keywords = {"final", "ultimate", "best", "top", "impossible"}
        climax_count = sum(1 for kw in climax_keywords if kw in title_lower)
        score += min(15, climax_count * 5)

        return min(100, score)

    def _score_structure_quality(self, title: str) -> int:
        """Score the structural quality and readability of the title.

        Factors:
        - Length within ideal range (40-65 chars)
        - Proper capitalization
        - Punctuation usage (not excessive)
        - Bracket/parenthesis patterns for context
        - No redundancy
        """
        score = 60  # Base score

        # Length scoring (optimal 40-65 chars)
        title_length = len(title)
        if self.MIN_TITLE_LENGTH <= title_length <= self.MAX_TITLE_LENGTH:
            score += 25  # Perfect length
        elif 35 <= title_length <= 70:
            score += 15  # Acceptable range
        elif 20 <= title_length <= 80:
            score += 5  # Tolerable but not ideal
        else:
            score -= 10  # Too short or too long

        # Capitalization check (should be Title Case or CAPS for acronyms)
        has_upper = any(c.isupper() for c in title)
        if has_upper:
            score += 8

        # Emoji usage (limit 1-2)
        emoji_count = sum(1 for c in title if ord(c) > 127)
        if 0 <= emoji_count <= 2:
            score += 5
        elif emoji_count > 2:
            score -= 5

        # Bracket pattern check (good: one set of brackets at end)
        bracket_count = title.count("(") + title.count("[")
        if bracket_count == 1 and title.endswith(")"):
            score += 8
        elif bracket_count > 2:
            score -= 5

        # Avoid excessive punctuation
        punctuation = "!?#@$%"
        punct_count = sum(title.count(p) for p in punctuation)
        if punct_count > 3:
            score -= 5

        # No vertical bar (|) overuse
        pipe_count = title.count("|")
        if pipe_count > 2:
            score -= 5

        return min(100, max(0, score))

    def rank_candidates(
        self,
        candidates: list[dict[str, Any]],
        *,
        keywords: list[dict[str, Any]] | None = None,
        trending: list[dict[str, Any]] | None = None,
        narrative: str | None = None,
        timeline: list[dict[str, Any]] | None = None,
        learned_patterns: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Rank multiple title candidates and return sorted by score.

        Args:
            candidates: List of dicts with 'title' key
            keywords, trending, narrative, timeline: Evidence for scoring

        Returns:
            List of dicts with 'title', 'score', and all component scores
        """
        ranked = []
        for candidate_dict in candidates:
            title = candidate_dict.get("title", "")
            if not title:
                continue

            scores = self.score_title_candidate(
                title,
                keywords=keywords,
                trending=trending,
                narrative=narrative,
                timeline=timeline,
                learned_patterns=learned_patterns,
            )

            ranked.append(
                {
                    "title": title,
                    "score": scores.get("TITLE_SCORE", 0),
                    "details": scores,
                }
            )

        # Sort by score descending
        ranked.sort(key=lambda x: x["score"], reverse=True)
        return ranked
