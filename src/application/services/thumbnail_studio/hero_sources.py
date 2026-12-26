from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import structlog
from PIL import Image

from src.application.services.frames import extract_frame
from src.application.services.scoring import score_image
from src.infrastructure.imaging.background import build_background, cover_resize, hud_safe_crop
from src.infrastructure.imaging.grading import GRADE_PRESETS

if TYPE_CHECKING:
    from src.application.ports.providers import ImageGenerationProvider
    from src.application.services.thumbnail_studio.models import CandidateSpec, StudioRequest
    from src.application.services.thumbnail_studio.prompt_writer import PromptWriter
    from src.infrastructure.vidiq.thumbnail_tools import VidIQThumbnailTools

logger = structlog.get_logger(__name__)


@dataclass(slots=True)
class HeroImage:
    image: Image.Image
    source: str
    source_timestamp: float | None
    cost_usd: float
    vidiq_credits: float
    raw_bytes: bytes | None = None


@dataclass
class GenerationBudget:
    max_images: int
    max_cost_usd: float
    images_used: int = 0
    cost_used: float = 0.0

    def can_afford(self, n_images: int, cost: float) -> bool:
        return (self.images_used + n_images) <= self.max_images and (
            self.cost_used + cost
        ) <= self.max_cost_usd

    def spend(self, n_images: int, cost: float) -> None:
        self.images_used += n_images
        self.cost_used += cost


class FrameHeroSource:
    """CORE source: real frames from the video, always available if any frame extracts."""

    async def produce(self, spec: CandidateSpec, request: StudioRequest) -> list[HeroImage]:
        candidates: list[tuple[float, str]] = []
        tmp_dir = Path(request.output_dir) / "_frames"
        tmp_dir.mkdir(parents=True, exist_ok=True)

        if request.video_path:
            duration = request.duration or 10.0
            timestamps = _pick_timestamps(duration, request.key_moments)
            for ts in timestamps:
                out_path = tmp_dir / f"frame_{spec.concept_id}_{int(ts * 100)}.jpg"
                if extract_frame(request.video_path, ts, str(out_path)):
                    candidates.append((ts, str(out_path)))
        elif request.reference_frames:
            for i, path in enumerate(request.reference_frames):
                candidates.append((float(i), path))

        if not candidates:
            raise RuntimeError("THUMBNAIL_STUDIO_NO_FRAME: no frames could be extracted")

        scored = []
        for ts, path in candidates:
            try:
                metrics = score_image(path)
                score = float(metrics.get("score", 0.0))
            except Exception:
                score = 0.0
            scored.append((score, ts, path))
        scored.sort(key=lambda t: t[0], reverse=True)
        best_ts, best_path = scored[0][1], scored[0][2]

        src = Image.open(best_path).convert("RGB")
        grade = GRADE_PRESETS.get(spec.hero.grading, GRADE_PRESETS["teal_orange"])
        try:
            crop_box = hud_safe_crop(src)
            graded = build_background(
                src, crop_box, grade=grade, grain_seed=_seed_for(spec.concept_id)
            )
        except Exception as exc:
            logger.warning("thumbnail_studio_frame_grade_failed", error=str(exc)[:200])
            graded = cover_resize(src, (1280, 720))

        return [
            HeroImage(
                image=graded,
                source="frame",
                source_timestamp=best_ts,
                cost_usd=0.0,
                vidiq_credits=0.0,
            )
        ]


def _seed_for(concept_id: str) -> int:
    return {"A": 7, "B": 11, "C": 17}.get(concept_id, 7)


def _pick_timestamps(duration: float, key_moments: list[dict]) -> list[float]:
    timestamps: list[float] = []
    for moment in key_moments or []:
        ts = moment.get("timestamp") or moment.get("time") or moment.get("start")
        if isinstance(ts, (int, float)):
            timestamps.append(float(ts))
    if not timestamps:
        timestamps = [duration * f for f in (0.15, 0.35, 0.55, 0.75)]
    return [t for t in timestamps if 0 <= t < duration] or [max(0.0, duration / 2)]


class GeneratedHeroSource:
    def __init__(self, providers: list[ImageGenerationProvider], prompt_writer: PromptWriter):
        self.providers = providers
        self.prompt_writer = prompt_writer
        self._rr_index = 0

    async def produce(
        self, spec: CandidateSpec, request: StudioRequest, *, budget: GenerationBudget
    ) -> list[HeroImage]:
        if not self.providers or not budget.can_afford(1, 0.0):
            return []
        prompt, negative = await self.prompt_writer.hero_prompt(spec)

        for _ in range(len(self.providers)):
            provider = self.providers[self._rr_index % len(self.providers)]
            self._rr_index += 1
            try:
                if not await provider.is_available():
                    continue
                est_cost = provider.estimate_cost_usd(1)
                if not budget.can_afford(1, est_cost):
                    continue
                images = await provider.generate(
                    prompt, negative_prompt=negative, aspect_ratio="16:9"
                )
                if not images:
                    continue
                generated = images[0]
                budget.spend(1, generated.cost_usd_estimate or est_cost)
                pil_image = Image.open(io.BytesIO(generated.image_bytes)).convert("RGB")
                return [
                    HeroImage(
                        image=pil_image,
                        source=generated.provider,
                        source_timestamp=None,
                        cost_usd=generated.cost_usd_estimate or est_cost,
                        vidiq_credits=0.0,
                        raw_bytes=generated.image_bytes,
                    )
                ]
            except Exception as exc:
                logger.warning(
                    "thumbnail_studio_generated_hero_failed",
                    provider=getattr(provider, "name", "unknown"),
                    error=str(exc)[:200],
                )
                continue
        return []


class VidIQHeroSource:
    def __init__(self, tools: VidIQThumbnailTools | None):
        self.tools = tools

    async def produce(
        self, spec: CandidateSpec, request: StudioRequest, *, budget: GenerationBudget
    ) -> list[HeroImage]:
        if self.tools is None or not budget.can_afford(1, 0.0):
            return []
        try:
            prompt = f"{spec.hero.subject}, {', '.join(spec.hero.fx)}, {spec.hero.grading} grading"
            generated = await self.tools.generate(
                job_key=f"{request.run_id}#vidiq_hero", prompt=prompt
            )
            credits_used = float((generated.raw or {}).get("credits_used") or 0.0)
            budget.spend(1, 0.0)
            pil_image = Image.open(io.BytesIO(generated.image_bytes)).convert("RGB")
            return [
                HeroImage(
                    image=pil_image,
                    source="vidiq",
                    source_timestamp=None,
                    cost_usd=0.0,
                    vidiq_credits=credits_used,
                    raw_bytes=generated.image_bytes,
                )
            ]
        except Exception as exc:
            logger.warning("thumbnail_studio_vidiq_hero_failed", error=str(exc)[:200])
            return []
