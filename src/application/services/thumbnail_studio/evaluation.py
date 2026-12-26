from __future__ import annotations

import io
from typing import TYPE_CHECKING, Any

import structlog
from PIL import Image

from src.infrastructure.imaging.metrics import image_metrics

if TYPE_CHECKING:
    from src.application.ports.vision_provider import VisionProvider
    from src.application.services.thumbnail_studio.models import CandidateSpec
    from src.infrastructure.vidiq.thumbnail_tools import VidIQThumbnailTools

logger = structlog.get_logger(__name__)


def _local_score(image: Image.Image, violations: list[str]) -> float:
    """Weighted average of normalized sharpness/contrast/colorfulness, minus violation penalties.

    Normalization caps are chosen from observed ranges for 1280x720 JPEG
    thumbnails (sharpness up to ~3000, contrast up to ~80, colorfulness up
    to ~100), each clamped to [0,1] then averaged with equal weight into a
    0-100 base score; each layout violation subtracts 10 points.
    """
    metrics = image_metrics(image)
    sharp = min(metrics["sharpness"], 3000.0) / 3000.0
    contrast = min(metrics["contrast"], 80.0) / 80.0
    colorfulness = min(metrics["colorfulness"], 100.0) / 100.0
    base = (sharp * 0.4 + contrast * 0.35 + colorfulness * 0.25) * 100.0
    penalty = len(violations) * 10
    return max(0.0, min(100.0, base - penalty))


def _jpeg_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=85)
    return buf.getvalue()


class Tournament:
    def __init__(
        self,
        judge: VisionProvider | None = None,
        vidiq_tools: VidIQThumbnailTools | None = None,
        *,
        weights: tuple[float, float, float] = (0.35, 0.40, 0.25),
    ):
        self.judge = judge
        self.vidiq_tools = vidiq_tools
        self.weights = weights

    def _weights_for(self, has_judge: bool, has_vidiq: bool) -> tuple[float, float, float]:
        local_w, judge_w, vidiq_w = self.weights
        if has_judge and has_vidiq:
            return local_w, judge_w, vidiq_w
        if has_judge and not has_vidiq:
            total = local_w + judge_w
            return local_w / total, judge_w / total, 0.0
        if has_vidiq and not has_judge:
            total = local_w + vidiq_w
            return local_w / total, 0.0, vidiq_w / total
        return 1.0, 0.0, 0.0

    async def _judge_score(self, image: Image.Image, title: str, label: str) -> float | None:
        if self.judge is None:
            return None
        try:
            prompt = (
                f"Evaluate this YouTube thumbnail for the video titled {title!r}. "
                'Answer ONLY with JSON: {"clarity":0-10,"emotion":0-10,"mobile_legibility":0-10,'
                '"title_match":0-10,"fidelity":0-10,"click_intent":0-10}'
            )
            verdict = await self.judge.analyze_images(
                [(label, _jpeg_bytes(image))], prompt, max_tokens=300
            )
            if not verdict:
                return 50.0
            fields = (
                "clarity",
                "emotion",
                "mobile_legibility",
                "title_match",
                "fidelity",
                "click_intent",
            )
            values = [float(verdict.get(f, 5)) for f in fields]
            return (sum(values) / len(values)) * 10.0
        except Exception as exc:
            logger.warning("thumbnail_studio_judge_failed", error=str(exc)[:200])
            return 50.0

    async def rank(
        self,
        rendered: list[tuple[CandidateSpec, Image.Image, dict]],
        title: str,
        references: list[Image.Image],
        *,
        vidiq_budget_remaining: int,
    ) -> dict[str, Any]:
        variants: list[dict[str, Any]] = []
        for i, (spec, image, render_meta) in enumerate(rendered):
            local_score = _local_score(image, render_meta.get("violations", []))
            judge_score = await self._judge_score(image, title, f"Thumbnail {spec.concept_id}-{i}:")
            variants.append(
                {
                    "spec": spec,
                    "image": image,
                    "render_meta": render_meta,
                    "local_score": local_score,
                    "judge_score": judge_score,
                    "vidiq_score": None,
                    "_rank_pre_vidiq": local_score + (judge_score or 0.0),
                }
            )

        vidiq_budget = max(0, min(3, vidiq_budget_remaining))
        if self.vidiq_tools is not None and vidiq_budget > 0:
            prioritized = sorted(variants, key=lambda v: v["_rank_pre_vidiq"], reverse=True)
            for v in prioritized[:vidiq_budget]:
                try:
                    buf = io.BytesIO()
                    v["image"].convert("RGB").save(buf, "JPEG", quality=90)
                    score_result = await self.vidiq_tools.score(image=buf.getvalue())
                    v["vidiq_score"] = float(score_result.score)
                except Exception as exc:
                    logger.warning("thumbnail_studio_vidiq_score_failed", error=str(exc)[:200])
                    v["vidiq_score"] = None

        for v in variants:
            has_judge = v["judge_score"] is not None
            has_vidiq = v["vidiq_score"] is not None
            local_w, judge_w, vidiq_w = self._weights_for(has_judge, has_vidiq)
            total = v["local_score"] * local_w
            if has_judge:
                total += v["judge_score"] * judge_w
            if has_vidiq:
                total += v["vidiq_score"] * vidiq_w
            v["total_score"] = total
            del v["_rank_pre_vidiq"]

        by_concept: dict[str, list[dict[str, Any]]] = {"A": [], "B": [], "C": []}
        for v in variants:
            by_concept.setdefault(v["spec"].concept_id, []).append(v)
        for cid in by_concept:
            by_concept[cid].sort(key=lambda v: v["total_score"], reverse=True)

        overall_winner = max(variants, key=lambda v: v["total_score"]) if variants else None
        return {"by_concept": by_concept, "overall_winner": overall_winner}
