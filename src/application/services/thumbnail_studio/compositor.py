from __future__ import annotations

from typing import TYPE_CHECKING

import structlog
from PIL import Image

from src.infrastructure.imaging import branding, markers
from src.infrastructure.imaging.background import cover_resize
from src.infrastructure.imaging.fonts import FontRegistry
from src.infrastructure.imaging.grading import GRADE_PRESETS, enhance_pipeline, split_tone
from src.infrastructure.imaging.layout import Box, assert_rules
from src.infrastructure.imaging.subject import estimate_subject_box
from src.infrastructure.imaging.typography import GOLD, WHITE, WordSpec, fit_size, layered_title

if TYPE_CHECKING:
    from src.application.ports.background_remover import BackgroundRemover
    from src.application.services.thumbnail_studio.hero_sources import HeroImage
    from src.application.services.thumbnail_studio.models import CandidateSpec

logger = structlog.get_logger(__name__)


class Compositor:
    def __init__(
        self,
        font_registry: FontRegistry | None = None,
        background_remover: BackgroundRemover | None = None,
    ):
        self.font_registry = font_registry or FontRegistry()
        self.background_remover = background_remover

    def render(
        self, hero: HeroImage, spec: CandidateSpec, *, size: tuple[int, int] = (1280, 720)
    ) -> tuple[Image.Image, dict]:
        canvas = hero.image.convert("RGB")
        if canvas.size != size:
            canvas = cover_resize(canvas, size)
        if hero.source != "frame":
            try:
                import numpy as np

                canvas = enhance_pipeline(canvas)
                grade = GRADE_PRESETS.get(spec.hero.grading, GRADE_PRESETS["teal_orange"])
                arr = np.asarray(canvas).astype("float32")
                arr = (
                    split_tone(
                        arr / 255.0,
                        shadows_rgb=grade.shadows_rgb,
                        highlights_rgb=grade.highlights_rgb,
                    )
                    * 255.0
                )
                canvas = Image.fromarray(arr.clip(0, 255).astype("uint8")).convert("RGB")
            except Exception as exc:
                logger.warning("thumbnail_studio_compositor_grade_failed", error=str(exc)[:200])

        cutout = None
        if self.background_remover is not None:
            try:
                buf = _to_bytes(canvas)
                cutout = self.background_remover.cutout(buf)
            except Exception:
                cutout = None

        subject_box = estimate_subject_box(canvas, hint=spec.hero.subject_hint, cutout=cutout)

        # Draw the small brand header first so its vertical footprint is known
        # and the (much larger) main title can be placed below it instead of
        # overlapping it.
        header_bottom = 0
        header_rect: Box | None = None
        if spec.header:
            try:
                header_text = spec.header.get("text", "")
                hbox = branding.header_box(canvas.size, header_text)
                header_rect = Box(hbox.left, hbox.top, hbox.right, hbox.bottom)
                canvas = branding.draw_header(
                    canvas,
                    header_text,
                    accent_word=spec.header.get("accent_word"),
                    accent_rgb=tuple(spec.header.get("accent_rgb", (46, 123, 255))),
                )
                header_bottom = hbox.bottom + 16  # breathing room below the header
            except Exception as exc:
                logger.warning("thumbnail_studio_compositor_header_failed", error=str(exc)[:200])

        words = [
            WordSpec(text=w, gradient=GOLD if spec.accent_word_index == i else WHITE)
            for i, w in enumerate(spec.overlay_words)
        ]
        text_box = Box(0, 0, 0, 0)
        overlay_text = " ".join(spec.overlay_words)
        if words:
            margin = 40
            max_width = canvas.size[0] - 2 * margin
            title_font_size = fit_size(
                words,
                lambda s: self.font_registry.load_font("display", s),
                max_width,
                260,
                start=168,
                floor=72,
            )
            font = self.font_registry.load_font("display", title_font_size)
            try:
                canvas, box = layered_title(canvas, words, font=font, y0=header_bottom + 20)
                text_box = Box(box.left, box.top, box.right, box.bottom)
            except Exception as exc:
                logger.warning("thumbnail_studio_compositor_title_failed", error=str(exc)[:200])

        badge_box = None
        if spec.badge:
            try:
                branding.load_badge(spec.badge)
                avoid = [
                    (text_box.left, text_box.top, text_box.right, text_box.bottom),
                    (subject_box.left, subject_box.top, subject_box.right, subject_box.bottom),
                ]
                if header_rect is not None:
                    avoid.append(
                        (header_rect.left, header_rect.top, header_rect.right, header_rect.bottom)
                    )
                canvas = branding.paste_badge(canvas, spec.badge, avoid=avoid).convert("RGB")
            except Exception as exc:
                logger.warning("thumbnail_studio_compositor_badge_failed", error=str(exc)[:200])

        if spec.marker:
            try:
                cx = (subject_box.left + subject_box.right) // 2
                cy = (subject_box.top + subject_box.bottom) // 2
                canvas = markers.target_marker(canvas, cx, cy)
            except Exception as exc:
                logger.warning("thumbnail_studio_compositor_marker_failed", error=str(exc)[:200])

        text_mask = Image.new("L", size, 0)
        if words:
            from PIL import ImageDraw

            ImageDraw.Draw(text_mask).rectangle(
                [text_box.left, text_box.top, text_box.right, text_box.bottom], fill=255
            )
        violations = assert_rules(
            text_box=text_box,
            text_mask=text_mask,
            subject_box=subject_box,
            face_box=None,
            badge_box=badge_box,
        )

        return canvas, {
            "text_box": (text_box.left, text_box.top, text_box.right, text_box.bottom),
            "subject_box": (
                subject_box.left,
                subject_box.top,
                subject_box.right,
                subject_box.bottom,
            ),
            "violations": violations,
            "overlay_text": overlay_text,
        }


def _to_bytes(img: Image.Image) -> bytes:
    import io

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
