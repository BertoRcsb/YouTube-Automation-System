from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal


@dataclass(slots=True)
class HeroSpec:
    subject: str
    pov: Literal["third_person", "first_person_holosight"] = "third_person"
    fx: list[str] = field(default_factory=list)
    grading: str = "teal_orange"
    subject_hint: Literal["right-third", "center", "left"] | None = "right-third"
    negative: str = (
        "text, letters, captions, watermark, logo, cartoon, low detail, deformed hands, extra limbs"
    )


@dataclass(slots=True)
class CandidateSpec:
    concept_id: Literal["A", "B", "C"]
    intent: str
    emotion: str
    overlay_words: list[str]
    accent_word_index: int | None
    hero: HeroSpec
    layout: Literal["top", "left-stacked", "center"] = "top"
    header: dict | None = None
    badge: Literal["no_ps5", "4k_ps5"] | None = None
    marker: bool = False


def _env_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(slots=True)
class StudioOptions:
    image_providers: tuple[str, ...] = ()
    max_generated_images: int = 6
    max_cost_usd: float = 1.00
    vidiq_max_credits: float = 60.0
    vidiq_scores_per_run: int = 3
    judge_mode: str = "first"
    fidelity_min: float = 70.0
    target_score: float = 90.0
    refine_rounds: int = 1
    pair_min: float = 90.0
    rembg_mode: str = "auto"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> StudioOptions:
        import os

        env = env if env is not None else os.environ
        providers_raw = env.get("THUMBNAIL_IMAGE_PROVIDERS", "")
        providers = tuple(p.strip() for p in providers_raw.split(",") if p.strip())
        return cls(
            image_providers=providers,
            max_generated_images=_env_int(env, "THUMBNAIL_MAX_GENERATED_IMAGES", 6),
            max_cost_usd=_env_float(env, "THUMBNAIL_MAX_COST_USD", 1.00),
            vidiq_max_credits=_env_float(env, "THUMBNAIL_VIDIQ_MAX_CREDITS", 60.0),
            vidiq_scores_per_run=_env_int(env, "THUMBNAIL_VIDIQ_SCORES_PER_RUN", 3),
            judge_mode=env.get("THUMBNAIL_JUDGE_MODE", "first"),
            fidelity_min=_env_float(env, "THUMBNAIL_FIDELITY_MIN", 70.0),
            target_score=_env_float(env, "THUMBNAIL_TARGET_SCORE", 90.0),
            refine_rounds=_env_int(env, "THUMBNAIL_REFINE_ROUNDS", 1),
            pair_min=_env_float(env, "THUMBNAIL_PAIR_MIN", 90.0),
            rembg_mode=env.get("THUMBNAIL_REMBG_MODE", "auto"),
        )


@dataclass(slots=True)
class StudioRequest:
    run_id: str
    output_dir: str
    title: str
    game: str | None
    identity: dict
    key_moments: list[dict]
    duration: float | None
    video_path: str | None
    rendered_path: str | None
    source_probe: dict
    brief: dict | None
    research_payload: dict
    concepts: list[dict]
    series_template: dict | None = None
    reference_frames: tuple[str, ...] = ()
    options: StudioOptions = field(default_factory=StudioOptions)


@dataclass(slots=True)
class StudioCandidate:
    concept_id: str
    image_path: str
    source_timestamp: float | None
    text_overlay: str
    metrics: dict
    hero_source: str
    studio_score: float

    def to_state_dict(self) -> dict:
        return {
            "concept": self.concept_id,
            "concept_id": self.concept_id,
            "path": self.image_path,
            "image_path": self.image_path,
            "source_timestamp": self.source_timestamp,
            "text_overlay": self.text_overlay,
            "metrics": self.metrics,
            "hero_source": self.hero_source,
            "studio_score": self.studio_score,
        }


@dataclass(slots=True)
class ResearchReceipt:
    niche: str | None = None
    game: str | None = None
    platform: str | None = None
    video_subject: str | None = None
    research_date: str | None = None
    queries_used: list[str] = field(default_factory=list)
    references_total: int = 0
    recent_references: int = 0
    outliers: int = 0
    competitor_channels: list[str] = field(default_factory=list)
    dominant_visual_patterns: list[str] = field(default_factory=list)
    saturated_patterns: list[str] = field(default_factory=list)
    emerging_patterns: list[str] = field(default_factory=list)
    audience_intent: str | None = None
    primary_keyword: str | None = None
    secondary_keywords: list[str] = field(default_factory=list)
    chosen_archetype: str | None = None
    chosen_concept: str | None = None
    concept_score: float | None = None
    fidelity_check: bool | None = None
    mobile_check: bool | None = None
    vidiq_status: str | None = None

    _POST_GENERATION_FIELDS = (
        "chosen_archetype",
        "chosen_concept",
        "concept_score",
        "fidelity_check",
        "mobile_check",
        "vidiq_status",
    )

    def is_complete(self) -> bool:
        for f in self.__dataclass_fields__:
            if f in self._POST_GENERATION_FIELDS or f.startswith("_"):
                continue
            value = getattr(self, f)
            if value is None:
                return False
            if isinstance(value, (list, str)) and len(value) == 0:
                return False
        return True

    def to_dict(self) -> dict:
        from dataclasses import asdict

        return asdict(self)


@dataclass(slots=True)
class StudioResult:
    candidates: list[StudioCandidate]
    selected_path: str
    selected_concept: str
    evaluation_payload: dict
    pair_audit: dict
    receipt_path: str
    report_path: str
    generation_mode: Literal["CORE_FRAME_ONLY", "AI_ASSISTED"]
    costs: dict
