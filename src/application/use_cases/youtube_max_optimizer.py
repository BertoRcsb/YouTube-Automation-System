import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.application.services.packaging_optimizer import TAGS_MAX
from src.application.services.title_scorer import TitleScorer


class EvidenceValidationError(ValueError):
    """Raised when provider evidence is structurally present but invalid."""


class YouTubeMaxOptimizer:
    """Evidence-first dry-run optimizer for one real YouTube video."""

    def __init__(self, project_root: Path | None = None):
        self.project_root = project_root or Path.cwd()
        self.title_scorer = TitleScorer()

    @staticmethod
    def _load_learned_patterns() -> dict[str, Any] | None:
        from src.application.services.knowledge_base import KnowledgeBase

        patterns = KnowledgeBase.load().learned_patterns
        return patterns if patterns.get("status") == "OK" else None

    def build_report(self, video_id: str, youtube_data: dict[str, Any] | None = None) -> str:
        evidence = self._normalize_evidence(self._load_evidence(video_id), video_id, youtube_data)
        video = self._merge_video_data(evidence, youtube_data)
        timeline = self._score_timeline(evidence["timeline"])
        hook = self._select_hook(evidence["hook_candidates"])
        keep_segments = [
            s for s in timeline if s["decision"] in {"KEEP", "HOOK_CANDIDATE", "SHORT_CANDIDATE"}
        ]
        cut_segments = [s for s in timeline if s["decision"] in {"CUT", "TRIM"}]
        target_duration = sum(s["duration"] for s in keep_segments)
        original_duration = int(
            video.get("duration_seconds") or evidence["original_duration_seconds"]
        )
        edit_metrics = self._build_edit_metrics(
            original_duration, target_duration, keep_segments, cut_segments
        )
        studio_cut_plan = self._build_studio_cut_plan(
            video_id=video_id,
            original_duration=original_duration,
            target_duration=target_duration,
            cut_segments=cut_segments,
            keep_segments=keep_segments,
        )
        proposal = self._build_packaging(video, evidence, hook, timeline)
        seo_score = self._score_seo_max(proposal)
        changeset = self._write_changeset(
            video_id=video_id,
            video=video,
            evidence=evidence,
            timeline=timeline,
            hook=hook,
            proposal=proposal,
            seo_score=seo_score,
            target_duration=target_duration,
            edit_metrics=edit_metrics,
            studio_cut_plan=studio_cut_plan,
        )
        return self._format_report(
            video=video,
            evidence=evidence,
            timeline=timeline,
            hook=hook,
            keep_segments=keep_segments,
            cut_segments=cut_segments,
            original_duration=original_duration,
            target_duration=target_duration,
            proposal=proposal,
            seo_score=seo_score,
            changeset=changeset,
            edit_metrics=edit_metrics,
            studio_cut_plan=studio_cut_plan,
        )

    def _load_evidence(self, video_id: str) -> dict[str, Any]:
        storage_evidence = self._load_storage_evidence(video_id)
        if storage_evidence is not None:
            return storage_evidence

        if video_id == "wJGPcNkPT-4":
            path = (
                self.project_root
                / ".skills"
                / "youtube-max-optimizer"
                / "references"
                / f"{video_id}-regression.json"
            )
            if path.exists():
                return dict(json.loads(path.read_text()))

        raise FileNotFoundError(
            "YouTubeMaxOptimizer requires fresh evidence for this video. "
            f"Run `make process VIDEO_ID={video_id}` first so analysis writes storage/analysis_runs/"
            f"{video_id}/<run_id>/evidence.json, or provide the regression fixture for the known "
            "validation case."
        )

    def _load_storage_evidence(self, video_id: str) -> dict[str, Any] | None:
        run_dir = self.project_root / "storage" / "analysis_runs" / video_id
        if not run_dir.exists():
            return None

        runs: list[tuple[datetime, dict[str, Any]]] = []
        for path in sorted(run_dir.glob("*.json")):
            if path.name == "latest.json":
                continue
            try:
                run_payload = json.loads(path.read_text())
            except json.JSONDecodeError:
                continue
            if not isinstance(run_payload, dict) or run_payload.get("status") != "COMPLETED":
                continue

            evidence = self._load_evidence_payload(run_payload, run_dir)
            if evidence is None:
                continue

            updated_at_raw = run_payload.get("updated_at")
            try:
                updated_at = (
                    datetime.fromisoformat(updated_at_raw)
                    if updated_at_raw
                    else datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
                )
            except ValueError:
                updated_at = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)

            runs.append((updated_at, evidence))

        if not runs:
            return None

        runs.sort(key=lambda item: item[0], reverse=True)
        return runs[0][1]

    def _load_evidence_payload(
        self, run_payload: dict[str, Any], run_dir: Path
    ) -> dict[str, Any] | None:
        evidence_path = run_payload.get("evidence_path")
        candidate_paths = []
        if isinstance(evidence_path, str) and evidence_path.strip():
            candidate_paths.append(Path(evidence_path))
        candidate_paths.append(run_dir / "evidence.json")

        for candidate in candidate_paths:
            resolved = candidate if candidate.is_absolute() else self.project_root / candidate
            if not resolved.exists():
                continue
            try:
                artifact_bytes = resolved.read_bytes()
                payload = json.loads(artifact_bytes)
            except (json.JSONDecodeError, OSError):
                continue
            if (
                isinstance(payload, dict)
                and "evidence" in payload
                and isinstance(payload["evidence"], dict)
            ):
                evidence = dict(payload["evidence"])
                evidence["_evidence_artifact"] = {
                    "path": str(resolved.relative_to(self.project_root))
                    if resolved.is_relative_to(self.project_root)
                    else str(resolved),
                    "sha256": hashlib.sha256(artifact_bytes).hexdigest(),
                    "generated_at": payload.get("generated_at"),
                }
                return evidence
            if isinstance(payload, dict):
                payload["_evidence_artifact"] = {
                    "path": str(resolved.relative_to(self.project_root))
                    if resolved.is_relative_to(self.project_root)
                    else str(resolved),
                    "sha256": hashlib.sha256(artifact_bytes).hexdigest(),
                }
                return dict(payload)
        return None

    def _normalize_evidence(
        self,
        evidence: dict[str, Any],
        video_id: str,
        youtube_data: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if "timeline" in evidence and "hook_candidates" in evidence:
            # Completed analysis runs already carry the content timeline, but
            # market research remains in the collector's source-oriented
            # schema. Normalize it here so SEO MAX consumes the same real
            # evidence as the pipeline path.
            normalized = dict(evidence)
            research = evidence.get("research")
            if isinstance(research, dict):
                keyword_rows, keyword_sources = self._extract_keywords(research)
                normalized["keywords"] = self._merge_research_rows(
                    normalized.get("keywords", []), keyword_rows, key_fields=("keyword", "market")
                )
                normalized["trending"] = self._merge_research_rows(
                    normalized.get("trending", []),
                    self._collect_market_references(research, "trending"),
                    key_fields=("video_id", "title", "source"),
                )
                normalized["outliers"] = self._merge_research_rows(
                    normalized.get("outliers", []),
                    self._collect_market_references(research, "outliers"),
                    key_fields=("video_id", "title", "source"),
                )
                normalized["channel_history"] = self._merge_research_rows(
                    normalized.get("channel_history", []),
                    [
                        {**item, "source": "CHANNEL_HISTORY"}
                        for item in self._section_items(research.get("channel_history"))
                    ],
                    key_fields=("video_id", "title"),
                )
                relevance = self._filter_market_evidence(
                    normalized["keywords"],
                    normalized["trending"],
                    normalized["outliers"],
                    title=str(
                        (youtube_data or {}).get("title") or evidence.get("title") or video_id
                    ),
                    narrative=self._narrative_text(evidence.get("narrative", "")),
                )
                normalized["keywords"] = relevance["keywords"]
                normalized["trending"] = relevance["trending"]
                normalized["outliers"] = relevance["outliers"]
                source_evidence = dict(normalized.get("source_evidence") or {})
                source_evidence.setdefault("keyword_sources", keyword_sources)
                normalized["analytics"] = self._normalize_analytics(
                    evidence.get("analytics"), self._youtube_analytics_section(research)
                )
                research_with_analytics = dict(research)
                research_with_analytics.setdefault("youtube_analytics", normalized["analytics"])
                source_evidence["research_status"] = {
                    name: section.get("status", "UNKNOWN")
                    for name, section in research_with_analytics.items()
                    if isinstance(section, dict)
                }
                source_evidence["market_research_sources"] = self._market_source_summary(
                    research_with_analytics
                )
                source_evidence["sources"] = self._source_provenance(
                    research_with_analytics, normalized["analytics"]
                )
                source_evidence["evidence_artifact"] = evidence.get("_evidence_artifact")
                source_evidence["market_relevance"] = relevance["summary"]
                normalized["source_evidence"] = source_evidence
                normalized["market_research"] = self._normalized_market_research(
                    research,
                    normalized["keywords"],
                    normalized["trending"],
                    normalized["outliers"],
                    normalized["channel_history"],
                )
                normalized["market_research"]["source_provenance"] = source_evidence["sources"]
                normalized["market_research"]["analytics"] = normalized["analytics"]
                normalized["market_research"]["rejected_evidence"] = relevance["rejected"]
            return normalized

        title = str((youtube_data or {}).get("title") or evidence.get("title") or video_id)
        duration_seconds = int(
            (youtube_data or {}).get("duration_seconds")
            or evidence.get("original_duration_seconds")
            or 0
        )

        # === Prefer local analysis if available, fall back to video_watch ===
        local_evidence = evidence.get("local_analysis")
        watch_payload = self._extract_watch_payload(evidence)
        analysis_text = self._extract_analysis_text(watch_payload)

        timeline = None
        narrative = None
        source_used = None

        # Phase 1: Try local analysis (structured scenes)
        if local_evidence and local_evidence.get("scenes"):
            timeline = self._build_timeline_from_local_analysis(local_evidence)
            narrative = self._narrative_text(local_evidence.get("narrative", ""))
            source_used = "LOCAL_CONTENT_ANALYSIS"

        # Phase 2: Fall back to video_watch (regex on analysisText)
        if not timeline and analysis_text.strip():
            timeline = self._build_timeline_from_analysis_text(analysis_text)
            narrative = "\n".join(self._extract_narrative(analysis_text))
            source_used = "VIDEO_WATCH"
            self._validate_video_watch_match(
                video_id=video_id,
                title=title,
                duration_seconds=duration_seconds,
                analysis_text=analysis_text,
                timeline=timeline,
            )

        # Phase 3: Final gate — if no usable evidence, raise
        if not timeline:
            raise EvidenceValidationError(
                "NO_CONTENT_ANALYSIS_AVAILABLE: Neither local analysis nor validated vidIQ video_watch produced usable timeline."
            )

        research = evidence.get("research", {})
        research = research if isinstance(research, dict) else {}
        learned_context = self._load_learned_patterns() or {}
        analytics = self._normalize_analytics(
            evidence.get("analytics"), self._youtube_analytics_section(research)
        )
        research_with_analytics = dict(research)
        research_with_analytics.setdefault("youtube_analytics", analytics)
        keywords, keyword_sources = self._extract_keywords(research)
        trending = self._collect_market_references(research, "trending")
        outliers = self._collect_market_references(research, "outliers")
        channel_history = [
            {**item, "source": "CHANNEL_HISTORY"}
            for item in self._section_items(research.get("channel_history"))
        ]
        similar_patterns = self._extract_similar_patterns(research)
        relevance = self._filter_market_evidence(
            keywords,
            trending,
            outliers,
            title=title,
            narrative=narrative or "",
        )
        keywords, trending, outliers = (
            relevance["keywords"],
            relevance["trending"],
            relevance["outliers"],
        )
        market_sources = self._market_source_summary(research_with_analytics)
        source_provenance = self._source_provenance(research_with_analytics, analytics)
        market_research = self._normalized_market_research(
            research_with_analytics, keywords, trending, outliers, channel_history
        )
        market_research["source_provenance"] = source_provenance
        market_research["analytics"] = analytics
        market_research["rejected_evidence"] = relevance["rejected"]
        market_research["channel_learning_prior"] = learned_context

        return {
            "video_id": str(
                (youtube_data or {}).get("video_id") or evidence.get("youtube_video_id") or video_id
            ),
            "title": title,
            "original_duration_seconds": duration_seconds,
            "narrative": narrative or "Video analysis not available",
            "timeline": timeline,
            "hook_candidates": self._build_hook_candidates(timeline),
            "keywords": keywords,
            "trending": trending,
            "outliers": outliers,
            "similar_patterns": similar_patterns,
            "analytics": analytics,
            "frame_precision": "FRAME_LEVEL_LOCAL_ANALYSIS"
            if source_used == "LOCAL_CONTENT_ANALYSIS"
            else "FRAME_PRECISION_UNAVAILABLE",
            "source_evidence": {
                "analysis_source": source_used,
                "video_watch": watch_payload,
                "local_analysis": local_evidence,
                "research_status": {
                    name: section.get("status")
                    for name, section in research_with_analytics.items()
                    if isinstance(section, dict)
                },
                "keyword_sources": keyword_sources,
                "market_research_sources": market_sources,
                "sources": source_provenance,
                "evidence_artifact": evidence.get("_evidence_artifact"),
                "market_relevance": relevance["summary"],
                "credits_used": evidence.get("credits_used"),
                "channel_learning_prior": learned_context,
            },
            "channel_history": channel_history,
            "market_research": market_research,
        }

    @staticmethod
    def _source_provenance(
        research: dict[str, Any], analytics: dict[str, Any] | None = None
    ) -> dict[str, dict[str, Any]]:
        """Keep source identity and collection details beside normalized SEO rows."""
        aliases = {
            "youtube_search": "YOUTUBE_SEARCH",
            "youtube_search_international": "YOUTUBE_SEARCH_INTERNATIONAL",
            "youtube_search_global": "YOUTUBE_SEARCH_GLOBAL",
            "youtube_trending": "YOUTUBE_TRENDING",
            "channel_history": "CHANNEL_HISTORY",
            "youtube_analytics": "YOUTUBE_ANALYTICS",
            "analytics": "YOUTUBE_ANALYTICS",
            "keyword_research": "VIDIQ_KEYWORD_RESEARCH",
            "trending_videos": "VIDIQ_TRENDING",
            "outliers": "VIDIQ_OUTLIERS",
            "similar_videos": "VIDIQ_SIMILAR_VIDEOS",
            "similar_thumbnails": "VIDIQ_SIMILAR_THUMBNAILS",
            "vidiq": "VIDIQ_OPTIONAL",
        }
        provenance: dict[str, dict[str, Any]] = {}
        for key, source_name in aliases.items():
            section = research.get(key)
            if not isinstance(section, dict):
                continue
            if key == "analytics":
                result = section.get("result")
                result_tool = result.get("tool") if isinstance(result, dict) else None
                provider_name = str(
                    section.get("provider") or section.get("tool") or result_tool or ""
                )
                if provider_name.lower().startswith("vidiq"):
                    source_name = "VIDIQ_ANALYTICS"
            items = YouTubeMaxOptimizer._section_items(section)
            result = section.get("result")
            data = result.get("data") if isinstance(result, dict) else None
            if isinstance(data, dict):
                candidates = data.get("videos") or data.get("results") or data.get("items")
                if isinstance(candidates, list):
                    items = [item for item in candidates if isinstance(item, dict)]
            record = {
                "status": str(section.get("status", "UNKNOWN")),
                "provider": section.get("provider") or section.get("tool"),
                "fetched_at": section.get("fetched_at"),
                "item_count": len(items),
            }
            if key == "keyword_research":
                record["item_count"] = len(YouTubeMaxOptimizer._extract_keywords({key: section})[0])
            if key in {"analytics", "youtube_analytics"}:
                analytics_payload = YouTubeMaxOptimizer._section_payload(section)
                record["metric_counts"] = {
                    name: len(analytics_payload.get(name, []))
                    for name in ("search_terms", "traffic_sources", "device_types", "recent_videos")
                    if isinstance(analytics_payload.get(name), list)
                }
            for field in (
                "query",
                "region",
                "international_region",
                "window_days",
                "reason",
                "error",
            ):
                if section.get(field) is not None:
                    record[field] = section[field]
            if (
                isinstance(section.get("international_errors"), dict)
                and section["international_errors"]
            ):
                record["international_errors"] = section["international_errors"]
            variants = section.get("variants")
            if isinstance(variants, dict):
                variant_records: dict[str, dict[str, str | int]] = {}
                record["variants"] = variant_records
                for name, variant in variants.items():
                    if not isinstance(variant, dict):
                        continue
                    count = len(YouTubeMaxOptimizer._section_items(variant))
                    if key == "keyword_research":
                        count = len(
                            YouTubeMaxOptimizer._extract_keywords(
                                {key: {"variants": {name: variant}}}
                            )[0]
                        )
                    variant_records[name] = {
                        "status": str(variant.get("status", "UNKNOWN")),
                        "item_count": count,
                    }
            provenance[source_name] = record
        if analytics and "YOUTUBE_ANALYTICS" not in provenance:
            metric_rows = sum(
                len(analytics.get(key, []))
                for key in ("search_terms", "traffic_sources", "device_types", "recent_videos")
                if isinstance(analytics.get(key), list)
            )
            provenance["YOUTUBE_ANALYTICS"] = {
                "status": str(analytics.get("status", "UNAVAILABLE")),
                "provider": analytics.get("provider"),
                "fetched_at": analytics.get("fetched_at"),
                "window_days": analytics.get("window_days"),
                "item_count": metric_rows,
                **({"reason": analytics["reason"]} if analytics.get("reason") else {}),
            }
        for source_name in (
            "YOUTUBE_SEARCH_BR",
            "YOUTUBE_SEARCH_US",
            "CHANNEL_HISTORY",
            "YOUTUBE_ANALYTICS",
        ):
            provenance.setdefault(source_name, {"status": "NOT_COLLECTED", "item_count": None})
        search = research.get("youtube_search")
        if isinstance(search, dict):
            items = YouTubeMaxOptimizer._section_items(search)
            search_payload = YouTubeMaxOptimizer._section_payload(search)
            for region in ("BR", "US"):
                regional_items = [
                    item
                    for item in items
                    if str(item.get("region_code") or search.get("region") or "").upper() == region
                ]
                if regional_items:
                    provenance[f"YOUTUBE_SEARCH_{region}"] = {
                        "status": str(search.get("status", "UNKNOWN")),
                        "provider": search.get("provider"),
                        "query": search.get("query") or search_payload.get("query"),
                        "region": region,
                        "item_count": len(regional_items),
                    }
        for key, default_region in (
            ("youtube_search_international", "US"),
            ("youtube_search_global", "GLOBAL"),
        ):
            section = research.get(key)
            if isinstance(section, dict):
                region = str(section.get("region") or default_region).upper()
                provenance[f"YOUTUBE_SEARCH_{region}"] = {
                    "status": str(section.get("status", "UNKNOWN")),
                    "provider": section.get("provider"),
                    "query": section.get("query"),
                    "region": region,
                    "item_count": len(YouTubeMaxOptimizer._section_items(section)),
                }
        return provenance

    @classmethod
    def _filter_market_evidence(
        cls,
        keywords: list[dict[str, Any]],
        trending: list[dict[str, Any]],
        outliers: list[dict[str, Any]],
        *,
        title: str,
        narrative: str,
    ) -> dict[str, Any]:
        """Keep market rows tied to this video's title or observed narrative."""
        anchors = cls._significant_tokens(title)
        context = cls._significant_tokens(f"{title} {narrative}")
        rejected: list[dict[str, Any]] = []

        def select(rows: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
            selected = []
            for row in rows:
                label = str(row.get(field) or "")
                tokens = cls._significant_tokens(label)
                overlap = sorted(tokens & anchors)
                if overlap and tokens & context:
                    selected.append(
                        {**row, "relevance": "MATCHED_VIDEO_CONTEXT", "matched_terms": overlap}
                    )
                else:
                    rejected.append(
                        {
                            "source": row.get("source", "UNKNOWN"),
                            "item": label,
                            "reason": "NO_OVERLAP_WITH_VIDEO_TITLE_OR_NARRATIVE",
                        }
                    )
            return selected

        selected = {
            "keywords": select(keywords, "keyword"),
            "trending": select(trending, "title"),
            "outliers": select(outliers, "title"),
        }
        return {
            **selected,
            "rejected": rejected,
            "summary": {
                "status": "AVAILABLE_RELEVANT_ROWS"
                if any(selected.values())
                else "NO_RELEVANT_MARKET_ROWS",
                "title_anchors": sorted(anchors),
                "accepted_counts": {key: len(rows) for key, rows in selected.items()},
                "rejected_count": len(rejected),
            },
        }

    @staticmethod
    def _normalize_analytics(existing: Any, research_section: Any) -> dict[str, Any]:
        """Preserve real Analytics payloads while keeping unavailable metrics absent."""
        base = dict(existing) if isinstance(existing, dict) else {}
        section = research_section if isinstance(research_section, dict) else {}
        result = section.get("result")
        result_tool = result.get("tool") if isinstance(result, dict) else None
        provider_name = str(section.get("provider") or section.get("tool") or result_tool or "")
        if provider_name.lower().startswith("vidiq"):
            section = {}
        result = section.get("result")
        payload = result.get("data") if isinstance(result, dict) else None
        if not isinstance(payload, dict):
            if isinstance(section.get("payload"), dict):
                payload = section["payload"]
            elif any(
                key in section
                for key in ("search_terms", "traffic_sources", "device_types", "recent_videos")
            ):
                payload = section
            else:
                payload = {}
        status = section.get("status")
        has_observed_metrics = any(
            isinstance(base.get(key), list)
            and bool(base[key])
            or isinstance(payload.get(key), list)
            and bool(payload[key])
            for key in ("search_terms", "traffic_sources", "device_types", "recent_videos")
        )
        if status is not None and (str(status) != "UNAVAILABLE" or not has_observed_metrics):
            base["status"] = str(status)
        elif has_observed_metrics:
            base["status"] = "AVAILABLE"
        elif not base:
            base["status"] = "UNAVAILABLE"
        for key in (
            "search_terms",
            "traffic_sources",
            "device_types",
            "recent_videos",
            "window_days",
            "provider",
            "fetched_at",
        ):
            value = payload.get(key)
            if value is not None:
                base[key] = value
        if section.get("reason"):
            base["reason"] = section["reason"]
        if "retention" not in base:
            base["retention"] = "RETENTION_DATA_UNAVAILABLE"
        return base

    @staticmethod
    def _youtube_analytics_section(research: dict[str, Any]) -> dict[str, Any] | None:
        """Select native YouTube Analytics without mistaking vidIQ analytics for it."""
        section = research.get("youtube_analytics")
        if isinstance(section, dict):
            return section
        section = research.get("analytics")
        if not isinstance(section, dict):
            return None
        result = section.get("result")
        result_tool = result.get("tool") if isinstance(result, dict) else None
        provider_name = str(section.get("provider") or section.get("tool") or result_tool or "")
        return None if provider_name.lower().startswith("vidiq") else section

    @staticmethod
    def _narrative_text(narrative: Any) -> str:
        if isinstance(narrative, str):
            return narrative
        if isinstance(narrative, list):
            return " ".join(str(item) for item in narrative if str(item).strip())
        return str(narrative) if narrative is not None else ""

    @staticmethod
    def _extract_watch_payload(evidence: dict[str, Any]) -> dict[str, Any]:
        payload = evidence.get("video_watch")
        if not isinstance(payload, dict):
            return {}
        # Persisted vidIQ runs wrap the actual tool result in an outer
        # capability record: evidence.video_watch.video_watch.data.result.
        # Accept both that saved shape and the older direct data.result form.
        nested = payload.get("video_watch")
        if isinstance(nested, dict):
            payload = nested
        return payload

    @staticmethod
    def _extract_analysis_text(watch_payload: dict[str, Any]) -> str:
        data = watch_payload.get("data")
        if isinstance(data, dict):
            result = data.get("result")
            if isinstance(result, dict):
                text = result.get("analysisText")
                if isinstance(text, str) and text.strip():
                    return text
        text = watch_payload.get("text")
        return text if isinstance(text, str) else ""

    def _validate_video_watch_match(
        self,
        *,
        video_id: str,
        title: str,
        duration_seconds: int,
        analysis_text: str,
        timeline: list[dict[str, Any]],
    ) -> None:
        if not analysis_text.strip() or not timeline:
            raise EvidenceValidationError(
                f"VIDEO_WATCH_MISMATCH: vidIQ returned no usable timeline for {video_id}."
            )

        max_end = max(item["end"] for item in timeline)
        title_tokens = self._significant_tokens(title)
        overlap = [token for token in title_tokens if token in analysis_text.lower()]

        duration_mismatch = duration_seconds >= 600 and max_end < min(
            180, int(duration_seconds * 0.1)
        )
        title_mismatch = bool(title_tokens) and not overlap

        if duration_mismatch and title_mismatch:
            raise EvidenceValidationError(
                "VIDEO_WATCH_MISMATCH: vidIQ watch output does not match the real video. "
                f"Video duration is {duration_seconds}s, watched timeline only covers {max_end}s, "
                f"and none of the significant title tokens {sorted(title_tokens)} appear in the watch summary."
            )

    @staticmethod
    def _significant_tokens(title: str) -> set[str]:
        stopwords = {
            "ao",
            "vivo",
            "live",
            "servidor",
            "br",
            "ptbr",
            "com",
            "novos",
            "novo",
            "hoje",
            "gameplay",
            "playstation",
            "ps5",
            "jogo",
            "rapida",
            "rápida",
            "operacao",
            "operação",
            "mods",
            "milsim",
            "canal",
            "video",
            "vídeo",
        }
        return {
            token for token in re.findall(r"[a-z0-9_]{4,}", title.lower()) if token not in stopwords
        }

    def _build_timeline_from_local_analysis(
        self, local_evidence: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Build timeline from structured local AI analysis (Claude Vision scenes)."""
        scenes = local_evidence.get("scenes", [])
        if not scenes:
            return []

        timeline = []
        for scene in scenes:
            start_sec = int(scene.get("start_seconds", 0))
            end_sec = int(scene.get("end_seconds", start_sec + 10))
            label = scene.get("label", "Unlabeled")
            action_score = scene.get("action_score", 0.5)
            tension_score = scene.get("tension_score", 0.5)
            information_score = scene.get("information_score", 0.5)
            visual_score = scene.get("visual_score", 0.5)

            # Derive retention risk from combined scores
            avg_score = (action_score + tension_score + information_score) / 3
            retention_risk = "HIGH" if avg_score < 0.3 else "MEDIUM" if avg_score < 0.6 else "LOW"

            timeline.append(
                {
                    "start": start_sec,
                    "end": end_sec,
                    "event": label,
                    # Keep these values numeric: _score_timeline combines them
                    # arithmetically. The labels belong in the human report, not
                    # in the normalized evidence model.
                    "action": float(action_score),
                    "tension": float(tension_score),
                    "information": float(information_score),
                    "visual": float(visual_score),
                    "retention_risk": retention_risk,
                    "decision": "KEEP" if avg_score >= 0.3 else "CUT",
                    "source": "LOCAL_CONTENT_ANALYSIS",
                }
            )

        return timeline

    def _build_timeline_from_analysis_text(self, analysis_text: str) -> list[dict[str, Any]]:
        scene_pattern = re.compile(
            r"###\s*(?P<label>[^\n]+)\n\*\*\((?P<start>\d{2}:\d{2})-(?P<end>\d{2}:\d{2})\):\*\*\s*(?P<body>.*?)(?=\n###|\n---|\Z)",
            re.DOTALL,
        )
        timeline: list[dict[str, Any]] = []
        for match in scene_pattern.finditer(analysis_text):
            start = self._parse_mmss(match.group("start"))
            end = self._parse_mmss(match.group("end"))
            body = " ".join(match.group("body").split())
            label = match.group("label").strip()
            action = self._heuristic_score(
                body, {"combat", "attack", "ambush", "fire", "enemy", "fight", "shot"}
            )
            tension = self._heuristic_score(
                body, {"danger", "risk", "pitfall", "surprise", "intense", "threat"}
            )
            information = self._heuristic_score(
                body, {"explains", "outlines", "conclusion", "summary", "introduces"}
            )
            visual = self._heuristic_score(
                body, {"visual", "camera", "screen", "icon", "host", "scene"}
            )
            combined = action + tension + visual
            decision = "KEEP" if combined >= 120 or information >= 45 else "CUT"
            timeline.append(
                {
                    "start": start,
                    "end": end,
                    "event": f"{label}: {body}",
                    "action": min(action, 100),
                    "tension": min(tension, 100),
                    "information": min(information, 100),
                    "visual": min(visual, 100),
                    "retention_risk": "LOW" if decision == "KEEP" else "HIGH",
                    "decision": decision,
                    "source": "VIDEO_WATCH",
                }
            )
        return timeline

    @staticmethod
    def _parse_mmss(value: str) -> int:
        minutes, seconds = value.split(":")
        return int(minutes) * 60 + int(seconds)

    @staticmethod
    def _heuristic_score(text: str, positive_tokens: set[str]) -> int:
        lowered = text.lower()
        hits = sum(1 for token in positive_tokens if token in lowered)
        base = 20 if lowered else 0
        return base + hits * 20

    @staticmethod
    def _extract_narrative(analysis_text: str) -> list[str]:
        narrative = []
        for line in analysis_text.splitlines():
            stripped = line.strip(" -")
            if (
                stripped.startswith("**Core Thesis:**")
                or stripped.startswith("**Structure:**")
                or stripped.startswith("**Standout Moments:**")
            ):
                narrative.append(stripped.replace("**", ""))
        if not narrative:
            narrative.append("VIDEO_WATCH_SUMMARY_AVAILABLE")
        return narrative

    @staticmethod
    def _build_hook_candidates(timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        candidates = []
        for segment in timeline:
            if segment["decision"] == "KEEP":
                candidates.append(
                    {
                        "start": segment["start"],
                        "end": min(segment["end"], segment["start"] + 15),
                        "label": segment["event"],
                        "source": segment["source"],
                    }
                )
        return candidates or [
            {"start": 0, "end": 10, "label": "fallback hook", "source": "VIDEO_WATCH"}
        ]

    @staticmethod
    def _extract_keywords(research: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
        section = research.get("keyword_research")
        if not isinstance(section, dict):
            section = {}
        keywords: list[dict[str, Any]] = []
        keyword_sources: list[str] = []
        seen: set[tuple[str, str]] = set()

        def add(item: dict[str, Any], source: str, market: str | None = None) -> None:
            keyword = item.get("keyword") or item.get("term") or item.get("query")
            if not isinstance(keyword, str) or not keyword.strip():
                return
            keyword = " ".join(keyword.split())
            key = (keyword.casefold(), (market or "").casefold())
            if key in seen:
                return
            seen.add(key)
            row = {"keyword": keyword, "source": source}
            for dest, aliases in {
                "volume": ("volume",),
                "competition": ("competition",),
                "overall": ("overall",),
                "estimated_monthly_search": ("estimatedMonthlySearch", "estimated_monthly_search"),
                "country_volume": ("countryVolume", "country_volume"),
            }.items():
                value = next((item[name] for name in aliases if name in item), None)
                if value is not None:
                    row[dest] = value
            if market:
                row["market"] = market
            keywords.append(row)
            keyword_sources.append(keyword)

        results: list[tuple[dict[str, Any], str | None]] = []
        variants = section.get("variants")
        primary_result = section.get("result")
        if not isinstance(variants, dict) and isinstance(primary_result, dict):
            results.append((primary_result, None))
        if isinstance(variants, dict):
            for variant_name, variant in variants.items():
                if isinstance(variant, dict) and isinstance(variant.get("result"), dict):
                    arguments = variant.get("arguments")
                    market = arguments.get("country") if isinstance(arguments, dict) else None
                    results.append((variant["result"], market or variant_name))

        for result, market in results:
            data = result.get("data")
            payload = data if isinstance(data, dict) else result
            source = f"VIDIQ_KEYWORD_{str(market).upper()}" if market else "VIDIQ_KEYWORD"
            candidates = (
                (
                    payload.get("relatedKeywords")
                    or payload.get("keywords")
                    or payload.get("results")
                    or []
                )
                if isinstance(payload, dict)
                else []
            )
            if isinstance(candidates, list):
                for item in candidates:
                    if isinstance(item, dict):
                        add(item, source, market)

            # Current persisted vidIQ evidence can be a rendered Markdown
            # table rather than structured JSON. Parse only rows under the
            # known keyword table headers; do not infer unavailable metrics.
            if isinstance(data, str):
                parsed_rows = YouTubeMaxOptimizer._parse_keyword_table(data, source, market, seen)
                keywords.extend(parsed_rows)
                keyword_sources.extend(row["keyword"] for row in parsed_rows)

        # Native YouTube search is a valid no-vidIQ fallback for candidate
        # phrases, but it provides no volume or competition metric. Keep that
        # limitation explicit in each row.
        if not keywords:
            for key, default_market in (
                ("youtube_search", "BR"),
                ("youtube_search_international", "INTERNATIONAL"),
                ("youtube_search_global", "GLOBAL"),
            ):
                for item in YouTubeMaxOptimizer._section_items(research.get(key)):
                    title = item.get("title")
                    if isinstance(title, str) and title.strip():
                        market = str(item.get("region_code") or default_market).upper()
                        source_market = "INTERNATIONAL" if market != "BR" else "BR"
                        add(
                            {"keyword": title},
                            f"YOUTUBE_SEARCH_TITLE_{source_market}",
                            market,
                        )
        return keywords, keyword_sources

    @staticmethod
    def _parse_keyword_table(
        text: str, source: str, market: str | None, seen: set[tuple[str, str]]
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        headers: list[str] | None = None
        for line in text.splitlines():
            if "|" not in line:
                continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if any(cell.casefold() == "keyword" for cell in cells):
                headers = [cell.casefold() for cell in cells]
                continue
            if not headers or not cells or len(cells) != len(headers):
                continue
            if all(set(cell) <= {"-", ":", " "} for cell in cells):
                continue
            values = dict(zip(headers, cells, strict=False))
            keyword = values.get("keyword", "").strip()
            if not keyword or keyword.casefold() in {"null", "none"}:
                continue
            key = (keyword.casefold(), (market or "").casefold())
            if key in seen:
                continue
            seen.add(key)
            row: dict[str, Any] = {"keyword": keyword, "source": source}
            for dest, header in (
                ("volume", "volume"),
                ("competition", "competition"),
                ("overall", "overall"),
                ("estimated_monthly_search", "estimatedmonthlysearch"),
                ("country_volume", "countryvolume"),
            ):
                value = values.get(header)
                if value and value.casefold() not in {"null", "none"}:
                    row[dest] = value
            if market:
                row["market"] = market
            rows.append(row)
        return rows

    @staticmethod
    def _section_items(section: Any) -> list[dict[str, Any]]:
        if not isinstance(section, dict):
            return []
        payload: Any = YouTubeMaxOptimizer._section_payload(section)
        if isinstance(payload, dict):
            items = payload.get("items") or payload.get("videos") or payload.get("results") or []
            return (
                [item for item in items if isinstance(item, dict)]
                if isinstance(items, list)
                else []
            )
        return []

    @staticmethod
    def _section_payload(section: Any) -> dict[str, Any]:
        """Unwrap persisted EvidenceRecord and vidIQ result envelopes."""
        if not isinstance(section, dict):
            return {}
        payload = section.get("payload")
        if isinstance(payload, dict):
            return payload
        result = section.get("result")
        if isinstance(result, dict):
            data = result.get("data")
            if isinstance(data, dict):
                return data
            return result
        data = section.get("data")
        return data if isinstance(data, dict) else section

    @classmethod
    def _collect_market_references(
        cls, research: dict[str, Any], kind: str
    ) -> list[dict[str, Any]]:
        sources: tuple[tuple[str, str], ...]
        if kind == "trending":
            sources = (
                ("trending_videos", "VIDIQ_TRENDING"),
                ("youtube_trending", "YOUTUBE_TRENDING"),
            )
        else:
            sources = (("outliers", "VIDIQ_OUTLIERS"),)
        refs: list[dict[str, Any]] = []
        for key, source in sources:
            section = research.get(key)
            if not isinstance(section, dict):
                continue
            variants = section.get("variants")
            entries = list(variants.items()) if isinstance(variants, dict) else [(None, section)]
            for variant_name, variant in entries:
                if not isinstance(variant, dict):
                    continue
                payload = cls._section_payload(variant)
                items = payload.get("videos") or payload.get("results") or payload.get("items")
                if not isinstance(items, list):
                    items = cls._section_items(variant)
                variant_source = f"{source}_{variant_name}" if variant_name else source
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    refs.append(
                        {
                            "video_id": item.get("videoId") or item.get("video_id"),
                            "title": item.get("videoTitle") or item.get("title"),
                            "channel": item.get("channelTitle") or item.get("channel"),
                            "views": item.get("viewCount")
                            if "viewCount" in item
                            else item.get("views"),
                            "region": variant_name
                            or item.get("region_code")
                            or section.get("region"),
                            "source": variant_source,
                        }
                    )
        if kind == "trending":
            for key, default_market in (
                ("youtube_search", "BR"),
                ("youtube_search_international", "INTERNATIONAL"),
                ("youtube_search_global", "GLOBAL"),
            ):
                for item in cls._section_items(research.get(key)):
                    region = str(item.get("region_code") or default_market).upper()
                    market = "BR" if region == "BR" else "INTERNATIONAL"
                    refs.append({**item, "source": f"YOUTUBE_SEARCH_{market}"})
        return [item for item in refs if item.get("title")]

    @staticmethod
    def _market_source_summary(research: dict[str, Any]) -> dict[str, str]:
        aliases = {
            "youtube_search": "brazilian_search",
            "youtube_search_international": "international_search",
            "youtube_search_global": "global_search",
            "youtube_trending": "brazilian_trending",
            "channel_history": "own_channel_history",
            "keyword_research": "keyword_research",
            "vidiq": "vidiq",
        }
        summary = {
            label: str(research[key].get("status", "UNKNOWN"))
            for key, label in aliases.items()
            if isinstance(research.get(key), dict)
        }
        analytics_section = research.get("analytics")
        if isinstance(analytics_section, dict):
            result = analytics_section.get("result")
            result_tool = result.get("tool") if isinstance(result, dict) else None
            provider_name = str(
                analytics_section.get("provider")
                or analytics_section.get("tool")
                or result_tool
                or ""
            )
            label = (
                "vidiq_analytics" if provider_name.lower().startswith("vidiq") else "own_analytics"
            )
            summary[label] = str(analytics_section.get("status", "UNKNOWN"))
        # Absence of an own-Analytics section is unavailable evidence, not a
        # zero-valued metric and not proof that analytics were available.
        summary.setdefault("own_analytics", "UNKNOWN")
        search_section = research.get("youtube_search")
        if isinstance(search_section, dict):
            has_international = any(
                str(item.get("region_code", "")).upper() not in {"", "BR"}
                for item in YouTubeMaxOptimizer._section_items(search_section)
            ) or bool(search_section.get("international_items"))
            if has_international:
                summary.setdefault(
                    "international_search",
                    str(search_section.get("status", "UNKNOWN")),
                )
        vidiq_sections = [
            research[key]
            for key in (
                "vidiq",
                "keyword_research",
                "trending_videos",
                "outliers",
                "similar_videos",
                "similar_thumbnails",
            )
            if isinstance(research.get(key), dict)
        ]
        if vidiq_sections:
            summary["vidiq"] = (
                "AVAILABLE"
                if any(
                    str(section.get("status", "")).upper() == "AVAILABLE"
                    for section in vidiq_sections
                )
                else str(vidiq_sections[0].get("status", "UNKNOWN"))
            )
        return summary

    @staticmethod
    def _normalized_market_research(
        research: dict[str, Any],
        keywords: list[dict[str, Any]],
        trending: list[dict[str, Any]],
        outliers: list[dict[str, Any]],
        channel_history: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "sources": YouTubeMaxOptimizer._market_source_summary(research),
            "keywords": keywords,
            "trending_references": trending,
            "outlier_references": outliers,
            "own_channel_references": channel_history,
            "evidence_status": {
                name: section.get("status", "UNKNOWN")
                for name, section in research.items()
                if isinstance(section, dict)
            },
        }

    @staticmethod
    def _merge_research_rows(
        existing: Any, collected: list[dict[str, Any]], *, key_fields: tuple[str, ...]
    ) -> list[dict[str, Any]]:
        rows = (
            [dict(item) for item in existing if isinstance(item, dict)]
            if isinstance(existing, list)
            else []
        )
        seen = {tuple(str(item.get(field, "")).casefold() for field in key_fields) for item in rows}
        for item in collected:
            key = tuple(str(item.get(field, "")).casefold() for field in key_fields)
            if key not in seen:
                rows.append(dict(item))
                seen.add(key)
        return rows

    @staticmethod
    def _extract_references(research: dict[str, Any], key: str) -> list[dict[str, Any]]:
        section = research.get(key)
        if not isinstance(section, dict):
            return []
        result = section.get("result")
        if isinstance(result, dict):
            payload: dict[str, Any] = (
                result["data"] if isinstance(result.get("data"), dict) else result
            )
            videos = payload.get("videos") or payload.get("results")
            if isinstance(videos, list):
                refs = []
                for item in videos:
                    if not isinstance(item, dict):
                        continue
                    refs.append(
                        {
                            "video_id": item.get("videoId", "UNKNOWN"),
                            "title": item.get("videoTitle", "UNKNOWN"),
                            "channel": item.get("channelTitle", "UNKNOWN"),
                            "vph": item.get("vph", "UNKNOWN"),
                            "views": item.get("viewCount", "UNKNOWN"),
                        }
                    )
                return refs
        return []

    def _extract_similar_patterns(self, research: dict[str, Any]) -> list[str]:
        patterns: list[str] = []
        for key in ("similar_videos", "similar_thumbnails"):
            refs = self._extract_references(research, key)
            for item in refs[:5]:
                patterns.append(f"{key}:{item['title']}")
        return patterns or ["SIMILAR_PATTERN_DATA_UNAVAILABLE"]

    @staticmethod
    def _merge_video_data(
        evidence: dict[str, Any], youtube_data: dict[str, Any] | None
    ) -> dict[str, Any]:
        video = {
            "video_id": evidence["video_id"],
            "title": evidence["title"],
            "description": None,
            "tags": [],
            "category_id": None,
            "published_at": None,
            "privacy_status": None,
            "duration_seconds": evidence["original_duration_seconds"],
            "view_count": None,
            "like_count": None,
            "comment_count": None,
            "thumbnails": {},
        }
        if youtube_data:
            for key, value in youtube_data.items():
                if value is not None:
                    video[key] = value
        return video

    @staticmethod
    def _score_timeline(timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        scored = []
        for segment in timeline:
            value = round(
                segment["action"] * 0.28
                + segment["tension"] * 0.25
                + segment["information"] * 0.12
                + segment["visual"] * 0.20
                + (
                    15
                    if segment["retention_risk"] == "LOW"
                    else 5
                    if segment["retention_risk"] == "MEDIUM"
                    else -10
                )
            )
            item = dict(segment)
            item["duration"] = item["end"] - item["start"]
            item["segment_value_score"] = max(0, min(100, value))
            scored.append(item)
        return scored

    @staticmethod
    def _select_hook(candidates: list[dict[str, Any]]) -> dict[str, Any]:
        scored = []
        for candidate in candidates:
            duration = candidate["end"] - candidate["start"]
            latest_watch_bonus = 8 if candidate["source"] == "VIDEO_WATCH" else 0
            duration_fit = 12 if 5 <= duration <= 20 else 4
            conflict = (
                30 if "confronto" in candidate["label"] or "combate" in candidate["label"] else 20
            )
            payoff = 28 if "final" in candidate["label"] or "queda" in candidate["label"] else 20
            curiosity = 14
            score = min(100, latest_watch_bonus + duration_fit + conflict + payoff + curiosity)
            scored.append({**candidate, "hook_score": score})
        return sorted(scored, key=lambda item: item["hook_score"], reverse=True)[0]

    def _extract_thumbnail_candidates(
        self, evidence: dict[str, Any], timeline: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Extract best thumbnail frame candidates from timeline key moments."""
        candidates = []

        # Use highest-scoring timeline moments as candidates
        high_value_segments = [
            seg
            for seg in timeline
            if seg.get("retention_risk") in ("LOW", "MEDIUM") and seg.get("decision") == "KEEP"
        ][:3]

        for idx, segment in enumerate(high_value_segments):
            # Use midpoint of segment as candidate timestamp
            timestamp = (
                segment.get("start", 0) + (segment.get("end", 10) - segment.get("start", 0)) // 2
            )
            candidates.append(
                {
                    "time": f"{timestamp // 60:02d}:{timestamp % 60:02d}",
                    "reason": f"{segment.get('event', 'Key moment')}: {segment.get('action', 'Action moment')}",
                    "source": "timeline_analysis",
                    "rank": idx,
                }
            )

        return candidates

    def _build_packaging(
        self,
        video: dict[str, Any],
        evidence: dict[str, Any],
        hook: dict[str, Any],
        timeline: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Build packaging (title, description, tags, thumbnail) from real evidence.

        FIX09: Uses TitleScorer for comprehensive multisource title evaluation.
        """
        if timeline is None:
            timeline = []
        # Derive title from narrative + trending keywords
        narrative = self._narrative_text(evidence.get("narrative", ""))
        keywords = evidence.get("keywords", [])
        trending = evidence.get("trending", [])

        # Extract top keywords for title
        top_keywords = []
        if keywords:
            top_keywords = [k.get("keyword", "") for k in keywords[:3] if k.get("keyword")]

        # Extract trending themes
        if trending:
            _trending_themes = [t.get("title", "")[:30] for t in trending[:2] if t.get("title")]

        # Build title candidates with multisource scoring (FIX09)
        narrative_snippet = (
            narrative.split(".")[0][:50] if narrative else video.get("title", "Gameplay")
        )
        title_candidates = []

        # Candidate 1: Narrative + Keywords (highest content match)
        title_parts_1 = [narrative_snippet] if narrative_snippet else [video.get("title", "Video")]
        title_parts_1 += top_keywords[:2]
        title_candidate_1 = " | ".join([p.strip() for p in title_parts_1 if p.strip()])[:100]
        title_candidates.append({"title": title_candidate_1})

        # Candidate 2: Keywords only (highest search opportunity)
        if top_keywords:
            title_candidate_2 = " | ".join(top_keywords[:3])[:100]
            title_candidates.append({"title": title_candidate_2})

        # Candidate 3: Original title as fallback (lowest risk)
        title_candidate_3 = video.get("title", "Gameplay")
        title_candidates.append({"title": title_candidate_3})

        # Candidate 4: Game + Platform + Hook pattern (SEO playbook format)
        if top_keywords:
            # Try to extract game name from first keyword
            game_name = top_keywords[0]
            hook_label = hook.get("label", "gameplay")[:30]
            title_candidate_4 = f"{game_name}: {hook_label}"
            title_candidates.append({"title": title_candidate_4})

        # Use TitleScorer to rank candidates based on multisource evidence (FIX09)
        ranked_candidates = self.title_scorer.rank_candidates(
            title_candidates,
            keywords=keywords,
            trending=trending,
            narrative=narrative,
            timeline=timeline,
            learned_patterns=self._load_learned_patterns(),
        )

        # Build title_candidates output with scores from multisource evaluation
        title_candidates_with_scores = []
        for ranked in ranked_candidates:
            title_candidates_with_scores.append(
                {
                    "title": ranked["title"],
                    "score": ranked["score"],
                    "criteria": f"MULTISOURCE_SCORE: {ranked['score']} - "
                    f"Search {ranked['details'].get('SEARCH_SCORE', 0)} | "
                    f"Narrative {ranked['details'].get('NARRATIVE_ALIGNMENT', 0)} | "
                    f"Trend {ranked['details'].get('TREND_ALIGNMENT', 0)} | "
                    f"Retention {ranked['details'].get('RETENTION_QUALITY', 0)} | "
                    f"Structure {ranked['details'].get('STRUCTURE_QUALITY', 0)}",
                }
            )

        # With no relevant market rows, keep the existing package intact. A
        # content summary alone is not search evidence for a new title or tags.
        has_relevant_market_evidence = bool(keywords or trending or evidence.get("outliers"))
        title_after = (
            ranked_candidates[0]["title"]
            if ranked_candidates and has_relevant_market_evidence
            else video.get("title", "Video")
        )

        # Build description from narrative
        description_after = (
            narrative or video.get("description", "")
            if has_relevant_market_evidence
            else video.get("description", "") or narrative
        )

        # Build tags from keywords, capped by the shared TAGS_MAX source of
        # truth (config/knowledge/youtube_seo.yaml's tags_max), unifying this
        # cap with packaging_optimizer.py's _build_tags.
        tags_after = (
            list(
                dict.fromkeys(
                    tag
                    for tag in top_keywords + [k.get("keyword", "") for k in keywords[3:5]]
                    if isinstance(tag, str) and tag.strip()
                )
            )[:TAGS_MAX]
            if has_relevant_market_evidence
            else list(video.get("tags") or [])
        )

        # Extract thumbnail candidates from timeline
        thumbnail_candidates = self._extract_thumbnail_candidates(evidence, timeline)

        return {
            "title_before": video.get("title"),
            "title_after": title_after,
            "description_before": video.get("description"),
            "description_after": description_after,
            "tags_before": video.get("tags") or [],
            "tags_after": tags_after,
            "thumbnail": {
                "concept": f"High-tension moment from {narrative_snippet}. Viewer should understand the action or stakes immediately.",
                "frame_candidates": thumbnail_candidates,
                "text": "",
                "visual_hierarchy": "Action first, context second",
                "ctr_hypothesis": "Content-driven thumbnail from real video moments",
            },
            "title_scores": {
                "SEARCH_SCORE": ranked_candidates[0]["details"].get("SEARCH_SCORE", 70)
                if ranked_candidates
                else 50,
                "CTR_HYPOTHESIS": ranked_candidates[0]["details"].get("NARRATIVE_ALIGNMENT", 65)
                if ranked_candidates
                else 50,
                "CONTENT_MATCH": ranked_candidates[0]["details"].get("NARRATIVE_ALIGNMENT", 85)
                if ranked_candidates
                else 60,
                "TREND_MATCH": ranked_candidates[0]["details"].get("TREND_ALIGNMENT", 75)
                if ranked_candidates
                else 50,
                "COMPETITION_OPPORTUNITY": ranked_candidates[0]["details"].get("SEARCH_SCORE", 70)
                if ranked_candidates
                else 50,
                "TITLE_SCORE": ranked_candidates[0]["score"] if ranked_candidates else 60,
            },
            "hook_source": hook.get("source", "UNKNOWN"),
            "evidence_sources": list(
                dict.fromkeys(
                    [
                        evidence.get("source_evidence", {}).get("analysis_source", "UNKNOWN"),
                        *[item.get("source", "UNKNOWN") for item in keywords],
                        *[item.get("source", "UNKNOWN") for item in trending],
                    ]
                )
            )
            or ["NO_MARKET_RESEARCH_EVIDENCE"],
            # SEO MAX scoring inputs (real evidence, not invented)
            "keywords": keywords,
            "trending": trending,
            "narrative": narrative,
            "timeline": timeline,
            "title_candidates": title_candidates_with_scores,  # FIX09: Now includes multisource scores
        }

    @staticmethod
    def _build_edit_metrics(
        original_duration: int,
        target_duration: int,
        keep_segments: list[dict[str, Any]],
        cut_segments: list[dict[str, Any]],
    ) -> dict[str, Any]:
        relevant_seconds = sum(segment["duration"] for segment in keep_segments)
        downtime_seconds = sum(segment["duration"] for segment in cut_segments)
        action_density_before = relevant_seconds / original_duration if original_duration else 0
        action_density_after = relevant_seconds / target_duration if target_duration else 0
        downtime_percent_before = downtime_seconds / original_duration if original_duration else 0
        return {
            "action_density_before": round(action_density_before, 3),
            "action_density_after": round(action_density_after, 3),
            "downtime_seconds_before": downtime_seconds,
            "downtime_percent_before": round(downtime_percent_before, 3),
            "downtime_budget": {
                "status": "UNAVAILABLE_NO_RELEVANT_COMPARABLE_WATCH",
                "source": [],
                "note": "No relevant comparable video was watched in this evidence set.",
            },
            "our_video_vs_niche_winners": {
                "status": "UNAVAILABLE_NO_RELEVANT_COMPARABLE_WATCH",
                "own_video_action_density_before_percent": round(action_density_before * 100, 1),
                "planned_action_density_after_percent": round(action_density_after * 100, 1),
                "own_video_downtime_before_percent": round(downtime_percent_before * 100, 1),
                "own_video_duration_seconds": original_duration,
                "planned_duration_seconds": target_duration,
            },
        }

    def _build_studio_cut_plan(
        self,
        video_id: str,
        original_duration: int,
        target_duration: int,
        cut_segments: list[dict[str, Any]],
        keep_segments: list[dict[str, Any]],
    ) -> dict[str, Any]:
        removed_duration = original_duration - target_duration
        cuts = []
        removed_before = 0
        for index, segment in enumerate(
            sorted(cut_segments, key=lambda item: item["start"]), start=1
        ):
            expected_position = segment["start"] - removed_before
            cuts.append(
                {
                    "index": index,
                    "source_timecode": f"{self._fmt(segment['start'])}-{self._fmt(segment['end'])}",
                    "expected_final_timecode": self._fmt(max(0, expected_position)),
                    "duration": segment["duration"],
                    "content": segment["event"],
                    "reason": "Does not sufficiently increase retention probability compared with action/tension segments.",
                    "evidence": ["OWN_VIDEO_WATCH"],
                }
            )
            removed_before += segment["duration"]

        keeps = []
        removed_before = 0
        cut_segments_sorted = sorted(cut_segments, key=lambda item: item["start"])
        for index, segment in enumerate(
            sorted(keep_segments, key=lambda item: item["start"]), start=1
        ):
            while cut_segments_sorted and cut_segments_sorted[0]["end"] <= segment["start"]:
                removed_before += cut_segments_sorted.pop(0)["duration"]
            keeps.append(
                {
                    "index": index,
                    "source_timecode": f"{self._fmt(segment['start'])}-{self._fmt(segment['end'])}",
                    "expected_final_timecode": f"{self._fmt(segment['start'] - removed_before)}-{self._fmt(segment['end'] - removed_before)}",
                    "duration": segment["duration"],
                    "content": segment["event"],
                    "reason": "Preserves action, tension, necessary context, progression, or payoff.",
                    "evidence": ["OWN_VIDEO_WATCH"],
                }
            )

        return {
            "video_id": video_id,
            "edit_execution_mode": "YOUTUBE_STUDIO_TRIM",
            "original_duration": original_duration,
            "expected_final_duration": target_duration,
            "removed_duration": removed_duration,
            "reduction_percent": round((removed_duration / original_duration) * 100, 1)
            if original_duration
            else 0,
            "cuts": cuts,
            "keeps": keeps,
            "preview_required": True,
            "studio_save": "HUMAN_APPROVAL_REQUIRED",
            "preview_checklist": [
                "nenhuma ação importante removida",
                "nenhum diálogo essencial cortado",
                "início faz sentido",
                "transições aceitáveis",
                "áudio não ficou abrupto demais",
                "final faz sentido",
                "duração final compatível",
            ],
        }

    def _score_seo_max(self, proposal: dict[str, Any]) -> dict[str, int]:
        """Score SEO quality based on real multisource evidence signals (FIX09).

        Uses TitleScorer's multisource evaluation for TITLE_SCORE instead of hardcoded values.
        """
        title_scores = proposal.get("title_scores", {})
        keywords = proposal.get("keywords", [])
        trending = proposal.get("trending", [])
        narrative = proposal.get("narrative", "")
        timeline = proposal.get("timeline", [])

        # Derive scores from evidence signals
        # FIX09: Use TITLE_SCORE from multisource evaluation instead of guessing
        scores = {
            "CONTENT_MATCH": title_scores.get(
                "CONTENT_MATCH", min(95, 60 + len(narrative.split()) // 20)
            ),
            "SEARCH_OPPORTUNITY": title_scores.get("SEARCH_SCORE", min(90, 50 + len(keywords) * 5)),
            "TITLE_SCORE": title_scores.get(
                "TITLE_SCORE", 70
            ),  # FIX09: Real multisource title score
            "CTR_HYPOTHESIS": title_scores.get("CTR_HYPOTHESIS", 60),
            "RETENTION_HYPOTHESIS": min(90, 65 + len(timeline) * 3),
            "TREND_MATCH": title_scores.get("TREND_MATCH", min(85, 50 + len(trending) * 10)),
            "COMPETITION_POSITION": title_scores.get("COMPETITION_OPPORTUNITY", 65),
            "THUMBNAIL_ALIGNMENT": title_scores.get("CONTENT_MATCH", 70),
            "METADATA_QUALITY": min(90, 70 + (len(proposal.get("tags_after", [])) * 2)),
        }
        # FIX09: Weight TITLE_SCORE more heavily in final SEO score
        weighted_sum = (
            (scores.get("TITLE_SCORE", 70) * 0.25)
            + (scores.get("SEARCH_OPPORTUNITY", 50) * 0.20)
            + (scores.get("CONTENT_MATCH", 60) * 0.20)
            + (scores.get("CTR_HYPOTHESIS", 60) * 0.15)
            + (scores.get("RETENTION_HYPOTHESIS", 65) * 0.10)
            + (scores.get("TREND_MATCH", 50) * 0.10)
        )
        scores["SEO_MAX_SCORE"] = round(weighted_sum)
        return scores

    def _write_changeset(
        self,
        video_id: str,
        video: dict[str, Any],
        evidence: dict[str, Any],
        timeline: list[dict[str, Any]],
        hook: dict[str, Any],
        proposal: dict[str, Any],
        seo_score: dict[str, int],
        target_duration: int,
        edit_metrics: dict[str, Any],
        studio_cut_plan: dict[str, Any],
    ) -> dict[str, Any]:
        changeset = {
            "video_id": video_id,
            "state": "READY_FOR_REVIEW",
            "dry_run": True,
            "remote_write": "NOT_EXECUTED",
            "generation_engine": "YOUTUBE_MAX_OPTIMIZER_RULE_ENGINE",
            "analysis_mode": "METADATA_ANALYTICS_AND_VIDEO_WATCH",
            "before": video,
            "content_reality": evidence["narrative"],
            "timeline": timeline,
            "cut_plan": {
                "original_duration_seconds": evidence["original_duration_seconds"],
                "target_duration_seconds": target_duration,
                "reduction_seconds": evidence["original_duration_seconds"] - target_duration,
            },
            "edit_metrics": edit_metrics,
            "studio_cut_plan": studio_cut_plan,
            "hook": hook,
            "after": {
                "title": proposal["title_after"],
                "description": proposal["description_after"],
                "tags": proposal["tags_after"],
            },
            "market_research": evidence.get("market_research", {}),
            "evidence": {
                "source_provenance": evidence.get("source_evidence", {}).get("sources", {}),
                "source_artifact": evidence.get("source_evidence", {}).get("evidence_artifact"),
                "source_status": evidence.get("source_evidence", {}).get("research_status", {}),
                "analytics": evidence.get("analytics", {}),
                "market_research": evidence.get("market_research", {}),
                "channel_learning_prior": evidence.get("market_research", {}).get(
                    "channel_learning_prior", {}
                ),
                "evidence_sources": proposal.get("evidence_sources", []),
            },
            "thumbnail": proposal["thumbnail"],
            "seo_max_score": seo_score,
            "preserved": {
                "categoryId": video.get("category_id"),
                "privacyStatus": video.get("privacy_status"),
                "publishedAt": video.get("published_at"),
            },
        }
        payload = json.dumps(changeset, sort_keys=True, ensure_ascii=True).encode("utf-8")
        changeset["checksum_sha256"] = hashlib.sha256(payload).hexdigest()
        changeset["changeset_id"] = f"{video_id}-max-{changeset['checksum_sha256'][:12]}"
        path = self.project_root / "storage" / "changesets" / f"{changeset['changeset_id']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(changeset, indent=2, ensure_ascii=False, sort_keys=True))
        changeset["path"] = str(path)
        return changeset

    def _format_report(
        self,
        video: dict[str, Any],
        evidence: dict[str, Any],
        timeline: list[dict[str, Any]],
        hook: dict[str, Any],
        keep_segments: list[dict[str, Any]],
        cut_segments: list[dict[str, Any]],
        original_duration: int,
        target_duration: int,
        proposal: dict[str, Any],
        seo_score: dict[str, int],
        changeset: dict[str, Any],
        edit_metrics: dict[str, Any],
        studio_cut_plan: dict[str, Any],
    ) -> str:
        reduction = original_duration - target_duration
        reduction_pct = round((reduction / original_duration) * 100, 1) if original_duration else 0
        return "\n".join(
            [
                "YOUTUBE MAX OPTIMIZER",
                "",
                "VIDEO:",
                f"ID: {video.get('video_id')}",
                f"Title: {video.get('title')}",
                f"Published: {video.get('published_at') or 'UNKNOWN'}",
                f"Privacy: {video.get('privacy_status') or 'UNKNOWN'}",
                f"Duration: {self._fmt(original_duration)}",
                f"Views: {video.get('view_count') if video.get('view_count') is not None else 'UNKNOWN'}",
                "",
                "CONTENT REALITY",
                "Narrative:",
                self._bullets(evidence["narrative"]),
                "",
                f"ORIGINAL DURATION: {self._fmt(original_duration)}",
                f"TARGET DURATION: {self._fmt(target_duration)}",
                f"REDUCTION: {self._fmt(reduction)} ({reduction_pct}%)",
                "",
                "ACTION DENSITY:",
                f"BEFORE: {round(edit_metrics['action_density_before'] * 100, 1)}%",
                f"AFTER: {round(edit_metrics['action_density_after'] * 100, 1)}%",
                "",
                "DOWNTIME BUDGET:",
                json.dumps(edit_metrics["downtime_budget"], ensure_ascii=False),
                "",
                "OUR_VIDEO vs NICHE_WINNERS:",
                json.dumps(edit_metrics["our_video_vs_niche_winners"], ensure_ascii=False),
                "",
                "CUT:",
                self._format_segments(cut_segments),
                "",
                "KEEP:",
                self._format_segments(keep_segments),
                "",
                "HOOK:",
                f"{self._fmt(hook['start'])}-{self._fmt(hook['end'])} | HOOK_SCORE {hook['hook_score']} | {hook['label']} | SOURCE {hook['source']}",
                "",
                "KEYWORD DATA:",
                self._format_keywords(evidence["keywords"]),
                "",
                "TRENDING REFERENCES:",
                self._format_refs(evidence["trending"]),
                "",
                "OUTLIER REFERENCES:",
                self._format_refs(evidence["outliers"]),
                "",
                "SIMILAR VIDEO PATTERNS:",
                self._bullets(evidence["similar_patterns"]),
                "",
                "ANALYTICS:",
                self._format_analytics(evidence["analytics"]),
                "",
                f"TITLE BEFORE: {proposal['title_before']}",
                f"TITLE AFTER: {proposal['title_after']}",
                "",
                f"DESCRIPTION BEFORE: {proposal['description_before'] or 'UNKNOWN'}",
                f"DESCRIPTION AFTER: {proposal['description_after']}",
                "",
                f"TAGS BEFORE: {proposal['tags_before']}",
                f"TAGS AFTER: {proposal['tags_after']}",
                "",
                "THUMBNAIL:",
                json.dumps(proposal["thumbnail"], ensure_ascii=False),
                "",
                "SEO MAX SCORE:",
                json.dumps(seo_score, ensure_ascii=False),
                "",
                "EVIDENCE:",
                self._bullets(proposal["evidence_sources"]),
                "",
                "SOURCE PROVENANCE:",
                json.dumps(
                    evidence.get("source_evidence", {}).get("sources", {}),
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                "",
                "SOURCE ARTIFACT:",
                json.dumps(
                    evidence.get("source_evidence", {}).get("evidence_artifact"),
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                "SEO EVIDENCE SUMMARY:",
                json.dumps(
                    {
                        "market_sources": evidence.get("source_evidence", {}).get(
                            "market_research_sources", {}
                        ),
                        "keyword_count": len(evidence.get("keywords", [])),
                        "own_channel_reference_count": len(evidence.get("channel_history", [])),
                        "analytics_status": evidence.get("analytics", {}).get("status", "UNKNOWN"),
                        "analytics_search_terms": len(
                            evidence.get("analytics", {}).get("search_terms", [])
                        ),
                        "analytics_traffic_sources": len(
                            evidence.get("analytics", {}).get("traffic_sources", [])
                        ),
                        "analytics_video_rows": len(
                            evidence.get("analytics", {}).get("recent_videos", [])
                        ),
                        "vidiq_status": evidence.get("source_evidence", {})
                        .get("market_research_sources", {})
                        .get("vidiq", "NOT_REPORTED"),
                        "market_relevance": evidence.get("source_evidence", {}).get(
                            "market_relevance", {}
                        ),
                        "rejected_market_evidence_count": len(
                            evidence.get("market_research", {}).get("rejected_evidence", [])
                        ),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                "",
                "YOUTUBE STUDIO CUT PLAN:",
                self._format_studio_cut_plan(studio_cut_plan),
                "",
                "EDIT EXECUTION:",
                studio_cut_plan["edit_execution_mode"],
                "",
                "PREVIEW_REQUIRED:",
                str(studio_cut_plan["preview_required"]).upper(),
                "",
                "STUDIO_SAVE:",
                studio_cut_plan["studio_save"],
                "",
                "CHANGESET:",
                changeset["changeset_id"],
                "",
                "STATUS:",
                "READY_FOR_REVIEW",
                "",
                "REMOTE WRITE:",
                "NOT EXECUTED",
            ]
        )

    @staticmethod
    def _fmt(seconds: int | float) -> str:
        seconds = int(seconds)
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        return f"{hours:02}:{minutes:02}:{secs:02}"

    def _format_segments(self, segments: list[dict[str, Any]]) -> str:
        lines = []
        for i, segment in enumerate(segments, start=1):
            lines.append(
                f"{i:02}. {self._fmt(segment['start'])}-{self._fmt(segment['end'])} "
                f"({self._fmt(segment['duration'])}) | {segment['decision']} | "
                f"VALUE {segment['segment_value_score']} | {segment['event']} | SOURCE {segment['source']}"
            )
        return "\n".join(lines) if lines else "NONE"

    def _format_studio_cut_plan(self, plan: dict[str, Any]) -> str:
        lines = [
            f"VIDEO_ID: {plan['video_id']}",
            f"ORIGINAL_DURATION: {self._fmt(plan['original_duration'])}",
            f"EXPECTED_FINAL_DURATION: {self._fmt(plan['expected_final_duration'])}",
            f"REMOVED_DURATION: {self._fmt(plan['removed_duration'])}",
            f"REDUCTION_PERCENT: {plan['reduction_percent']}%",
        ]
        for cut in plan["cuts"]:
            lines.extend(
                [
                    f"CUT {cut['index']:02}",
                    f"REMOVE SOURCE_TIMECODE {cut['source_timecode']}",
                    f"EXPECTED_FINAL_TIMECODE {cut['expected_final_timecode']}",
                    f"reason: {cut['reason']}",
                    f"evidence: {', '.join(cut['evidence'])}",
                ]
            )
        for keep in plan["keeps"]:
            lines.extend(
                [
                    f"KEEP {keep['index']:02}",
                    f"SOURCE_TIMECODE {keep['source_timecode']}",
                    f"EXPECTED_FINAL_TIMECODE {keep['expected_final_timecode']}",
                    f"reason: {keep['reason']}",
                    f"evidence: {', '.join(keep['evidence'])}",
                ]
            )
        lines.append("PREVIEW_CHECKLIST:")
        lines.extend(f"- {item}" for item in plan["preview_checklist"])
        return "\n".join(lines)

    @staticmethod
    def _format_keywords(keywords: list[dict[str, Any]]) -> str:
        return "\n".join(
            f"- {item.get('keyword', 'UNKNOWN')} | market {item.get('market', 'UNKNOWN')} | source {item.get('source', 'UNKNOWN')} | "
            f"volume {item.get('volume', 'UNKNOWN')} | competition {item.get('competition', 'UNKNOWN')} | "
            f"overall {item.get('overall', 'UNKNOWN')} | estimated {item.get('estimated_monthly_search', 'UNKNOWN')} | "
            f"country volume {item.get('country_volume', 'UNKNOWN')}"
            for item in keywords
        )

    @staticmethod
    def _format_refs(refs: list[dict[str, Any]]) -> str:
        return "\n".join(
            f"- {item.get('video_id', 'UNKNOWN')} | {item.get('title', 'UNKNOWN')} | {item.get('channel', 'UNKNOWN')} | "
            f"source {item.get('source', 'UNKNOWN')} | region {item.get('region_code', item.get('region', 'UNKNOWN'))} | "
            f"VPH {item.get('vph', 'UNKNOWN')} | views {item.get('views', 'UNKNOWN')}"
            for item in refs
        )

    @staticmethod
    def _format_analytics(analytics: dict[str, Any]) -> str:
        status = analytics.get("status", "UNKNOWN")
        lines = [f"status: {status}", str(analytics.get("retention", "RETENTION_DATA_UNAVAILABLE"))]
        for row in analytics.get("traffic_sources", []):
            if not isinstance(row, dict):
                continue
            source = row.get("source") or row.get("insightTrafficSourceType") or "UNKNOWN_SOURCE"
            values = [f"views {row['views']}"] if row.get("views") is not None else []
            if row.get("average_view_duration_seconds") is not None:
                values.append(f"AVD {row['average_view_duration_seconds']}s")
            if row.get("average_view_percentage") is not None:
                values.append(f"AVP {row['average_view_percentage']}%")
            elif row.get("estimatedMinutesWatched") is not None:
                values.append(f"watch time {row['estimatedMinutesWatched']} min")
            lines.append(f"- {source}" + (f" | {' | '.join(values)}" if values else ""))
        for row in analytics.get("recent_videos", []):
            if not isinstance(row, dict):
                continue
            metrics = []
            for key, label in (
                ("views", "views"),
                ("averageViewDuration", "AVD seconds"),
                ("averageViewPercentage", "AVP percent"),
                ("impressionsClickThroughRate", "CTR"),
                ("estimatedMinutesWatched", "watch minutes"),
            ):
                if row.get(key) is not None:
                    metrics.append(f"{label} {row[key]}")
            lines.append(
                f"- video {row.get('video_id', 'UNKNOWN')}"
                + (f" | {' | '.join(metrics)}" if metrics else "")
            )
        return "\n".join(lines)

    @staticmethod
    def _bullets(items: list[str] | str) -> str:
        if isinstance(items, str):
            items = [items]
        return "\n".join(f"- {item}" for item in items)
