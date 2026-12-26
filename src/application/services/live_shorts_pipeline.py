"""Local, evidence-first pipeline for extracting Shorts from recorded live streams.

This module deliberately stops at ``READY_FOR_REVIEW``.  It has no client, method,
or import capable of writing to YouTube (or any other remote service).  The persisted
workspace is suitable for a separate, explicitly approved publication workflow.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, overload

import yaml

from src.application.services.short_composition import (
    _cta_action_categories,
    select_cta,
)
from src.application.services.shorts_experiment import MIN_SCORE, score_candidate
from src.infrastructure.video.ffprobe import FFProbeWrapper, VideoProbeResult


class PipelineGateError(ValueError):
    """Raised when an evidence or quality gate prevents a state transition."""


class PipelineState(StrEnum):
    """Persisted local states; publication is intentionally not represented."""

    CAPTURED = "CAPTURED"
    ANALYZED = "ANALYZED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"


@dataclass(frozen=True)
class CandidateMarker:
    """A factual, timestamped observation made against the source recording."""

    start: float
    end: float
    event_type: str
    factual_summary: str
    enemy_visible: bool
    threat: bool
    payoff: bool
    humor: bool
    visual_beats: tuple[dict[str, Any], ...]
    event_rubric: dict[str, Any]


@dataclass(frozen=True)
class VisualBeat:
    """Frame-backed proof of one narrative beat in the source recording."""

    type: str
    timestamp: float
    observed_description: str
    frame_path: str
    frame_sha256: str


@dataclass(frozen=True)
class EventRubric:
    """Editorial score and hard-gate result for one candidate."""

    category: str
    scores: dict[str, int]
    total: int
    hard_gates: dict[str, bool]
    rejection_reasons: tuple[str, ...]


@dataclass(frozen=True)
class RenderQC:
    """Perceptual and technical proof that a vertical render preserves gameplay."""

    retained_fov_percent: float
    gameplay_rect: dict[str, int]
    layout_mode: str
    no_crop: bool
    upscaled: bool
    comparison_frames: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class RecordingBrief:
    """Purpose-built PS5 recording plan used when no live candidate passes."""

    objective: str
    preparation: tuple[str, ...]
    shots: tuple[dict[str, Any], ...]
    on_screen_text: tuple[str, ...]
    payoff: str
    checklist: tuple[str, ...]


_STATE_ORDER = {
    PipelineState.CAPTURED: 0,
    PipelineState.ANALYZED: 1,
    PipelineState.REVIEW_REQUIRED: 2,
    PipelineState.READY_FOR_REVIEW: 3,
}

_INTENSE_EVENT_TYPES = {
    "ambush",
    "close_combat",
    "combat",
    "enemy_contact",
    "firefight",
    "intense_combat",
    "kill",
    "near_death",
    "sniper",
    "tactical_combat",
}

_WEAK_EVENT_TYPES = {
    "downtime",
    "fraco",
    "idle",
    "lento",
    "low_intensity",
    "slow",
    "walking",
    "weak",
}

_ACCEPTED_EVENT_CATEGORIES = {
    "explosion_or_destruction",
    "ambush_kill_or_near_death",
    "funny_failure_with_consequence",
    "difficult_skill_with_risk_and_resolution",
    "demonstrated_micro_tip",
    "controlled_comparison_or_test",
    "tactical_coordination_with_immediate_consequence",
}

_REQUIRED_VISUAL_BEATS = {"hook", "escalation", "climax", "payoff"}
_RUBRIC_SCORE_FIELDS = {
    "clarity",
    "hook_strength",
    "risk",
    "progression",
    "payoff",
    "final_legibility",
}

_YOUTUBE_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HASHTAG_PATTERN = re.compile(r"#\w+", re.UNICODE)
_DEFAULT_MAX_HASHTAGS = 12
_TAG_LIST_MAX_CHARS = 500
_SHORTS_EDITORIAL_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "knowledge" / "shorts_editorial.yaml"
)


def _max_hashtags() -> int:
    """Read the hashtag ceiling from editorial policy, falling back to the default."""
    try:
        config = yaml.safe_load(_SHORTS_EDITORIAL_PATH.read_text(encoding="utf-8"))
        value = int(config["seo"]["max_hashtags"])
    except (OSError, KeyError, TypeError, ValueError):
        return _DEFAULT_MAX_HASHTAGS
    return value if value > 0 else _DEFAULT_MAX_HASHTAGS


def _game_entry_for(game: str | None) -> Mapping[str, Any]:
    """Resolve the per-media game entry or configured generic defaults."""
    from src.application.services.series_templates import SeriesTemplates

    templates = SeriesTemplates.load()
    return templates.match(game) or dict(templates.defaults)


def _game_display_name(game: str | None) -> str:
    entry = _game_entry_for(game)
    return str(entry.get("display_name", "")).strip()


def _default_recording_objective(game: str | None) -> str:
    entry = _game_entry_for(game)
    objective = str(entry.get("shorts_recording_objective", "")).strip()
    if objective:
        return objective
    display_name = str(entry.get("display_name", "")).strip()
    if display_name:
        return f"Demonstrar uma ação de {display_name} com resultado legível"
    return "Demonstrar uma ação com resultado legível"


def _hook_is_immediate(candidate: Mapping[str, Any]) -> bool:
    """True when the hook beat lands within 1.5s of the candidate start."""
    try:
        start = float(candidate["start"])
    except (KeyError, TypeError, ValueError):
        return False
    for beat in candidate.get("visual_beats", []):
        if not isinstance(beat, Mapping) or beat.get("type") != "hook":
            continue
        try:
            timestamp = float(beat["timestamp"])
        except (KeyError, TypeError, ValueError):
            return False
        return 0 <= timestamp - start < 1
    return False


_CONTEXT_STOP_WORDS = {
    "ainda",
    "aquela",
    "aquele",
    "como",
    "contra",
    "depois",
    "durante",
    "entre",
    "esse",
    "esta",
    "este",
    "isso",
    "mais",
    "neste",
    "nessa",
    "para",
    "pela",
    "pelo",
    "quando",
    "sobre",
    "with",
}


class LiveShortsPipeline:
    """Idempotent local workflow for one live stream.

    Parameters are injectable so unit tests do not need a real media file or ffprobe
    binary.  In production ``FFProbeWrapper.probe_video`` is used by default.
    """

    SCHEMA_VERSION = 2

    def __init__(
        self,
        live_id: str,
        *,
        storage_root: str | Path = "storage/live_capture",
        probe_video: Callable[[str], VideoProbeResult] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", live_id):
            raise ValueError("live_id must contain only letters, numbers, '.', '_' or '-'")
        self.live_id = live_id
        self.storage_root = Path(storage_root)
        self.workspace = self.storage_root / live_id / "shorts_pipeline"
        self._probe_video = probe_video or FFProbeWrapper.probe_video
        self._now = now or (lambda: datetime.now(UTC))

    @property
    def state(self) -> PipelineState | None:
        """Return the current persisted state, if the workspace was initialized."""

        document = self._read_json(self.workspace / "pipeline_state.json", required=False)
        if document is None:
            return None
        return PipelineState(document["current_state"])

    def capture(self, source_path: str | Path) -> dict[str, Any]:
        """Probe and fingerprint the immutable source recording.

        A source below 720p is documented but fails its quality gate.  Re-running the
        method with the same bytes is a no-op; replacing source bytes for an existing
        live workspace is rejected to preserve the evidence chain.
        """

        source = Path(source_path).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Live source not found: {source}")

        source_sha256 = _sha256_file(source)
        existing = self._read_json(self.workspace / "source.json", required=False)
        if existing is not None:
            if existing["sha256"] != source_sha256:
                raise PipelineGateError(
                    "Source bytes changed for this live_id; use a new live_id/workspace"
                )
            return existing

        probe = self._probe_video(str(source))
        quality = _source_quality(probe)
        source_document = {
            "schema_version": self.SCHEMA_VERSION,
            "live_id": self.live_id,
            "path": str(source),
            "sha256": source_sha256,
            "size_bytes": source.stat().st_size,
            "probe": asdict(probe),
            "quality_gate": quality,
            "capture_policy": {
                "minimum_short_edge_px": 720,
                "preferred_short_edge_px": 1080,
                "preferred_fps": 60.0,
                "upscale_allowed": False,
                "quality_claim": "native_source_only",
            },
        }

        self.workspace.mkdir(parents=True, exist_ok=True)
        self._write_json(self.workspace / "source.json", source_document)
        self._transition(PipelineState.CAPTURED)
        self._refresh_evidence_manifest()
        return source_document

    def register_research_evidence(self, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        """Persist a timestamped research snapshot without inventing unavailable data."""

        normalized = _normalize_research_snapshot(snapshot)
        target = self.workspace / "research_evidence.json"
        existing = self._read_json(target, required=False)
        if (
            existing is not None
            and _canonical_hash(existing) != _canonical_hash(normalized)
            and self.state == PipelineState.READY_FOR_REVIEW
        ):
            raise PipelineGateError("READY_FOR_REVIEW research evidence is immutable")
        self.workspace.mkdir(parents=True, exist_ok=True)
        self._write_json(target, normalized)
        if (self.workspace / "source.json").exists():
            self._refresh_evidence_manifest()
        return normalized

    def analyze(
        self,
        markers: str | Path | Sequence[Mapping[str, Any]] | Mapping[str, Any],
        *,
        research_evidence: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Rank factual markers and create the mandatory visual-review template."""

        source = self._require_source()
        if not source["quality_gate"]["passes_minimum"]:
            raise PipelineGateError("Source quality is below the 720p minimum")
        if research_evidence is not None:
            self.register_research_evidence(research_evidence)

        normalized_markers = _load_markers(markers)
        candidates = [self._candidate_from_marker(item, source) for item in normalized_markers]
        candidate_ids = [candidate["candidate_id"] for candidate in candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise PipelineGateError("Duplicate markers produce the same candidate evidence")
        ledger_path = self.workspace.parent.parent.parent / "working" / "shorts_performance.json"
        ledger = self._read_json(ledger_path, required=False)
        preferred_event = (ledger or {}).get("experiment", {}).get("preferred_event_for_ties")
        candidates.sort(
            key=lambda item: (
                -item["weighted_score"]["score"],
                -item["score"],
                item["event_type"] != preferred_event,
                item["start"],
                item["candidate_id"],
            )
        )
        for rank, candidate in enumerate(candidates, start=1):
            candidate["rank"] = rank

        markers_document = {
            "schema_version": self.SCHEMA_VERSION,
            "live_id": self.live_id,
            "source_sha256": source["sha256"],
            "markers": normalized_markers,
        }
        existing = self._read_json(self.workspace / "markers.json", required=False)
        if existing is not None and _canonical_hash(existing) == _canonical_hash(markers_document):
            prior_review = self._read_json(self.workspace / "review_template.json", required=False)
            if prior_review is not None and (
                self.state == PipelineState.READY_FOR_REVIEW
                or all("weighted_score" in item for item in prior_review["candidates"])
            ):
                return prior_review
        elif self.state == PipelineState.READY_FOR_REVIEW:
            raise PipelineGateError("READY_FOR_REVIEW markers are immutable")

        self._write_json(self.workspace / "markers.json", markers_document)
        self._write_json(
            self.workspace / "candidates.json",
            {
                "schema_version": self.SCHEMA_VERSION,
                "live_id": self.live_id,
                "candidates": candidates,
            },
        )
        self._transition(PipelineState.ANALYZED)

        review_template = {
            "schema_version": self.SCHEMA_VERSION,
            "live_id": self.live_id,
            "status": PipelineState.REVIEW_REQUIRED.value,
            "instructions": {
                "visual_review_is_mandatory": True,
                "approve_only_observed_facts": True,
                "weak_or_slow_markers_are_not_eligible": True,
                "music_default": "none",
                "remote_write_allowed": False,
            },
            "candidates": self._review_items(candidates),
        }
        self._write_json(self.workspace / "review_template.json", review_template)
        self._transition(PipelineState.REVIEW_REQUIRED)
        self._refresh_evidence_manifest()
        return review_template

    def record_visual_review(self, reviews: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Persist an explicit, structured human review without approving anything."""
        template = self._read_json(self.workspace / "review_template.json", required=True)
        candidates = {item["candidate_id"]: item for item in template.get("candidates", [])}
        normalized = []
        for raw in reviews:
            candidate_id = str(raw.get("candidate_id", "")).strip()
            if candidate_id not in candidates:
                raise PipelineGateError(f"Unknown candidate in visual review: {candidate_id}")
            item = dict(raw)
            rejected = item.get("approved") is False or bool(item.get("rejection_reasons"))
            if rejected:
                item["visual_reviewed"] = False
                item["approved"] = False
            for field in ("source_full_playback_completed", "storyboard_approved"):
                if field not in item or not isinstance(item[field], bool):
                    raise PipelineGateError(
                        f"Visual review requires boolean {field} for {candidate_id}"
                    )
            item.setdefault("visual_notes", "")
            item.setdefault("rejection_reasons", [])
            normalized.append(item)
        if not normalized:
            raise PipelineGateError("At least one visual review is required")
        document = {
            "schema_version": self.SCHEMA_VERSION,
            "live_id": self.live_id,
            "reviews": normalized,
        }
        self._write_json(self.workspace / "review_decisions.json", document)
        return document

    def build_ready_for_review(
        self,
        *,
        reviews: Sequence[Mapping[str, Any]] | Mapping[str, Any],
        metadata: Sequence[Mapping[str, Any]] | Mapping[str, Any],
        render_qc: Sequence[Mapping[str, Any]] | Mapping[str, Any],
        research_evidence: Mapping[str, Any] | None = None,
        music_license_manifest: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Apply all local gates and emit a non-publishing READY_FOR_REVIEW report."""

        if research_evidence is not None:
            self.register_research_evidence(research_evidence)
        if self.state not in {PipelineState.REVIEW_REQUIRED, PipelineState.READY_FOR_REVIEW}:
            raise PipelineGateError("Pipeline must reach REVIEW_REQUIRED before final gating")

        source = self._require_source()
        if not source["quality_gate"]["passes_minimum"]:
            raise PipelineGateError("Source QC did not pass")
        research = self._read_json(self.workspace / "research_evidence.json", required=True)
        if self.state != PipelineState.READY_FOR_REVIEW:
            self._validate_research_freshness(research)
        research_ids = _research_evidence_ids(research)
        if not research_ids:
            raise PipelineGateError("At least one usable research evidence source is required")

        candidate_document = self._read_json(self.workspace / "candidates.json", required=True)
        candidates = {
            item["candidate_id"]: item for item in candidate_document.get("candidates", [])
        }
        reviews_by_id = _records_by_candidate(reviews, "reviews")
        metadata_by_id = _records_by_candidate(metadata, "metadata")
        render_by_id = _records_by_candidate(render_qc, "render_qc")
        license_tracks = _license_tracks(music_license_manifest)

        approved: list[dict[str, Any]] = []
        ctas: set[str] = set()
        titles: set[str] = set()
        descriptions: set[str] = set()
        all_evidence_ids = research_ids | {
            candidate["marker_evidence_id"] for candidate in candidates.values()
        }
        for candidate in candidates.values():
            all_evidence_ids.update(candidate.get("visual_evidence_ids", []))

        for candidate_id, review in reviews_by_id.items():
            candidate = candidates.get(candidate_id)
            if candidate is None:
                raise PipelineGateError(f"Unknown candidate in review: {candidate_id}")
            if review.get("rejection_reasons") and review.get("visual_reviewed") is True:
                raise PipelineGateError(
                    f"Rejected candidate cannot have visual_reviewed=true: {candidate_id}"
                )
            if not review.get("approved", False):
                continue
            if not candidate["eligible"]:
                raise PipelineGateError(
                    f"Rejected weak/slow candidate cannot be approved: {candidate_id}"
                )
            if review.get("visual_reviewed") is not True:
                raise PipelineGateError(f"Visual review is required for {candidate_id}")
            if review.get("source_full_playback_completed") is not True:
                raise PipelineGateError(f"Full source playback is required for {candidate_id}")
            if review.get("storyboard_approved") is not True:
                raise PipelineGateError(f"Storyboard approval is required for {candidate_id}")
            if not str(review.get("visual_notes", "")).strip():
                raise PipelineGateError(f"Visual review notes are required for {candidate_id}")

            candidate_metadata = metadata_by_id.get(candidate_id)
            if candidate_metadata is None:
                raise PipelineGateError(f"Metadata is missing for {candidate_id}")
            self._validate_metadata(
                candidate,
                candidate_metadata,
                research_ids=research_ids,
                all_evidence_ids=all_evidence_ids,
                research=research,
            )

            normalized_cta = _normalized_text(candidate_metadata["cta"])
            if normalized_cta in ctas:
                raise PipelineGateError("Every approved Short must use a unique CTA")
            ctas.add(normalized_cta)

            normalized_title = _normalized_text(candidate_metadata["title"])
            if normalized_title in titles:
                raise PipelineGateError("Every approved Short must use a unique title")
            titles.add(normalized_title)

            normalized_description = _normalized_text(candidate_metadata["description"])
            if normalized_description in descriptions:
                raise PipelineGateError("Every approved Short must use a unique description")
            descriptions.add(normalized_description)

            music = candidate_metadata.get("music", {"mode": "none"})
            self._validate_music(music, license_tracks, candidate_id)

            qc = render_by_id.get(candidate_id)
            if qc is None:
                raise PipelineGateError(f"Render QC is missing for {candidate_id}")
            verified_qc = self._validate_render_qc(candidate, qc, source)

            approved.append(
                {
                    "candidate_id": candidate_id,
                    "rank": candidate["rank"],
                    "review": dict(review),
                    "metadata": dict(candidate_metadata),
                    "render_qc": verified_qc,
                }
            )

        if not approved:
            raise PipelineGateError("At least one visually reviewed candidate must be approved")

        approved.sort(key=lambda item: (item["rank"], item["candidate_id"]))
        payload_hash = _canonical_hash(
            {
                "source_sha256": source["sha256"],
                "research": research,
                "approved": approved,
                "music_license_manifest": music_license_manifest or {},
            }
        )
        existing = self._read_json(self.workspace / "ready_for_review.json", required=False)
        if existing is not None:
            if existing["payload_sha256"] != payload_hash:
                raise PipelineGateError("READY_FOR_REVIEW package is immutable")
            return existing

        self._write_json(
            self.workspace / "review_decisions.json",
            {"live_id": self.live_id, "reviews": list(reviews_by_id.values())},
        )
        self._write_json(
            self.workspace / "approved_metadata.json",
            {"live_id": self.live_id, "metadata": list(metadata_by_id.values())},
        )
        self._write_json(
            self.workspace / "render_qc.json",
            {"live_id": self.live_id, "render_qc": list(render_by_id.values())},
        )
        if music_license_manifest is not None:
            self._write_json(
                self.workspace / "music_license_manifest.json", dict(music_license_manifest)
            )

        report = {
            "schema_version": self.SCHEMA_VERSION,
            "live_id": self.live_id,
            "status": PipelineState.READY_FOR_REVIEW.value,
            "payload_sha256": payload_hash,
            "source_sha256": source["sha256"],
            "approved_count": len(approved),
            "approved_candidates": approved,
            "gates": {
                "source_qc": True,
                "visual_review": True,
                "full_source_playback": True,
                "storyboard_approved": True,
                "visual_beats_hashed": True,
                "event_rubric_24_of_30": True,
                "hard_gates_event_and_pacing": True,
                "factual_metadata": True,
                "related_video_selected": True,
                "research_evidence": True,
                "research_freshness": True,
                "render_qc": True,
                "honest_graphic_only": True,
                "full_field_of_view_retained": True,
                "hook_climax_payoff_comparisons": True,
                "apparent_zoom_absent": True,
                "text_clear_of_critical_action": True,
                "vertical_9_16_render": True,
                "audio_present_and_clear": True,
                "fps_preserved_up_to_60": True,
                "first_frame_hook_verified": True,
                "critical_hud_clear": True,
                "music_licensed_or_none": True,
                "unique_contextual_cta": True,
                "unique_titles_and_descriptions": True,
            },
            "remote_writes_performed": False,
            "remote_writes": 0,
            "publication_authorized": False,
            "next_action": "human_approval_required_before_any_separate_publish_workflow",
        }
        self._write_json(self.workspace / "ready_for_review.json", report)
        self._transition(PipelineState.READY_FOR_REVIEW)
        self._refresh_evidence_manifest()
        return report

    def build_recording_brief(
        self,
        *,
        objective: str | None = None,
        category: str = "controlled_comparison_or_test",
        game: str | None = None,
    ) -> dict[str, Any]:
        """Persist a 15-30s PS5 recording plan when no live marker reaches 24/30.

        `objective` defaults to the matched `game`'s shorts_recording_objective
        in series_templates.yaml (or a generic "Demonstrar uma ação de
        {game} com resultado legível" when the config has none), falling
        back to a generic objective when `game` is absent.
        """

        candidate_document = self._read_json(self.workspace / "candidates.json", required=True)
        eligible = [
            item for item in candidate_document.get("candidates", []) if item.get("eligible")
        ]
        if eligible:
            raise PipelineGateError("Recording brief is only available when no candidate passes v2")
        normalized_category = _slug(category)
        if normalized_category not in _ACCEPTED_EVENT_CATEGORIES:
            raise PipelineGateError("Recording brief category is not accepted")
        resolved_objective = objective if objective else _default_recording_objective(game)
        brief = RecordingBrief(
            objective=resolved_objective.strip(),
            preparation=(
                "Gravar no PS5 em 1080p/60 quando disponível",
                "Escolher local e alvo com leitura visual imediata",
                "Ensaiar uma única tentativa sem vinheta ou espera",
            ),
            shots=(
                {"beat": "hook", "window_seconds": [0, 1.5], "result": "ação ou pergunta visível"},
                {
                    "beat": "escalation",
                    "window_seconds": [1.5, 8],
                    "result": "risco ou diferença cresce",
                },
                {
                    "beat": "climax",
                    "window_seconds": [8, 18],
                    "result": "teste, impacto ou habilidade acontece",
                },
                {
                    "beat": "payoff",
                    "window_seconds": [18, 30],
                    "result": "consequência inequívoca no quadro",
                },
            ),
            on_screen_text=("Uma promessa factual curta", "Uma CTA contextual no final"),
            payoff="Mostrar o resultado dentro do gameplay, sem depender de narração ou título.",
            checklist=(
                "duração total entre 15 e 30 segundos",
                "gancho até 1,5 segundo",
                "nenhuma espera sem função acima de 2 segundos",
                "quadro 16:9 completo e HUD crítico livre",
                "áudio nativo claro",
                "gancho, escalada, clímax e payoff capturados",
            ),
        )
        document = {
            "schema_version": self.SCHEMA_VERSION,
            "live_id": self.live_id,
            "category": normalized_category,
            **asdict(brief),
            "remote_writes_performed": False,
        }
        self._write_json(self.workspace / "recording_brief.json", document)
        self._refresh_evidence_manifest()
        return document

    def _candidate_from_marker(
        self, marker_document: Mapping[str, Any], source: Mapping[str, Any]
    ) -> dict[str, Any]:
        marker = CandidateMarker(**marker_document)
        source_duration = float(source["probe"]["duration_seconds"])
        if marker.start < 0 or marker.end <= marker.start:
            raise PipelineGateError("Marker must satisfy 0 <= start < end")
        if marker.end > source_duration + 0.05:
            raise PipelineGateError(
                f"Marker end {marker.end} exceeds source duration {source_duration}"
            )

        event_type = _slug(marker.event_type)
        duration = round(marker.end - marker.start, 3)
        explicitly_weak = event_type in _WEAK_EVENT_TYPES
        beats, beat_rejections = self._validate_visual_beats(marker, source)
        rubric, rubric_rejections = _validate_event_rubric(marker.event_rubric)
        beat_types = {beat["type"] for beat in beats}
        hook = next((beat for beat in beats if beat["type"] == "hook"), None)
        hook_delay = None if hook is None else round(float(hook["timestamp"]) - marker.start, 3)

        hard_gates = rubric["hard_gates"]
        weighted = score_candidate(rubric["scores"], hook_delay=hook_delay)
        rubric_passes = (
            rubric["total"] >= 24
            and rubric["scores"]["clarity"] >= 4
            and rubric["scores"]["payoff"] >= 4
            and rubric["scores"]["final_legibility"] >= 4
            and all(hard_gates.values())
            and not rubric["rejection_reasons"]
        )
        visual_arc_complete = beat_types >= _REQUIRED_VISUAL_BEATS
        starts_in_time = hook_delay is not None and -0.05 <= hook_delay <= 1.5
        eligible = (
            not explicitly_weak
            and visual_arc_complete
            and starts_in_time
            and weighted["action_in_first_second"]
            and weighted["score"] >= MIN_SCORE
            and marker.payoff
            and rubric_passes
            and not beat_rejections
            and not rubric_rejections
        )

        # The v2 rank is deliberately the 0-30 editorial rubric. Legacy signal
        # booleans remain descriptive inputs and can never make a candidate pass.
        score = rubric["total"] if eligible else 0

        identity = {
            "live_id": self.live_id,
            "source_sha256": source["sha256"],
            "marker": marker_document,
        }
        candidate_id = f"short-{_canonical_hash(identity)[:12]}"
        rejection_reasons: list[str] = []
        observed_text = " ".join(
            [marker.factual_summary]
            + [
                str(beat.get("observed_description", ""))
                for beat in marker.visual_beats
                if beat.get("type") == "payoff"
            ]
        ).casefold()
        if any(
            term in observed_text
            for term in ("inventário", "inventory", "loadout", "menu de equipamento")
        ):
            rejection_reasons.append("PAYOFF_IN_INVENTORY_OR_LOADOUT")
            eligible = False
            score = 0
        if explicitly_weak:
            rejection_reasons.append("EXPLICITLY_WEAK_OR_SLOW")
        if not marker.payoff:
            rejection_reasons.append("NO_CLEAR_PAYOFF")
            rejection_reasons.append("NO_COMPLETE_COMBAT_OR_HUMOR_ARC")
        if not visual_arc_complete:
            rejection_reasons.append("VISUAL_ARC_INCOMPLETE")
        if not starts_in_time:
            rejection_reasons.append("EVENT_DOES_NOT_START_WITHIN_1_5_SECONDS")
        if not weighted["action_in_first_second"]:
            rejection_reasons.append("NO_ACTION_IN_FIRST_SECOND")
        if weighted["score"] < MIN_SCORE:
            rejection_reasons.append("WEIGHTED_SCORE_BELOW_80")
        if rubric["total"] < 24:
            rejection_reasons.append("RUBRIC_BELOW_24")
        for field in ("clarity", "payoff", "final_legibility"):
            if rubric["scores"][field] < 4:
                rejection_reasons.append(f"RUBRIC_{field.upper()}_BELOW_4")
        rejection_reasons.extend(beat_rejections)
        rejection_reasons.extend(rubric_rejections)
        rejection_reasons.extend(rubric["rejection_reasons"])
        rejection_reasons = list(dict.fromkeys(rejection_reasons))

        duration_warnings: list[str] = []
        if not 15 <= duration <= 25:
            duration_warnings.append("OUTSIDE_LOCAL_PREFERRED_15_TO_25_SECONDS")
        if duration > 35:
            duration_warnings.append("OVER_35_SECONDS_REVIEW_PACING_CAREFULLY")

        marker_evidence_id = f"marker:{candidate_id}"
        return {
            "candidate_id": candidate_id,
            "game": source.get("game"),
            "start": marker.start,
            "end": marker.end,
            "duration_seconds": duration,
            "duration_policy": {
                "preferred_local_range_seconds": [15, 25],
                "hard_universal_limit_applied": False,
                "warnings": duration_warnings,
            },
            "event_type": event_type,
            "factual_summary": marker.factual_summary,
            "enemy_visible": marker.enemy_visible,
            "threat": marker.threat,
            "payoff": marker.payoff,
            "humor": marker.humor,
            "visual_beats": beats,
            "visual_evidence_ids": [beat["evidence_id"] for beat in beats],
            "event_rubric": rubric,
            "hook_delay_seconds": hook_delay,
            "weighted_score": weighted,
            "score": score,
            "eligible": eligible,
            "rejection_reasons": rejection_reasons,
            "marker_evidence_id": marker_evidence_id,
            "visual_review_required": True,
        }

    def _validate_visual_beats(
        self, marker: CandidateMarker, source: Mapping[str, Any]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        beats: list[dict[str, Any]] = []
        rejections: list[str] = []
        seen_types: set[str] = set()
        source_path = Path(str(source["path"])).resolve()
        for raw in marker.visual_beats:
            try:
                beat = VisualBeat(
                    type=_slug(str(raw["type"])),
                    timestamp=float(raw["timestamp"]),
                    observed_description=str(raw["observed_description"]).strip(),
                    frame_path=str(raw["frame_path"]).strip(),
                    frame_sha256=str(raw["frame_sha256"]).strip().lower(),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise PipelineGateError(
                    "Every visual beat requires type, timestamp, description, frame and hash"
                ) from exc
            if beat.type in seen_types:
                rejections.append(f"DUPLICATE_VISUAL_BEAT_{beat.type.upper()}")
            seen_types.add(beat.type)
            if beat.type not in _REQUIRED_VISUAL_BEATS:
                rejections.append(f"UNKNOWN_VISUAL_BEAT_{beat.type.upper()}")
            if not marker.start <= beat.timestamp <= marker.end:
                rejections.append(f"VISUAL_BEAT_OUTSIDE_CANDIDATE_{beat.type.upper()}")
            if not beat.observed_description:
                rejections.append(f"VISUAL_BEAT_DESCRIPTION_MISSING_{beat.type.upper()}")
            frame_path = Path(beat.frame_path).expanduser()
            if not frame_path.is_absolute():
                frame_path = self.workspace / frame_path
            frame_path = frame_path.resolve()
            if not frame_path.is_file():
                rejections.append(f"VISUAL_BEAT_FRAME_MISSING_{beat.type.upper()}")
            elif not re.fullmatch(r"[a-f0-9]{64}", beat.frame_sha256):
                rejections.append(f"VISUAL_BEAT_HASH_INVALID_{beat.type.upper()}")
            elif _sha256_file(frame_path) != beat.frame_sha256:
                rejections.append(f"VISUAL_BEAT_HASH_MISMATCH_{beat.type.upper()}")
            beats.append(
                {
                    **asdict(beat),
                    "frame_path": str(frame_path),
                    "source_path": str(source_path),
                    "source_sha256": source["sha256"],
                    "evidence_id": f"frame:{beat.frame_sha256}",
                }
            )
        return beats, rejections

    def _review_items(self, candidates: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Monta a lista de review items com CTA rotacionando dentro do batch.

        Um `used_ctas` compartilhado entre as chamadas evita que o mesmo
        candidato de rank 1 e o de rank 4 recebam a identica sugestao de CTA
        so porque tem a mesma cena generica (ex: dois momentos de "team_humor"
        na mesma live).
        """
        used_ctas: set[str] = set()
        return [self._review_item(candidate, used_ctas=used_ctas) for candidate in candidates]

    def _review_item(
        self, candidate: Mapping[str, Any], *, used_ctas: set[str] | None = None
    ) -> dict[str, Any]:
        # Ancorado na raiz do repo, nao no CWD: um caminho relativo quebraria
        # quando o pipeline roda de outro diretorio (cron, systemd, worker).
        config_path = (
            Path(__file__).resolve().parents[3] / "config" / "knowledge" / "shorts_editorial.yaml"
        )
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        cta_bank = config["cta"]["bank"]

        # O banco guarda modelos com {topic}; o slot recebe a cena deste
        # candidato ("esse combate", "essa tensao", ...) para a CTA falar do
        # que o espectador acabou de ver -- exigencia de _validate_metadata.
        # `used_ctas` e compartilhado entre as chamadas do mesmo analyze() (veja
        # o loop em analyze()), para as sugestoes rotacionarem dentro do batch
        # em vez de repetir a mesma frase pra todo candidato. A unicidade FINAL
        # por live ainda e imposta depois, de forma independente, em
        # build_ready_for_review.
        from src.application.services.short_composition import _normalize

        local_used = used_ctas if used_ctas is not None else set()
        selected_cta = select_cta(
            candidate=candidate,
            bank=cta_bank,
            used=local_used,
            topic=_cta_topic(candidate),
        )

        if selected_cta:
            cta_suggestion = selected_cta
            local_used.add(_normalize(selected_cta))
        else:
            # No suitable CTA found; mark UNAVAILABLE for human to address
            cta_suggestion = "UNAVAILABLE: No contextual CTA matched this candidate"

        research = self._read_json(self.workspace / "research_evidence.json", required=False)
        verified_keywords = [] if research is None else research.get("verified_keywords", [])
        return {
            **dict(candidate),
            "decision": {
                "visual_reviewed": False,
                "source_full_playback_completed": False,
                "storyboard_approved": False,
                "approved": False,
                "visual_notes": "",
            },
            "cta_suggestion": cta_suggestion,
            "related_video_id": "",
            "music": {"mode": "none", "track_id": None},
            "seo_template": {
                "factual_inputs": [candidate["event_type"], candidate["factual_summary"]],
                "verified_keyword_options": verified_keywords,
                "primary_keyword": "",
                "supporting_keywords": [],
                "evidence_ids": [],
                "metric_claims": [],
                "note": "No search volume or vidIQ score is inferred by this pipeline.",
            },
        }

    def _validate_metadata(
        self,
        candidate: Mapping[str, Any],
        metadata: Mapping[str, Any],
        *,
        research_ids: set[str],
        all_evidence_ids: set[str],
        research: Mapping[str, Any],
    ) -> None:
        title = str(metadata.get("title", "")).strip()
        description = str(metadata.get("description", "")).strip()
        cta = str(metadata.get("cta", "")).strip()
        related_video_id = str(metadata.get("related_video_id", "")).strip()
        layout_mode = str(metadata.get("layout_mode", "honest_graphic")).strip()
        if not title or len(title) > 100:
            raise PipelineGateError(
                f"{candidate['candidate_id']} title must contain 1-100 characters"
            )
        if not description:
            raise PipelineGateError(f"Description is required for {candidate['candidate_id']}")
        if str(candidate["factual_summary"]) not in description:
            raise PipelineGateError(
                f"Description must preserve the factual marker summary for {candidate['candidate_id']}"
            )
        if not cta or cta not in description:
            raise PipelineGateError(
                f"Description must contain the exact CTA for {candidate['candidate_id']}"
            )
        if not _is_contextual_cta(cta, candidate):
            raise PipelineGateError(
                f"CTA must be contextual and contain exactly one primary action for "
                f"{candidate['candidate_id']}"
            )
        if len(cta) > 48:
            raise PipelineGateError(
                f"CTA must contain at most 48 characters for {candidate['candidate_id']}"
            )
        if not _YOUTUBE_VIDEO_ID.fullmatch(related_video_id):
            raise PipelineGateError(
                f"A valid 11-character related_video_id is required for {candidate['candidate_id']}"
            )
        if layout_mode != "honest_graphic":
            raise PipelineGateError(
                f"Channel Shorts require layout_mode=honest_graphic for {candidate['candidate_id']}"
            )
        display_name = _game_display_name(candidate.get("game"))
        if display_name and title.casefold().startswith(display_name.casefold()):
            raise PipelineGateError(
                f"Title must start with the observed event, using {display_name} as context for "
                f"{candidate['candidate_id']}"
            )
        hashtag_count = len(_HASHTAG_PATTERN.findall(description))
        max_hashtags = _max_hashtags()
        if hashtag_count > max_hashtags:
            raise PipelineGateError(
                f"Description has {hashtag_count} hashtags; the limit is {max_hashtags} "
                f"for {candidate['candidate_id']}"
            )
        tags = metadata.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise PipelineGateError(
                f"tags must be a list of strings for {candidate['candidate_id']}"
            )
        normalized_tags = [tag.strip() for tag in tags if tag.strip()]
        if not normalized_tags:
            raise PipelineGateError(f"At least one tag is required for {candidate['candidate_id']}")
        # O YouTube conta a lista inteira, e tags com espaco viajam entre aspas,
        # custando dois caracteres a mais cada. Ignorar isso rende HTTP 400
        # invalidTags na hora do upload, depois do pacote ja estar aprovado.
        tag_budget = sum(len(tag) + (2 if " " in tag else 0) for tag in normalized_tags) + max(
            0, len(normalized_tags) - 1
        )
        if tag_budget > _TAG_LIST_MAX_CHARS:
            raise PipelineGateError(
                f"Tag list uses {tag_budget} characters; YouTube allows "
                f"{_TAG_LIST_MAX_CHARS} for {candidate['candidate_id']}"
            )
        if metadata.get("metadata_factual") is not True:
            raise PipelineGateError(
                f"Factual metadata attestation is required for {candidate['candidate_id']}"
            )

        factual_ids = set(_string_list(metadata.get("factual_evidence_ids", [])))
        if candidate["marker_evidence_id"] not in factual_ids:
            raise PipelineGateError(
                f"Metadata must cite {candidate['marker_evidence_id']} as its factual basis"
            )
        if not factual_ids <= all_evidence_ids:
            raise PipelineGateError("Metadata cites an unknown evidence ID")
        promise_ids = set(_string_list(metadata.get("packaging_promise_evidence_ids", [])))
        payoff_ids = {
            beat["evidence_id"]
            for beat in candidate.get("visual_beats", [])
            if beat.get("type") in {"climax", "payoff"}
        }
        if not promise_ids or not promise_ids <= payoff_ids:
            raise PipelineGateError(
                f"Packaging promise must cite climax/payoff frame evidence for "
                f"{candidate['candidate_id']}"
            )

        seo = metadata.get("seo")
        if not isinstance(seo, Mapping):
            raise PipelineGateError(f"SEO evidence is required for {candidate['candidate_id']}")
        primary_keyword = str(seo.get("primary_keyword", "")).strip()
        if not primary_keyword:
            raise PipelineGateError(
                f"SEO primary keyword is required for {candidate['candidate_id']}"
            )
        if not _keyword_is_supported(primary_keyword, candidate, research):
            raise PipelineGateError(
                f"SEO primary keyword is not supported by facts or research for "
                f"{candidate['candidate_id']}"
            )
        seo_ids = set(_string_list(seo.get("evidence_ids", [])))
        if not seo_ids or not seo_ids <= research_ids:
            raise PipelineGateError("SEO must cite only registered research evidence IDs")

        metric_claims = seo.get("metric_claims", [])
        if not isinstance(metric_claims, list):
            raise PipelineGateError("seo.metric_claims must be a list")
        for claim in metric_claims:
            if not isinstance(claim, Mapping):
                raise PipelineGateError("Each SEO metric claim must be an object")
            metric = str(claim.get("metric", "")).strip()
            evidence_ids = set(_string_list(claim.get("evidence_ids", [])))
            if not metric or not evidence_ids:
                raise PipelineGateError("Every SEO metric claim requires metric and evidence_ids")
            if not _metric_is_evidenced(metric, evidence_ids, research):
                raise PipelineGateError(
                    f"SEO metric '{metric}' has no value in its cited research evidence"
                )

    def _validate_music(
        self,
        music: Any,
        license_tracks: Mapping[str, Mapping[str, Any]],
        candidate_id: str,
    ) -> None:
        if not isinstance(music, Mapping):
            raise PipelineGateError(f"Music decision must be an object for {candidate_id}")
        mode = music.get("mode", "none")
        if mode == "none":
            return
        if mode != "track":
            raise PipelineGateError(f"Unknown music mode for {candidate_id}: {mode}")
        track_id = str(music.get("track_id", "")).strip()
        track = license_tracks.get(track_id)
        if track is None:
            raise PipelineGateError(f"Music track is not in the license manifest: {track_id}")
        if not str(track.get("license", "")).strip():
            raise PipelineGateError(f"Music track has no recorded license: {track_id}")

    def _validate_research_freshness(self, research: Mapping[str, Any]) -> None:
        raw_captured_at = str(research.get("captured_at", "")).strip()
        try:
            captured_at = datetime.fromisoformat(raw_captured_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise PipelineGateError("research_evidence.captured_at must be valid ISO-8601") from exc
        if captured_at.tzinfo is None or captured_at.utcoffset() is None:
            raise PipelineGateError("research_evidence.captured_at must include a timezone")

        now = self._now()
        if now.tzinfo is None or now.utcoffset() is None:
            raise PipelineGateError("Pipeline clock must be timezone-aware")
        age = now.astimezone(UTC) - captured_at.astimezone(UTC)
        if age > timedelta(days=7):
            raise PipelineGateError("Research evidence is older than 7 days")
        if age < -timedelta(hours=24):
            raise PipelineGateError(
                "Research evidence captured_at is more than 24 hours in the future"
            )

    def _validate_render_qc(
        self,
        candidate: Mapping[str, Any],
        qc: Mapping[str, Any],
        source: Mapping[str, Any],
    ) -> dict[str, Any]:
        candidate_id = candidate["candidate_id"]
        if qc.get("passed") is not True:
            raise PipelineGateError(f"Render QC did not pass for {candidate_id}")
        if qc.get("upscaled") is not False:
            raise PipelineGateError(f"Render must explicitly report no upscale for {candidate_id}")
        if qc.get("layout_mode") != "honest_graphic":
            raise PipelineGateError(f"Render must use honest_graphic for {candidate_id}")
        if qc.get("no_crop") is not True:
            raise PipelineGateError(f"Render must preserve the full 16:9 frame for {candidate_id}")
        try:
            retained_fov = float(qc["retained_fov_percent"])
        except (KeyError, TypeError, ValueError) as exc:
            raise PipelineGateError(
                f"Render QC requires retained_fov_percent for {candidate_id}"
            ) from exc
        if abs(retained_fov - 100.0) > 0.01:
            raise PipelineGateError(f"Render must retain 100% field of view for {candidate_id}")
        if qc.get("source_sha256") != source["sha256"]:
            raise PipelineGateError(f"Render source hash mismatch for {candidate_id}")
        if source["probe"].get("has_audio") is not True:
            raise PipelineGateError(f"Native source audio is missing for {candidate_id}")
        if qc.get("has_audio") is not True:
            raise PipelineGateError(f"Rendered audio is missing for {candidate_id}")
        # Derivados de invariantes ja impostas, em vez de dependerem de alguem
        # digitar true. apparent_zoom_absent decorre de no_crop e de
        # retained_fov_percent == 100, ambos exigidos acima neste mesmo metodo.
        # first_frame_hook_verified decorre do beat de hook dentro de
        # start + 1.5s, exigido em _candidate_from_marker.
        if not _hook_is_immediate(candidate):
            raise PipelineGateError(
                f"Render QC first_frame_hook_verified could not be derived for {candidate_id}"
            )
        # Texto queimado: quando o render nao sobrepos nada, o HUD nativo esta
        # intacto por construcao e nenhum texto nosso cobre a acao. Havendo
        # sobreposicao, os dois campos voltam a ser exigidos como entrada.
        overlay_text_applied = qc.get("overlay_text_applied")
        if overlay_text_applied is None:
            raise PipelineGateError(f"Render QC requires overlay_text_applied for {candidate_id}")
        if overlay_text_applied:
            for field in ("critical_hud_clear", "text_clear_of_critical_action"):
                if qc.get(field) is not True:
                    raise PipelineGateError(
                        f"Render QC requires {field}=true when the render burns in "
                        f"text for {candidate_id}"
                    )

        # Nitidez e audio exigem medicao registrada, nao booleano digitado.
        sharpness = qc.get("sharpness_measurement")
        if not isinstance(sharpness, Mapping):
            raise PipelineGateError(
                f"Render QC requires a sharpness_measurement for {candidate_id}"
            )
        if sharpness.get("acceptable") is not True:
            raise PipelineGateError(
                f"Measured sharpness is below the accepted ratio for {candidate_id}: "
                f"{sharpness.get('ratio')} < {sharpness.get('min_ratio')}"
            )
        audio = qc.get("audio_measurement")
        if not isinstance(audio, Mapping):
            raise PipelineGateError(f"Render QC requires an audio_measurement for {candidate_id}")
        if audio.get("acceptable") is not True:
            audio_reasons = audio.get("reasons") or ["unknown"]
            raise PipelineGateError(
                f"Measured audio failed for {candidate_id}: "
                + "; ".join(str(reason) for reason in audio_reasons)
            )

        gameplay_rect = qc.get("gameplay_rect")
        if not isinstance(gameplay_rect, Mapping):
            raise PipelineGateError(f"Render QC requires gameplay_rect for {candidate_id}")
        try:
            rect = {field: int(gameplay_rect[field]) for field in ("x", "y", "width", "height")}
        except (KeyError, TypeError, ValueError) as exc:
            raise PipelineGateError(f"Invalid gameplay_rect for {candidate_id}") from exc
        if rect["x"] < 0 or rect["y"] < 0 or rect["width"] <= 0 or rect["height"] <= 0:
            raise PipelineGateError(f"Invalid gameplay_rect for {candidate_id}")

        comparisons = qc.get("comparison_frames")
        if not isinstance(comparisons, list):
            raise PipelineGateError(f"Render QC requires comparison_frames for {candidate_id}")
        comparison_types: set[str] = set()
        verified_comparisons: list[dict[str, Any]] = []
        for comparison in comparisons:
            if not isinstance(comparison, Mapping):
                raise PipelineGateError(f"Invalid comparison frame for {candidate_id}")
            beat_type = _slug(str(comparison.get("type", "")))
            if beat_type not in {"hook", "climax", "payoff"}:
                continue
            normalized = dict(comparison)
            for prefix in ("source", "render", "comparison"):
                frame_path = Path(str(comparison.get(f"{prefix}_frame_path", ""))).expanduser()
                if not frame_path.is_absolute():
                    frame_path = self.workspace / frame_path
                frame_path = frame_path.resolve()
                expected_hash = str(comparison.get(f"{prefix}_frame_sha256", "")).lower()
                if not frame_path.is_file() or _sha256_file(frame_path) != expected_hash:
                    raise PipelineGateError(
                        f"{prefix} comparison frame/hash is invalid for {candidate_id}:{beat_type}"
                    )
                normalized[f"{prefix}_frame_path"] = str(frame_path)
            comparison_types.add(beat_type)
            verified_comparisons.append(normalized)
        if comparison_types != {"hook", "climax", "payoff"}:
            raise PipelineGateError(
                f"Render QC requires source/render comparisons for hook, climax and payoff for {candidate_id}"
            )

        output_path = Path(str(qc.get("output_path", ""))).expanduser()
        if not output_path.is_absolute():
            output_path = self.workspace / output_path
        output_path = output_path.resolve()
        if not output_path.is_file():
            raise PipelineGateError(f"Rendered file not found for {candidate_id}: {output_path}")
        render_sha256 = _sha256_file(output_path)
        if qc.get("render_sha256") != render_sha256:
            raise PipelineGateError(f"Rendered file hash mismatch for {candidate_id}")

        try:
            width = int(qc["width"])
            height = int(qc["height"])
            duration = float(qc["duration_seconds"])
            fps = float(qc["fps"])
        except (KeyError, TypeError, ValueError) as exc:
            raise PipelineGateError(f"Incomplete render QC for {candidate_id}") from exc
        if width <= 0 or height <= 0 or height <= width:
            raise PipelineGateError(f"Rendered short must be portrait 9:16 for {candidate_id}")
        aspect_ratio = width / height
        if abs(aspect_ratio - (9 / 16)) > 0.01:
            raise PipelineGateError(
                f"Rendered short must use a 9:16 aspect ratio for {candidate_id}"
            )
        if rect["x"] + rect["width"] > width or rect["y"] + rect["height"] > height:
            raise PipelineGateError(f"gameplay_rect exceeds render bounds for {candidate_id}")
        source_width = int(source["probe"]["width"])
        source_height = int(source["probe"]["height"])
        if abs((rect["width"] / rect["height"]) - (source_width / source_height)) > 0.02:
            raise PipelineGateError(f"gameplay_rect changes source aspect ratio for {candidate_id}")
        if min(width, height) < 720:
            raise PipelineGateError(f"Rendered short is below 720p for {candidate_id}")
        source_short_edge = min(int(source["probe"]["width"]), int(source["probe"]["height"]))
        if min(width, height) > source_short_edge:
            raise PipelineGateError(
                f"Rendered short exceeds the native source edge for {candidate_id}"
            )
        if abs(duration - float(candidate["duration_seconds"])) > 1.0:
            raise PipelineGateError(f"Rendered duration does not match marker for {candidate_id}")
        source_fps = float(source["probe"]["fps"])
        expected_fps = min(source_fps, 60.0)
        fps_tolerance = max(0.5, expected_fps * 0.01)
        if fps <= 0 or fps > 60.0 + fps_tolerance:
            raise PipelineGateError(
                f"Rendered FPS must be positive and capped at 60 for {candidate_id}"
            )
        if abs(fps - expected_fps) > fps_tolerance:
            raise PipelineGateError(
                f"Rendered FPS does not preserve source cadence for {candidate_id}"
            )

        return {
            **dict(qc),
            "output_path": str(output_path),
            "verified_render_sha256": render_sha256,
            "verified_aspect_ratio": "9:16",
            "expected_fps": expected_fps,
            "fps_tolerance": fps_tolerance,
            "gameplay_rect": rect,
            "comparison_frames": verified_comparisons,
            "apparent_zoom_absent": True,
            "first_frame_hook_verified": True,
            "critical_hud_clear": True,
            "text_clear_of_critical_action": True,
            "native_audio_clear": True,
            "sharpness_acceptable": True,
            "perceptual_checks_derived": [
                "apparent_zoom_absent",
                "first_frame_hook_verified",
                "critical_hud_clear",
                "text_clear_of_critical_action",
            ],
            "perceptual_checks_measured": [
                "native_audio_clear",
                "sharpness_acceptable",
            ],
        }

    def _require_source(self) -> dict[str, Any]:
        source = self._read_json(self.workspace / "source.json", required=True)
        if source["live_id"] != self.live_id:
            raise PipelineGateError("Source manifest belongs to another live_id")
        return source

    def _transition(self, target: PipelineState) -> None:
        path = self.workspace / "pipeline_state.json"
        document = self._read_json(path, required=False)
        now = self._now().astimezone(UTC).isoformat()
        if document is None:
            if target != PipelineState.CAPTURED:
                raise PipelineGateError("The first pipeline state must be CAPTURED")
            document = {
                "schema_version": self.SCHEMA_VERSION,
                "live_id": self.live_id,
                "created_at": now,
                "current_state": target.value,
                "history": [{"state": target.value, "at": now}],
                "remote_writes_performed": False,
            }
            self._write_json(path, document)
            return

        current = PipelineState(document["current_state"])
        if current == target:
            return
        if _STATE_ORDER[target] < _STATE_ORDER[current]:
            return
        if _STATE_ORDER[target] != _STATE_ORDER[current] + 1:
            raise PipelineGateError(f"Invalid state transition: {current} -> {target}")
        document["current_state"] = target.value
        document["history"].append({"state": target.value, "at": now})
        document["updated_at"] = now
        self._write_json(path, document)

    def _refresh_evidence_manifest(self) -> dict[str, Any]:
        source = self._read_json(self.workspace / "source.json", required=True)
        candidates_document = self._read_json(
            self.workspace / "candidates.json", required=False
        ) or {"candidates": []}
        research = self._read_json(self.workspace / "research_evidence.json", required=False)
        evidence: list[dict[str, Any]] = [
            {
                "id": f"source:{source['sha256']}",
                "kind": "source_media",
                "sha256": source["sha256"],
                "path": source["path"],
                "probe": source["probe"],
            }
        ]
        for candidate in candidates_document["candidates"]:
            evidence.append(
                {
                    "id": candidate["marker_evidence_id"],
                    "kind": "factual_marker",
                    "candidate_id": candidate["candidate_id"],
                    "start": candidate["start"],
                    "end": candidate["end"],
                    "event_type": candidate["event_type"],
                    "factual_summary": candidate["factual_summary"],
                    "visual_review_required": True,
                }
            )
            for beat in candidate.get("visual_beats", []):
                evidence.append(
                    {
                        "id": beat["evidence_id"],
                        "kind": "visual_beat_frame",
                        "candidate_id": candidate["candidate_id"],
                        "beat_type": beat["type"],
                        "timestamp": beat["timestamp"],
                        "path": beat["frame_path"],
                        "sha256": beat["frame_sha256"],
                    }
                )
        if research is not None:
            for research_source in research["sources"]:
                evidence.append(
                    {
                        **research_source,
                        "source_id": research_source["id"],
                        "id": f"research:{research_source['id']}",
                        "kind": "research",
                    }
                )

        files: list[dict[str, str]] = []
        for path in sorted(self.workspace.glob("*.json")):
            if path.name == "evidence_manifest.json":
                continue
            files.append({"path": path.name, "sha256": _sha256_file(path)})
        manifest = {
            "schema_version": self.SCHEMA_VERSION,
            "live_id": self.live_id,
            "state": self.state.value if self.state else None,
            "source_qc_passed": source["quality_gate"]["passes_minimum"],
            "evidence": evidence,
            "files": files,
            "remote_writes_performed": False,
            "publish_capability_present": False,
        }
        self._write_json(self.workspace / "evidence_manifest.json", manifest)
        return manifest

    @staticmethod
    @overload
    def _read_json(path: Path, *, required: Literal[True]) -> dict[str, Any]: ...

    @staticmethod
    @overload
    def _read_json(path: Path, *, required: Literal[False]) -> dict[str, Any] | None: ...

    @staticmethod
    @overload
    def _read_json(path: Path, *, required: bool) -> dict[str, Any] | None: ...

    @staticmethod
    def _read_json(path: Path, *, required: bool) -> dict[str, Any] | None:
        if not path.exists():
            if required:
                raise PipelineGateError(f"Required pipeline artifact is missing: {path.name}")
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise PipelineGateError(f"Invalid pipeline artifact: {path}") from exc
        if not isinstance(value, dict):
            raise PipelineGateError(f"Pipeline artifact must contain an object: {path}")
        return value

    @staticmethod
    def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f"{path.suffix}.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)


def _source_quality(probe: VideoProbeResult) -> dict[str, Any]:
    short_edge = min(probe.width, probe.height)
    warnings: list[str] = []
    if short_edge < 720:
        warnings.append("SOURCE_BELOW_720P_MINIMUM")
    if short_edge < 1080:
        warnings.append("SOURCE_BELOW_PREFERRED_1080P")
    if probe.fps < 59.0:
        warnings.append("SOURCE_BELOW_PREFERRED_60FPS")
    if not probe.has_audio:
        warnings.append("SOURCE_HAS_NO_NATIVE_AUDIO")
    return {
        "passes_minimum": short_edge >= 720,
        "short_edge_px": short_edge,
        "native_1080_or_better": short_edge >= 1080,
        "native_60fps_or_better": probe.fps >= 59.0,
        "native_audio_present": probe.has_audio,
        "preferred_1080p60": short_edge >= 1080 and probe.fps >= 59.0,
        "warnings": warnings,
        "upscale_performed": False,
    }


def _load_markers(
    value: str | Path | Sequence[Mapping[str, Any]] | Mapping[str, Any],
) -> list[dict[str, Any]]:
    if isinstance(value, (str, Path)):
        path = Path(value)
        try:
            loaded: Any = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise PipelineGateError(f"Could not read markers JSON: {path}") from exc
    else:
        loaded = value
    if isinstance(loaded, Mapping):
        loaded = loaded.get("markers")
    if not isinstance(loaded, Sequence) or isinstance(loaded, (str, bytes)):
        raise PipelineGateError("Markers must be a JSON list or an object with a markers list")
    if not loaded:
        raise PipelineGateError("At least one candidate marker is required")

    required = {
        "start",
        "end",
        "event_type",
        "factual_summary",
        "enemy_visible",
        "threat",
        "payoff",
        "humor",
        "visual_beats",
        "event_rubric",
    }
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(loaded):
        if not isinstance(item, Mapping):
            raise PipelineGateError(f"Marker {index} must be an object")
        missing = required - set(item)
        if missing:
            raise PipelineGateError(f"Marker {index} missing fields: {sorted(missing)}")
        summary = str(item["factual_summary"]).strip()
        event_type = str(item["event_type"]).strip()
        if not summary or not event_type:
            raise PipelineGateError(f"Marker {index} requires event_type and factual_summary")
        boolean_fields = ("enemy_visible", "threat", "payoff", "humor")
        if any(not isinstance(item[field], bool) for field in boolean_fields):
            raise PipelineGateError(f"Marker {index} signal fields must be booleans")
        visual_beats = item["visual_beats"]
        if not isinstance(visual_beats, list):
            raise PipelineGateError(f"Marker {index} visual_beats must be a list")
        event_rubric = item["event_rubric"]
        if not isinstance(event_rubric, Mapping):
            raise PipelineGateError(f"Marker {index} event_rubric must be an object")
        try:
            start = float(item["start"])
            end = float(item["end"])
        except (TypeError, ValueError) as exc:
            raise PipelineGateError(f"Marker {index} timestamps must be numbers") from exc
        normalized.append(
            asdict(
                CandidateMarker(
                    start=start,
                    end=end,
                    event_type=event_type,
                    factual_summary=summary,
                    enemy_visible=item["enemy_visible"],
                    threat=item["threat"],
                    payoff=item["payoff"],
                    humor=item["humor"],
                    visual_beats=tuple(
                        dict(beat) for beat in visual_beats if isinstance(beat, Mapping)
                    ),
                    event_rubric=dict(event_rubric),
                )
            )
        )
    return normalized


def _validate_event_rubric(value: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Normalize the v2 event rubric and return structural rejection reasons."""

    rejections: list[str] = []
    category = _slug(str(value.get("category", "")))
    if category not in _ACCEPTED_EVENT_CATEGORIES:
        rejections.append("EVENT_CATEGORY_NOT_ACCEPTED")

    raw_scores = value.get("scores")
    if not isinstance(raw_scores, Mapping):
        raise PipelineGateError("event_rubric.scores must be an object")
    if set(raw_scores) != _RUBRIC_SCORE_FIELDS:
        raise PipelineGateError(
            "event_rubric.scores must contain exactly clarity, hook_strength, risk, "
            "progression, payoff and final_legibility"
        )
    scores: dict[str, int] = {}
    for field in sorted(_RUBRIC_SCORE_FIELDS):
        raw_score = raw_scores[field]
        if isinstance(raw_score, bool) or not isinstance(raw_score, int) or not 0 <= raw_score <= 5:
            raise PipelineGateError(f"event_rubric.scores.{field} must be an integer from 0 to 5")
        scores[field] = raw_score
    total = sum(scores.values())
    declared_total = value.get("total", total)
    if isinstance(declared_total, bool) or not isinstance(declared_total, int):
        raise PipelineGateError("event_rubric.total must be an integer")
    if declared_total != total:
        rejections.append("RUBRIC_TOTAL_MISMATCH")

    raw_hard_gates = value.get("hard_gates")
    required_gates = {
        "event_by_1_5_seconds",
        "no_idle_over_2_seconds",
        "visual_evidence_complete",
    }
    if not isinstance(raw_hard_gates, Mapping) or not required_gates <= set(raw_hard_gates):
        raise PipelineGateError(
            "event_rubric.hard_gates requires event_by_1_5_seconds, "
            "no_idle_over_2_seconds and visual_evidence_complete"
        )
    hard_gates: dict[str, bool] = {}
    for gate in sorted(required_gates):
        gate_value = raw_hard_gates[gate]
        if not isinstance(gate_value, bool):
            raise PipelineGateError(f"event_rubric.hard_gates.{gate} must be boolean")
        hard_gates[gate] = gate_value
        if not gate_value:
            rejections.append(f"HARD_GATE_{gate.upper()}_FAILED")

    raw_reasons = value.get("rejection_reasons", [])
    if not isinstance(raw_reasons, list) or any(not isinstance(item, str) for item in raw_reasons):
        raise PipelineGateError("event_rubric.rejection_reasons must be a list of strings")
    rubric = EventRubric(
        category=category,
        scores=scores,
        total=total,
        hard_gates=hard_gates,
        rejection_reasons=tuple(reason.strip() for reason in raw_reasons if reason.strip()),
    )
    normalized = asdict(rubric)
    normalized["rejection_reasons"] = list(rubric.rejection_reasons)
    return normalized, rejections


def _normalize_research_snapshot(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(snapshot, Mapping):
        raise PipelineGateError("Research evidence must be an object")
    captured_at = str(snapshot.get("captured_at", "")).strip()
    if not captured_at:
        raise PipelineGateError("Research evidence requires captured_at")
    sources = snapshot.get("sources")
    if not isinstance(sources, list) or not sources:
        raise PipelineGateError("Research evidence requires at least one source")

    normalized_sources: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    usable_count = 0
    for index, source in enumerate(sources):
        if not isinstance(source, Mapping):
            raise PipelineGateError(f"Research source {index} must be an object")
        source_id = str(source.get("id", "")).strip()
        if not source_id or source_id in seen_ids:
            raise PipelineGateError("Research source IDs must be non-empty and unique")
        seen_ids.add(source_id)
        status = str(source.get("status", "AVAILABLE")).upper()
        if status not in {"AVAILABLE", "UNAVAILABLE", "STALE", "FAILED", "NOT_APPLICABLE"}:
            raise PipelineGateError(f"Unknown research source status: {status}")
        if str(source.get("provider", "")).lower() == "vidiq" and status == "UNAVAILABLE":
            reason = str(source.get("reason", "")).strip()
            if reason != "VIDIQ_UNAVAILABLE_CREDITS":
                raise PipelineGateError(
                    "Unavailable vidIQ research must record reason=VIDIQ_UNAVAILABLE_CREDITS"
                )
        observations = source.get("observations", [])
        if not isinstance(observations, list):
            raise PipelineGateError(f"Research source observations must be a list: {source_id}")
        observations = [str(item).strip() for item in observations if str(item).strip()]
        if str(source.get("kind", "")).lower() in {"comparable", "youtube_comparable"}:
            required_comparable = {
                "url",
                "channel_id",
                "published_at",
                "views_observed",
                "mechanism",
                "limitations",
                "visual_observation",
            }
            missing_comparable = [
                field
                for field in sorted(required_comparable)
                if source.get(field) is None or str(source.get(field, "")).strip() == ""
            ]
            if missing_comparable:
                raise PipelineGateError(
                    f"Comparable {source_id} missing fields: {missing_comparable}"
                )
        if status == "AVAILABLE" and observations:
            usable_count += 1
        normalized = dict(source)
        normalized["id"] = source_id
        normalized["status"] = status
        normalized["observations"] = observations
        normalized_sources.append(normalized)
    if usable_count == 0:
        raise PipelineGateError("Research snapshot has no available source with observations")

    verified_keywords = snapshot.get("verified_keywords", [])
    if not isinstance(verified_keywords, list):
        raise PipelineGateError("verified_keywords must be a list")
    normalized_keywords: list[dict[str, Any]] = []
    research_ids = {f"research:{source_id}" for source_id in seen_ids}
    for keyword in verified_keywords:
        if not isinstance(keyword, Mapping):
            raise PipelineGateError("Each verified keyword must be an object")
        term = str(keyword.get("term", "")).strip()
        evidence_ids = _string_list(keyword.get("evidence_ids", []))
        if not term or not evidence_ids or not set(evidence_ids) <= research_ids:
            raise PipelineGateError("Verified keywords require term and valid evidence_ids")
        normalized_keywords.append({**dict(keyword), "term": term, "evidence_ids": evidence_ids})

    pattern_claims = snapshot.get("pattern_claims", [])
    if not isinstance(pattern_claims, list):
        raise PipelineGateError("pattern_claims must be a list")
    sources_by_evidence = {f"research:{source['id']}": source for source in normalized_sources}
    normalized_claims: list[dict[str, Any]] = []
    for claim in pattern_claims:
        if not isinstance(claim, Mapping):
            raise PipelineGateError("Each pattern claim must be an object")
        statement = str(claim.get("statement", "")).strip()
        claim_ids = _string_list(claim.get("evidence_ids", []))
        channels = {
            str(sources_by_evidence[evidence_id].get("channel_id", "")).strip()
            for evidence_id in claim_ids
            if evidence_id in sources_by_evidence
            and sources_by_evidence[evidence_id].get("status") == "AVAILABLE"
        }
        channels.discard("")
        if not statement or len(channels) < 3:
            raise PipelineGateError(
                "A recurring pattern claim requires evidence from at least three independent channels"
            )
        normalized_claims.append({**dict(claim), "statement": statement, "evidence_ids": claim_ids})

    return {
        **dict(snapshot),
        "captured_at": captured_at,
        "sources": normalized_sources,
        "verified_keywords": normalized_keywords,
        "pattern_claims": normalized_claims,
    }


def _research_evidence_ids(research: Mapping[str, Any]) -> set[str]:
    return {
        f"research:{source['id']}"
        for source in research.get("sources", [])
        if source.get("status") == "AVAILABLE" and source.get("observations")
    }


def _records_by_candidate(
    value: Sequence[Mapping[str, Any]] | Mapping[str, Any], collection_key: str
) -> dict[str, dict[str, Any]]:
    if isinstance(value, Mapping):
        collection: Any = value.get(collection_key)
        if collection is None and all(isinstance(item, Mapping) for item in value.values()):
            collection = [
                {"candidate_id": candidate_id, **dict(item)} for candidate_id, item in value.items()
            ]
    else:
        collection = value
    if not isinstance(collection, Sequence) or isinstance(collection, (str, bytes)):
        raise PipelineGateError(f"{collection_key} must be a candidate record list or mapping")
    records: dict[str, dict[str, Any]] = {}
    for item in collection:
        if not isinstance(item, Mapping):
            raise PipelineGateError(f"Every {collection_key} entry must be an object")
        candidate_id = str(item.get("candidate_id", "")).strip()
        if not candidate_id or candidate_id in records:
            raise PipelineGateError(f"{collection_key} candidate IDs must be unique")
        records[candidate_id] = dict(item)
    return records


def _license_tracks(manifest: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    if manifest is None:
        return {}
    tracks = manifest.get("tracks", [])
    if not isinstance(tracks, list):
        raise PipelineGateError("Music license manifest tracks must be a list")
    result: dict[str, Mapping[str, Any]] = {}
    for track in tracks:
        if not isinstance(track, Mapping):
            raise PipelineGateError("Music license track must be an object")
        track_id = str(track.get("track_id", "")).strip()
        if not track_id or track_id in result:
            raise PipelineGateError("Music track IDs must be non-empty and unique")
        result[track_id] = track
    return result


def _metric_is_evidenced(metric: str, evidence_ids: set[str], research: Mapping[str, Any]) -> bool:
    sources = {f"research:{source['id']}": source for source in research.get("sources", [])}
    for evidence_id in evidence_ids:
        source = sources.get(evidence_id)
        if source is None:
            continue
        metrics = source.get("metrics", {})
        if isinstance(metrics, Mapping) and metrics.get(metric) is not None:
            return True
    return False


def _keyword_is_supported(
    keyword: str, candidate: Mapping[str, Any], research: Mapping[str, Any]
) -> bool:
    normalized_keyword = _normalized_text(keyword)
    verified = {
        _normalized_text(str(item.get("term", "")))
        for item in research.get("verified_keywords", [])
        if isinstance(item, Mapping)
    }
    if normalized_keyword in verified:
        return True

    fact_text = _normalized_text(
        f"{candidate['event_type']} {candidate['factual_summary']}"
    ).replace("_", " ")
    fact_words = set(fact_text.split())
    keyword_words = {
        word
        for word in normalized_keyword.replace("_", " ").split()
        if len(word) >= 3 and word not in _CONTEXT_STOP_WORDS
    }
    return bool(keyword_words) and keyword_words <= fact_words


def _is_contextual_cta(cta: str, candidate: Mapping[str, Any]) -> bool:
    normalized = _normalized_text(cta)
    action_segment = normalized.rsplit(":", maxsplit=1)[-1]
    if len(_cta_action_categories(action_segment)) != 1:
        return False
    words = set(normalized.replace(":", " ").split())
    event_words = set(_normalized_text(str(candidate["event_type"])).replace("_", " ").split())
    summary_words = {
        word
        for word in _normalized_text(str(candidate["factual_summary"])).split()
        if len(word) >= 4 and word not in _CONTEXT_STOP_WORDS
    }
    observed_context = _candidate_context_tokens(candidate)
    timestamp = _format_timestamp(float(candidate["start"]))
    return bool(words & (event_words | summary_words | observed_context)) or timestamp in cta


def _cta_topic(candidate: Mapping[str, Any]) -> str:
    event_type = str(candidate.get("event_type", ""))
    if candidate.get("humor") is True:
        return "essa resenha"
    if "sniper" in event_type:
        return "esse tiro"
    if candidate.get("enemy_visible") is True or "combat" in event_type:
        return "esse combate"
    if candidate.get("threat") is True:
        return "essa tensão"
    return "essa ação"


def _candidate_context_tokens(candidate: Mapping[str, Any]) -> set[str]:
    tokens = {"acao"}
    event_type = str(candidate.get("event_type", ""))
    if candidate.get("humor") is True:
        tokens.update({"resenha", "brincadeira", "humor"})
    if "sniper" in event_type:
        tokens.update({"sniper", "tiro"})
    if candidate.get("enemy_visible") is True:
        tokens.update({"inimigo", "combate"})
    if "combat" in event_type:
        tokens.add("combate")
    if candidate.get("threat") is True:
        tokens.update({"tensao", "risco", "combate"})
    if candidate.get("payoff") is True:
        tokens.update({"desfecho", "acao"})
    return tokens


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise PipelineGateError("Expected a list of strings")
    return [item.strip() for item in value if item.strip()]


def _slug(value: str) -> str:
    normalized = _normalized_text(value)
    return re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")


def _normalized_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_value = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9:_]+", " ", ascii_value.lower()).strip()


def _format_timestamp(seconds: float) -> str:
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _canonical_hash(value: Any) -> str:
    serialized = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = [
    "CandidateMarker",
    "EventRubric",
    "LiveShortsPipeline",
    "PipelineGateError",
    "PipelineState",
    "RecordingBrief",
    "RenderQC",
    "VisualBeat",
]
