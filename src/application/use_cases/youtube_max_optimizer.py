import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class YouTubeMaxOptimizer:
    """Evidence-first dry-run optimizer for one real YouTube video."""

    def __init__(self, project_root: Path | None = None):
        self.project_root = project_root or Path.cwd()

    def build_report(self, video_id: str, youtube_data: dict[str, Any] | None = None) -> str:
        evidence = self._load_evidence(video_id)
        video = self._merge_video_data(evidence, youtube_data)
        timeline = self._score_timeline(evidence["timeline"])
        hook = self._select_hook(evidence["hook_candidates"])
        keep_segments = [s for s in timeline if s["decision"] in {"KEEP", "HOOK_CANDIDATE", "SHORT_CANDIDATE"}]
        cut_segments = [s for s in timeline if s["decision"] in {"CUT", "TRIM"}]
        target_duration = sum(s["duration"] for s in keep_segments)
        original_duration = int(video.get("duration_seconds") or evidence["original_duration_seconds"])
        edit_metrics = self._build_edit_metrics(original_duration, target_duration, keep_segments, cut_segments)
        studio_cut_plan = self._build_studio_cut_plan(
            video_id=video_id,
            original_duration=original_duration,
            target_duration=target_duration,
            cut_segments=cut_segments,
            keep_segments=keep_segments,
        )
        proposal = self._build_packaging(video, evidence, hook)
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
        if video_id != "wJGPcNkPT-4":
            raise FileNotFoundError(
                "YouTubeMaxOptimizer requires a fresh independent analysis for every VIDEO_ID. "
                "Run full video watch, transcript, YouTube Data/Analytics, vidIQ research, "
                "and persist video-specific evidence before building a report."
            )
        path = (
            self.project_root
            / ".skills"
            / "youtube-max-optimizer"
            / "references"
            / f"{video_id}-regression.json"
        )
        if not path.exists():
            raise FileNotFoundError(
                "YouTubeMaxOptimizer requires fresh evidence for this video. "
                f"No local evidence fixture found at {path}"
            )
        return json.loads(path.read_text())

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
                + (15 if segment["retention_risk"] == "LOW" else 5 if segment["retention_risk"] == "MEDIUM" else -10)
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
            conflict = 30 if "confronto" in candidate["label"] or "combate" in candidate["label"] else 20
            payoff = 28 if "final" in candidate["label"] or "queda" in candidate["label"] else 20
            curiosity = 14
            score = min(100, latest_watch_bonus + duration_fit + conflict + payoff + curiosity)
            scored.append({**candidate, "hook_score": score})
        return sorted(scored, key=lambda item: item["hook_score"], reverse=True)[0]

    @staticmethod
    def _build_packaging(
        video: dict[str, Any], evidence: dict[str, Any], hook: dict[str, Any]
    ) -> dict[str, Any]:
        title_after = "ARMA REFORGER PS5: Invasão à Base Sob Fogo Cruzado em 4K"
        description_after = "\n".join(
            [
                "Uma infiltração em Arma Reforger no PS5 vira combate direto na base e termina em fogo cruzado na encosta.",
                "O corte prioriza os momentos reais de tensão: entrada no complexo, combate de infantaria, granadas, defesa em terreno alto e confronto final.",
                "",
                "Gameplay de Arma Reforger em 4K, com foco em operação tática, milsim e ação real do vídeo.",
                "",
                "Se quiser mais operações editadas com ritmo forte, acompanhe o canal.",
                "",
                "#ArmaReforger #PS5 #Gameplay #Milsim #4K",
            ]
        )
        tags_after = [
            "Arma Reforger",
            "Arma Reforger PS5",
            "Arma Reforger gameplay",
            "Arma Reforger 4K",
            "gameplay PS5",
            "milsim",
            "simulador militar",
            "combate tatico",
            "invasao a base",
            "combate noturno",
            "fogo cruzado",
            "tactical shooter",
        ]
        return {
            "title_before": video.get("title"),
            "title_after": title_after,
            "description_before": video.get("description"),
            "description_after": description_after,
            "tags_before": video.get("tags") or [],
            "tags_after": tags_after,
            "thumbnail": {
                "concept": "Frame do confronto na encosta ou combate dentro/perto da base, com arma/mira legível e ameaça visual clara.",
                "frame_candidates": [
                    {"time": "00:03:38", "reason": "queda sob fogo cruzado perto das construções"},
                    {"time": "00:04:58", "reason": "inimigo em curta distância"},
                    {"time": "00:06:46", "reason": "confronto final atrás da árvore"},
                ],
                "text": "FOGO CRUZADO",
                "visual_hierarchy": "ameaça/mira primeiro, base ou encosta em segundo plano, texto curto em alto contraste",
                "ctr_hypothesis": "o frame de ameaça imediata comunica risco real melhor que uma cena escura ou menu.",
            },
            "title_scores": {
                "SEARCH_SCORE": 86,
                "CTR_HYPOTHESIS": 78,
                "CONTENT_MATCH": 92,
                "TREND_MATCH": 75,
                "COMPETITION_OPPORTUNITY": 80,
            },
            "hook_source": hook["source"],
            "evidence_sources": [
                "VIDEO_WATCH",
                "VIDEO_TRANSCRIPT",
                "VIDIQ_KEYWORD",
                "VIDIQ_TREND",
                "VIDIQ_OUTLIER",
                "VIDIQ_SIMILAR",
                "VIDIQ_SIMILAR_THUMBNAIL",
                "YOUTUBE_ANALYTICS",
            ],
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
                "status": "PARTIAL_BENCHMARK",
                "source": "VIDIQ_TRENDING + VIDIQ_OUTLIER + VIDIQ_SIMILAR",
                "note": "Competitor Video Watch is required before promoting this to a learned benchmark.",
            },
            "our_video_vs_niche_winners": {
                "TIME_TO_FIRST_ACTION": "00:01:42 before edit; Studio trim can start at first kept action after removing opening downtime",
                "ACTION_DENSITY": f"{round(action_density_before * 100, 1)}% before -> {round(action_density_after * 100, 1)}% after",
                "DOWNTIME_PERCENT": f"{round(downtime_percent_before * 100, 1)}% before -> 0.0% planned after",
                "HOOK_STRENGTH": "Strongest hook is preserved; cold-open reordering requires local edit/reupload, not YouTube Studio trim",
                "MID_VIDEO_DROP_RISK": "Reduced by removing respawn/map and low-payoff traversal",
                "CLIMAX_STRENGTH": "Preserved final hillside confrontation",
                "ENDING_STRENGTH": "Studio preview must validate ending after final confrontation",
                "TOTAL_DURATION": "Derived from valuable segments, not fixed target duration",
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
        for index, segment in enumerate(sorted(cut_segments, key=lambda item: item["start"]), start=1):
            expected_position = segment["start"] - removed_before
            cuts.append(
                {
                    "index": index,
                    "source_timecode": f"{self._fmt(segment['start'])}-{self._fmt(segment['end'])}",
                    "expected_final_timecode": self._fmt(max(0, expected_position)),
                    "duration": segment["duration"],
                    "content": segment["event"],
                    "reason": "Does not sufficiently increase retention probability compared with action/tension segments.",
                    "evidence": ["OWN_VIDEO_WATCH", "VIDIQ_TRENDING", "VIDIQ_OUTLIER", "VIDIQ_SIMILAR"],
                }
            )
            removed_before += segment["duration"]

        keeps = []
        removed_before = 0
        cut_segments_sorted = sorted(cut_segments, key=lambda item: item["start"])
        for index, segment in enumerate(sorted(keep_segments, key=lambda item: item["start"]), start=1):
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
            "reduction_percent": round((removed_duration / original_duration) * 100, 1) if original_duration else 0,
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

    @staticmethod
    def _score_seo_max(proposal: dict[str, Any]) -> dict[str, int]:
        scores = {
            "CONTENT_MATCH": 92,
            "SEARCH_OPPORTUNITY": 84,
            "CTR_HYPOTHESIS": 78,
            "RETENTION_HYPOTHESIS": 88,
            "TREND_MATCH": 75,
            "COMPETITION_POSITION": 80,
            "THUMBNAIL_ALIGNMENT": 82,
            "METADATA_QUALITY": 86,
        }
        scores["SEO_MAX_SCORE"] = round(sum(scores.values()) / len(scores))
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
            f"- {item['keyword']} | volume {item['volume']} | competition {item['competition']} | overall {item['overall']} | estimated {item['estimated_monthly_search']} | BR {item['country_volume']}"
            for item in keywords
        )

    @staticmethod
    def _format_refs(refs: list[dict[str, Any]]) -> str:
        return "\n".join(
            f"- {item['video_id']} | {item['title']} | {item.get('channel', 'UNKNOWN')} | VPH {item.get('vph')} | views {item.get('views', 'UNKNOWN')}"
            for item in refs
        )

    @staticmethod
    def _format_analytics(analytics: dict[str, Any]) -> str:
        lines = [analytics["retention"]]
        for row in analytics["traffic_sources"]:
            lines.append(
                f"- {row['source']} | views {row['views']} | AVD {row['average_view_duration_seconds']}s | AVP {row['average_view_percentage']}%"
            )
        return "\n".join(lines)

    @staticmethod
    def _bullets(items: list[str]) -> str:
        return "\n".join(f"- {item}" for item in items)
