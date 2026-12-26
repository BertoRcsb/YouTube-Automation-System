"""Background compositing: crop, resize, grade, vignette, grain."""

from __future__ import annotations

import numpy as np
from PIL import Image

from src.infrastructure.imaging.grading import (
    GradePreset,
    enhance_pipeline,
    film_grain,
    split_tone,
    vignette,
)


def build_background(
    src: Image.Image,
    crop_box: tuple[int, int, int, int] | None,
    *,
    grade: GradePreset,
    size: tuple[int, int] = (1280, 720),
    vignette_center: tuple[float, float] = (0.46, 0.55),
    vignette_strength: float = 0.42,
    grain_seed: int = 7,
    enhance: bool = True,
) -> Image.Image:
    """Crop (or use full image), resize, optionally enhance, grade, vignette, grain. Returns RGB at `size`."""
    im = src.convert("RGB")
    if crop_box is not None:
        im = im.crop(crop_box)
    im = im.resize(size, Image.Resampling.LANCZOS)

    if enhance:
        im = enhance_pipeline(im)

    arr = np.asarray(im).astype(np.float32) / 255.0
    arr = split_tone(arr, shadows_rgb=grade.shadows_rgb, highlights_rgb=grade.highlights_rgb)
    arr = arr * 255.0
    arr = vignette(arr, center=vignette_center, strength=vignette_strength, floor=0.45)
    arr = film_grain(arr, sigma=5.0, seed=grain_seed)
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    return out.convert("RGB")


def hud_safe_crop(
    src: Image.Image,
    *,
    hud_top_px: int = 55,
    hud_bottom_px: int = 0,
    keep_aspect: tuple[int, int] = (16, 9),
) -> tuple[int, int, int, int]:
    """Crop box excluding HUD strips, centered horizontally, at the given aspect ratio, maximal within bounds."""
    src_w, src_h = src.size
    top = hud_top_px
    bottom = src_h - hud_bottom_px
    avail_h = max(1, bottom - top)
    aspect_w, aspect_h = keep_aspect

    # Try full width first, derive height from aspect; if too tall, shrink width instead.
    target_h = avail_h
    target_w = int(round(target_h * aspect_w / aspect_h))
    if target_w > src_w:
        target_w = src_w
        target_h = int(round(target_w * aspect_h / aspect_w))
        if target_h > avail_h:
            target_h = avail_h
            target_w = int(round(target_h * aspect_w / aspect_h))

    target_w = min(target_w, src_w)
    target_h = min(target_h, avail_h)

    left = max(0, (src_w - target_w) // 2)
    right = left + target_w
    new_top = top
    new_bottom = min(bottom, new_top + target_h)

    return (left, new_top, right, new_bottom)


def cover_resize(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Resize + center-crop to exactly `size`, filling the frame (CSS object-fit: cover)."""
    target_w, target_h = size
    src_w, src_h = img.size
    src_aspect = src_w / src_h
    target_aspect = target_w / target_h

    if src_aspect > target_aspect:
        # source is wider -> scale by height, crop width
        scale = target_h / src_h
        new_w = int(round(src_w * scale))
        new_h = target_h
    else:
        scale = target_w / src_w
        new_w = target_w
        new_h = int(round(src_h * scale))

    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))
