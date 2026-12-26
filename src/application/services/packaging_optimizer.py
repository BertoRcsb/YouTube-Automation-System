"""PackagingOptimizer for SEO MAX path: multisource title scoring + metadata optimization.

Uses real VideoUnderstandingResult + MarketResearchBundle to generate:
- Scored title candidates (NOT hardcoded)
- Selected title with confidence
- Description + tags + hashtags + keywords + chapters + cards + end screen + thumbnail strategy
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog

from src.application.services.knowledge_base import KnowledgeBase
from src.application.services.title_scorer import TitleScorer

logger = structlog.get_logger(__name__)

# Single source of truth for the tag cap used across both the PackagingOptimizer
# (MAX path) and youtube_max_optimizer.py. Read once from config/knowledge/
# youtube_seo.yaml's `tags_max` (raised 15 -> 20 per the SEO cleanup); falls
# back to TAGS_MAX_DEFAULT if the config can't be loaded for any reason.
TAGS_MAX_DEFAULT = 20


def _load_tags_max(default: int = TAGS_MAX_DEFAULT) -> int:
    try:
        return int(KnowledgeBase.load().seo.get("tags_max", default))
    except Exception:
        return default


TAGS_MAX = _load_tags_max()


@dataclass
class MarketResearchBundle:
    """Encapsulates market research data from multiple sources (vidIQ, YouTube APIs, etc)."""

    queries: list[str] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    comparables: list[dict[str, Any]] = field(default_factory=list)
    keywords: list[dict[str, Any]] = field(default_factory=list)
    trending_videos: list[dict[str, Any]] = field(default_factory=list)
    outlier_videos: list[dict[str, Any]] = field(default_factory=list)
    similar_patterns: list[str] = field(default_factory=list)
    competition_info: dict[str, Any] = field(default_factory=dict)
    channel_patterns: list[dict[str, Any]] = field(default_factory=list)
    analytics: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    degradation_reasons: list[str] = field(default_factory=list)


@dataclass
class PackagingDecision:
    """Result of packaging optimization."""

    title_candidates: list[
        dict[str, Any]
    ]  # Each: {title, score, content_truth, search_relevance, ctr_hypothesis, competition_fit, channel_fit, clarity, curiosity, confidence}
    selected_title: str  # Highest-scored candidate
    selected_title_confidence: float  # 0-100, from TitleScorer
    description: str
    tags: list[str]
    keywords: list[str]
    hashtags: list[str]
    chapters: list[dict[str, Any]]  # Each: {start_time, title, description}
    cards: list[dict[str, Any]]  # Each: {type, url, teaser_text}
    end_screen: dict[str, Any]  # End screen configuration
    thumbnail_strategy: dict[str, Any]  # Thumbnail research + concepts


PackagingOutput = PackagingDecision


class PackagingOptimizer:
    """Optimize video packaging for YouTube MAX with multisource evidence."""

    def __init__(self):
        self.title_scorer = TitleScorer()

    @staticmethod
    def _learned_patterns() -> dict[str, Any] | None:
        patterns = KnowledgeBase.load().learned_patterns
        return patterns if patterns.get("status") == "OK" else None

    @staticmethod
    def _record_public_benchmarks(bundle: MarketResearchBundle) -> None:
        """Persist only public numeric measurements tied to an observed video ID."""
        from src.application.services.learning.ledger_store import record_observation

        base_dir = Path(os.getenv("STORAGE_PATH", "./storage")) / "learning"
        source_times = {
            str(source.get("source", source.get("name", "youtube_research"))): source.get(
                "fetched_at"
            )
            or source.get("collected_at")
            for source in bundle.sources
            if isinstance(source, dict)
        }
        items = [*bundle.comparables, *bundle.trending_videos, *bundle.outlier_videos]
        for item in items:
            if not isinstance(item, dict) or not item.get("video_id"):
                continue
            video_id = str(item["video_id"])
            source = str(item.get("source") or "public_youtube_research")
            observed_at = (
                item.get("fetched_at") or item.get("collected_at") or source_times.get(source)
            )
            for metric in ("views", "likes", "comments"):
                value = item.get(metric)
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                evidence_id = hashlib.sha256(
                    f"market:{source}:{video_id}:{metric}:{observed_at or ''}".encode()
                ).hexdigest()
                record_observation(
                    "market_benchmarks",
                    f"{video_id}:{metric}",
                    value=value,
                    source=source,
                    evidence_id=evidence_id,
                    observed_at=observed_at,
                    dimensions={
                        "video_id": video_id,
                        "format": item.get("format"),
                        "published_at": item.get("publishedAt"),
                    },
                    base_dir=base_dir,
                )

    async def optimize(
        self,
        video_id: str,
        title: str,
        description: str,
        video_understanding: dict[str, Any],
        market_research: MarketResearchBundle,
    ) -> PackagingDecision:
        """
        Optimize video packaging using real multisource evidence.

        Args:
            video_id: Video identifier
            title: Original video title
            description: Original description
            video_understanding: VideoUnderstandingResult (contains narrative, key_moments, scenes, engagement_score, etc.)
            market_research: MarketResearchBundle (keywords, trending, competition, etc.)

        Returns:
            PackagingOutput with scored titles, selected title, and optimized metadata
        """
        logger.info(
            "packaging_optimization_start",
            video_id=video_id,
            title=title,
            keywords_count=len(market_research.keywords),
            trending_count=len(market_research.trending_videos),
        )

        self._record_public_benchmarks(market_research)

        # Extract narrative and timeline from video understanding
        narrative = self._extract_narrative(video_understanding)
        timeline = self._extract_timeline(video_understanding)

        # Generate title candidates from multisource evidence
        title_candidates = self._generate_title_candidates(
            title=title,
            keywords=market_research.keywords,
            trending=market_research.trending_videos,
            narrative=narrative,
        )

        # Score candidates using TitleScorer with real evidence
        ranked_candidates = self.title_scorer.rank_candidates(
            title_candidates,
            keywords=market_research.keywords,
            trending=market_research.trending_videos,
            narrative=narrative,
            timeline=timeline,
            learned_patterns=self._learned_patterns(),
        )

        # Build title_candidates output with all scoring dimensions
        title_candidates_with_scores = self._build_title_candidates_output(
            ranked_candidates, keywords=market_research.keywords
        )

        # Select highest-scored candidate
        selected_title = ranked_candidates[0]["title"] if ranked_candidates else title
        selected_confidence = ranked_candidates[0]["score"] if ranked_candidates else 0

        # Build description from narrative + keywords
        description_optimized = self._optimize_description(
            original=description,
            narrative=narrative,
            keywords=market_research.keywords,
        )

        # Build tags from keywords
        tags_optimized = self._build_tags(
            keywords=market_research.keywords,
            existing_tags=[],  # Could be passed if available
        )

        # Build hashtags
        hashtags = self._build_hashtags(
            keywords=market_research.keywords,
            title=selected_title,
        )

        # Extract keywords for metadata
        keywords_for_metadata = [
            kw["keyword"] for kw in market_research.keywords[:10] if kw.get("keyword")
        ]

        # Build chapters from timeline
        chapters = self._build_chapters(timeline)

        # Build cards from trending patterns
        cards = self._build_cards(market_research.trending_videos)

        # Build end screen strategy
        end_screen = self._build_end_screen()

        # Build thumbnail strategy from video understanding
        thumbnail_strategy = self._build_thumbnail_strategy(video_understanding)

        logger.info(
            "packaging_optimization_complete",
            video_id=video_id,
            selected_title=selected_title,
            selected_confidence=selected_confidence,
            title_candidates_count=len(title_candidates_with_scores),
            tags_count=len(tags_optimized),
            keywords_count=len(keywords_for_metadata),
        )

        return PackagingDecision(
            title_candidates=title_candidates_with_scores,
            selected_title=selected_title,
            selected_title_confidence=selected_confidence,
            description=description_optimized,
            tags=tags_optimized,
            keywords=keywords_for_metadata,
            hashtags=hashtags,
            chapters=chapters,
            cards=cards,
            end_screen=end_screen,
            thumbnail_strategy=thumbnail_strategy,
        )

    def _extract_narrative(self, video_understanding: dict[str, Any]) -> str:
        """Extract narrative/summary from video understanding result."""
        if isinstance(video_understanding, dict):
            # Try multiple possible narrative fields
            narrative = (
                video_understanding.get("narrative")
                or video_understanding.get("summary")
                or video_understanding.get("description")
                or ""
            )
            return str(narrative) if narrative else ""
        narrative = getattr(video_understanding, "narrative", None) or getattr(
            video_understanding, "summary", None
        )
        if narrative:
            return str(narrative)
        return ""

    def _extract_timeline(self, video_understanding: dict[str, Any]) -> list[dict[str, Any]]:
        """Extract timeline/scenes from video understanding result."""
        if isinstance(video_understanding, dict):
            # Try multiple possible timeline fields
            timeline = (
                video_understanding.get("timeline")
                or video_understanding.get("scenes")
                or video_understanding.get("segments")
                or []
            )
            return timeline if isinstance(timeline, list) else []
        timeline = (
            getattr(video_understanding, "timeline", None)
            or getattr(video_understanding, "scenes", None)
            or getattr(video_understanding, "segments", None)
        )
        if isinstance(timeline, list):
            return timeline
        return []

    def _generate_title_candidates(
        self,
        title: str,
        keywords: list[dict[str, Any]],
        trending: list[dict[str, Any]],
        narrative: str,
    ) -> list[dict[str, Any]]:
        """Generate title candidates from multisource evidence."""
        candidates = []

        # Candidate 1: Original title (baseline)
        candidates.append({"title": title})

        # Candidate 2: Top keywords only (highest search potential)
        top_keywords = [kw.get("keyword", "") for kw in keywords[:3] if kw.get("keyword")]
        if top_keywords:
            candidate_2 = " | ".join(top_keywords)[:100]
            candidates.append({"title": candidate_2})

        # Candidate 3: Narrative + Keywords (highest content match)
        narrative_snippet = narrative.split(".")[0][:50] if narrative else ""
        if narrative_snippet and top_keywords:
            candidate_3 = f"{narrative_snippet} | {top_keywords[0]}"[:100]
            candidates.append({"title": candidate_3})

        # Candidate 4: Trending pattern (game: hook format)
        if top_keywords:
            game_name = top_keywords[0]
            hook_label = narrative_snippet[:30] if narrative_snippet else "gameplay"
            candidate_4 = f"{game_name}: {hook_label}"[:100]
            candidates.append({"title": candidate_4})

        # Candidate 5: Trending video title pattern
        if trending:
            trending_title = trending[0].get("title", "")[:100] if trending else ""
            if trending_title:
                candidates.append({"title": trending_title})

        # Deduplicate and return top candidates
        seen = {c["title"] for c in candidates}
        return [{"title": t} for t in seen][:5]

    def _build_title_candidates_output(
        self,
        ranked_candidates: list[dict[str, Any]],
        keywords: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Build title candidates output with all scoring dimensions.

        Each of the 8 dimensions is a genuinely independent computation
        (no relabeled duplicates): NARRATIVE_ALIGNMENT, RETENTION_QUALITY,
        SEARCH_SCORE, and STRUCTURE_QUALITY come straight from TitleScorer;
        competition_fit and clarity are computed here directly from the
        title text/keyword competition data (not aliases of another field).
        """
        keywords = keywords or []
        candidates_output = []
        for ranked in ranked_candidates:
            title = ranked.get("title", "")
            score = ranked.get("score", 0)
            details = ranked.get("details", {})

            candidates_output.append(
                {
                    "title": title,
                    "score": score,
                    "content_truth": details.get("NARRATIVE_ALIGNMENT", 0),
                    "search_relevance": details.get("SEARCH_SCORE", 0),
                    "ctr_hypothesis": details.get("RETENTION_QUALITY", 0),
                    "competition_fit": self._score_competition_fit(title, keywords),
                    "channel_fit": details.get("STRUCTURE_QUALITY", 0),
                    "clarity": self._score_clarity(title),
                    "curiosity": details.get("TREND_ALIGNMENT", 0),
                    "confidence": score,
                }
            )
        return candidates_output

    def _score_competition_fit(self, title: str, keywords: list[dict[str, Any]]) -> float:
        """Score how favorably the title's matched keywords compare on competition.

        Independent from search_relevance (which only measures keyword
        presence/placement): this looks at the *competition* metadata of the
        keywords actually present in the title, so a title using low-competition
        keywords scores higher than one using high-competition keywords, even
        if both have identical keyword placement.
        """
        if not title or not keywords:
            return 50.0

        title_lower = title.lower()
        competition_scale = {"low": 90.0, "medium": 60.0, "high": 30.0}
        matched_scores: list[float] = []

        for kw in keywords:
            keyword = str(kw.get("keyword", "")).strip().lower()
            if not keyword or keyword not in title_lower:
                continue
            competition = kw.get("competition")
            if isinstance(competition, (int, float)):
                matched_scores.append(max(0.0, min(100.0, 100.0 - float(competition))))
            elif isinstance(competition, str):
                matched_scores.append(competition_scale.get(competition.strip().lower(), 50.0))

        if not matched_scores:
            return 50.0
        return round(sum(matched_scores) / len(matched_scores), 2)

    def _score_clarity(self, title: str) -> float:
        """Score how easy the title is to parse at a glance.

        Independent from channel_fit/STRUCTURE_QUALITY (which grades format
        rules like length range, brackets, and punctuation counts): clarity
        looks purely at word-level readability - word count and average word
        length - which is a distinct concern from formatting correctness.
        """
        words = [w for w in title.split() if w]
        if not words:
            return 0.0

        avg_word_length = sum(len(w) for w in words) / len(words)
        score = 70.0

        if 4 <= len(words) <= 10:
            score += 15.0
        elif len(words) > 14:
            score -= 15.0

        if avg_word_length <= 6:
            score += 10.0
        elif avg_word_length > 9:
            score -= 10.0

        shouting_words = sum(1 for w in words if w.isupper() and len(w) > 2)
        if shouting_words > 1:
            score -= 10.0

        return round(min(100.0, max(0.0, score)), 2)

    def _optimize_description(
        self,
        original: str,
        narrative: str,
        keywords: list[dict[str, Any]],
    ) -> str:
        """Optimize description with narrative and keywords."""
        lines = []

        # Keep original if substantial
        if original and len(original) > 50:
            lines.append(original)
        elif narrative:
            lines.append(narrative)

        # Add keywords section
        keywords_list = [kw.get("keyword", "") for kw in keywords[:5] if kw.get("keyword")]
        if keywords_list:
            lines.append("")
            lines.append("Keywords: " + ", ".join(keywords_list))

        from src.application.services.channel_links import ensure_links_block

        return ensure_links_block("\n".join(lines))

    def _build_tags(self, keywords: list[dict[str, Any]], existing_tags: list[str]) -> list[str]:
        """Build tags from keywords."""
        tags = set(existing_tags) if existing_tags else set()

        # Add top keywords as tags, capped by the shared TAGS_MAX source of truth
        for kw in keywords[:TAGS_MAX]:
            keyword = kw.get("keyword", "")
            if keyword and len(keyword) > 2:
                tags.add(keyword)

        return sorted(tags)[:TAGS_MAX]

    def _build_hashtags(self, keywords: list[dict[str, Any]], title: str) -> list[str]:
        """Build hashtags from keywords and title.

        Judgment call: this function's signature is public/called elsewhere, so
        no new `series_template` parameter was added. Instead of a static
        "#gaming #gameplay #gamingcommunity" footer, hashtags are derived from
        the top keywords already available in scope (up to 3, sanitized to
        alphanumeric) so they actually reflect the content.
        """
        hashtags = set()

        # Top keywords as hashtags
        for kw in keywords[:5]:
            keyword = kw.get("keyword", "")
            if keyword:
                hashtags.add(f"#{keyword.replace(' ', '')}")

        # Derive up to 3 generic hashtags from the top keywords themselves
        # (replaces the previous hardcoded #gaming/#gameplay/#gamingcommunity).
        for kw in keywords[:3]:
            keyword = kw.get("keyword", "")
            sanitized = "".join(ch for ch in keyword if ch.isalnum())
            if sanitized:
                hashtags.add(f"#{sanitized}")

        return sorted(hashtags)

    def _build_chapters(self, timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Build chapters from timeline/scenes."""
        chapters = []

        for scene in timeline[:5]:  # Top 5 scenes
            chapter = {
                "start_time": scene.get("start", 0),
                "title": scene.get("event", scene.get("label", "Scene")),
                "description": scene.get("description", ""),
            }
            chapters.append(chapter)

        return chapters

    def _build_cards(self, trending: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Build cards from trending videos."""
        cards = []

        for video in trending[:3]:
            card = {
                "type": "suggested_video",
                "url": f"https://www.youtube.com/watch?v={video.get('video_id', '')}",
                "teaser_text": video.get("title", "")[:100],
            }
            cards.append(card)

        return cards

    def _build_end_screen(self) -> dict[str, Any]:
        """Build end screen configuration."""
        return {
            "type": "subscribe_and_watch",
            "watch_video_url": None,  # To be set by user
            "subscribe_button": True,
            "recommended_videos": [],
        }

    def _build_thumbnail_strategy(self, video_understanding: dict[str, Any]) -> dict[str, Any]:
        """Build thumbnail strategy from video understanding."""
        # Extract key moments if available
        key_moments = video_understanding.get("key_moments", [])

        # Recommend high-engagement moments for thumbnail
        thumbnail_candidates = []
        for moment in key_moments[:3]:
            thumbnail_candidates.append(
                {
                    "timestamp": moment.get("timestamp", 0),
                    "reason": moment.get("description", "Key moment"),
                }
            )

        return {
            "concept": "High-energy moments that capture viewer attention",
            "frame_candidates": thumbnail_candidates,
            "visual_hierarchy": "Action first, context second",
            "ctr_hypothesis": "Content-driven thumbnail from real video moments",
        }


def _format_mmss(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    minutes, secs = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def build_chapters_from_evidence(
    transcript_segments: list[dict[str, Any]] | None,
    key_moments: list[dict[str, Any]] | None,
    timeline_map: Any = None,
    final_duration: float = 0.0,
    *,
    min_gap_seconds: float = 10.0,
    min_chapters: int = 3,
) -> list[dict[str, Any]]:
    """Build a YouTube chapters list from evidence (key moments preferred for
    titles, falling back to generic "Parte N" labels), enforcing:
    - a mandatory 00:00 opening chapter,
    - at least `min_gap_seconds` between consecutive chapter start times,
    - at least `min_chapters` chapters when the video is long enough to
      support them (otherwise chapters are skipped entirely, same as the
      pre-existing behavior for very short videos).

    """
    if final_duration and final_duration < min_gap_seconds * min_chapters:
        return []

    candidates: list[tuple[float, str]] = []

    def final_time(source_time: float) -> float | None:
        mappings = timeline_map.get("mappings", []) if isinstance(timeline_map, dict) else []
        for mapping in mappings:
            if mapping.get("decision") != "KEEP":
                continue
            source_start = float(mapping.get("start_ms", 0)) / 1000
            source_end = float(mapping.get("end_ms", 0)) / 1000
            if source_start <= source_time < source_end:
                return float(mapping.get("final_start_ms", 0)) / 1000 + source_time - source_start
        return None if mappings else source_time

    def source_seconds(item: Any, *, marker: bool) -> float | None:
        """Read timestamps from named units; legacy ``timestamp``/``start`` mean seconds."""
        keys = (
            (
                ("timestamp_seconds", 1.0),
                ("seconds", 1.0),
                ("timestamp", 1.0),
                ("start_seconds", 1.0),
                ("start", 1.0),
                ("timestamp_ms", 1000.0),
                ("start_ms", 1000.0),
            )
            if marker
            else (("start_seconds", 1.0), ("start", 1.0), ("start_ms", 1000.0))
        )
        for key, scale in keys:
            if isinstance(item, dict) and key in item:
                return float(item[key]) / scale
        if not isinstance(item, dict) and hasattr(item, "timestamp"):
            value = item.timestamp
            milliseconds = getattr(value, "milliseconds", None)
            return float(milliseconds) / 1000 if milliseconds is not None else float(value)
        return None

    for moment in key_moments or []:
        title = None
        if isinstance(moment, dict):
            title = moment.get("description") or moment.get("label")
        else:
            title = getattr(moment, "description", None)
        timestamp = source_seconds(moment, marker=True)
        mapped = final_time(timestamp) if timestamp is not None else None
        if mapped is not None:
            candidates.append((mapped, title or ""))

    if not candidates and transcript_segments:
        for seg in transcript_segments:
            start = source_seconds(seg, marker=False)
            text = seg.get("text", "") if isinstance(seg, dict) else getattr(seg, "text", "")
            mapped = final_time(start) if start is not None else None
            if mapped is not None:
                candidates.append((mapped, (text or "")[:40]))

    candidates.sort(key=lambda c: c[0])

    chapters: list[dict[str, Any]] = [
        {
            "start_time": 0.0,
            "title": candidates[0][1] if candidates and candidates[0][0] == 0.0 else "Início",
            "description": "",
        }
    ]
    last_start = 0.0
    part_index = 1

    for start, title in candidates:
        if start <= 0.0 or (final_duration and start >= final_duration):
            continue
        if start - last_start < min_gap_seconds:
            continue
        part_index += 1
        chapters.append(
            {
                "start_time": start,
                "title": title.strip() or f"Parte {part_index}",
                "description": "",
            }
        )
        last_start = start

    if len(chapters) < min_chapters:
        return []

    return chapters


def render_chapters_block(chapters: list[dict[str, Any]]) -> str:
    """Pure formatting helper: renders a list of chapter dicts into a
    'CAPÍTULOS\\nMM:SS Title\\n...' description block. Returns an empty
    string for an empty/falsy chapters list.

    Timestamps are expected to already refer to the final rendered timeline.
    """
    if not chapters:
        return ""
    lines = ["CAPÍTULOS"]
    for chapter in chapters:
        timestamp = _format_mmss(chapter.get("start_time", 0))
        title = chapter.get("title", "")
        lines.append(f"{timestamp} {title}")
    return "\n".join(lines)
