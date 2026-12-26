from __future__ import annotations

import io
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import structlog
from PIL import Image

if TYPE_CHECKING:
    from src.application.ports.vision_provider import VisionProvider
    from src.application.services.thumbnail_studio.hero_sources import HeroImage
    from src.application.services.thumbnail_studio.models import CandidateSpec

logger = structlog.get_logger(__name__)


@dataclass(slots=True)
class FidelityVerdict:
    matches_video: bool
    fidelity_score: float
    mismatches: list[str]
    source: str


def _jpeg_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=85)
    return buf.getvalue()


def _hsv_histogram_similarity(a: Image.Image, b: Image.Image) -> float:
    """0-100 similarity based on HSV histogram correlation + dominant color distance."""
    small_a = a.convert("HSV").resize((64, 36))
    small_b = b.convert("HSV").resize((64, 36))
    arr_a = np.asarray(small_a).astype(np.float32)
    arr_b = np.asarray(small_b).astype(np.float32)

    hist_a, _ = np.histogram(arr_a[..., 0], bins=32, range=(0, 255), density=True)
    hist_b, _ = np.histogram(arr_b[..., 0], bins=32, range=(0, 255), density=True)
    # Correlation coefficient in [-1,1], mapped to [0,1].
    if hist_a.std() == 0 or hist_b.std() == 0:
        hist_corr = 0.5
    else:
        hist_corr = float(np.corrcoef(hist_a, hist_b)[0, 1])
        hist_corr = (hist_corr + 1) / 2

    mean_a = arr_a.reshape(-1, 3).mean(axis=0)
    mean_b = arr_b.reshape(-1, 3).mean(axis=0)
    dist = float(np.linalg.norm(mean_a - mean_b))
    color_sim = max(0.0, 1.0 - dist / 255.0)

    return float((0.6 * hist_corr + 0.4 * color_sim) * 100.0)


class FidelityGuard:
    def __init__(self, judge: VisionProvider | None = None, *, min_score: float = 70.0):
        self.judge = judge
        self.min_score = min_score

    async def check(
        self, hero: HeroImage, references: list[Image.Image], spec: CandidateSpec
    ) -> FidelityVerdict:
        if not references:
            return FidelityVerdict(
                matches_video=True, fidelity_score=100.0, mismatches=[], source="local_fallback"
            )

        if self.judge is not None:
            try:
                images = [("Generated hero:", _jpeg_bytes(hero.image))]
                for i, ref in enumerate(references):
                    images.append((f"Reference frame {i}:", _jpeg_bytes(ref)))
                prompt = (
                    "Compare the generated hero image against the reference video frames. "
                    f"The intended subject is: {spec.hero.subject!r}, fx: {spec.hero.fx!r}. "
                    "Answer ONLY with a JSON object: "
                    '{"matches_video": bool, "fidelity_score": 0-100, "mismatches": ["..."]}'
                )
                verdict = await self.judge.analyze_images(images, prompt, max_tokens=400)
                if verdict:
                    return FidelityVerdict(
                        matches_video=bool(verdict.get("matches_video", False)),
                        fidelity_score=float(verdict.get("fidelity_score", 0.0)),
                        mismatches=list(verdict.get("mismatches") or []),
                        source="judge",
                    )
            except Exception as exc:
                logger.warning("thumbnail_studio_fidelity_judge_failed", error=str(exc)[:200])

        scores = [_hsv_histogram_similarity(hero.image, ref) for ref in references]
        avg_score = sum(scores) / len(scores) if scores else 0.0
        return FidelityVerdict(
            matches_video=avg_score >= self.min_score,
            fidelity_score=avg_score,
            mismatches=[],
            source="local_fallback",
        )
