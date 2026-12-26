"""Subject-box estimation (saliency or alpha-cutout based) and optional rembg integration."""

from __future__ import annotations

import os
from typing import Literal

import numpy as np
from PIL import Image

from src.application.ports.background_remover import BackgroundRemover
from src.infrastructure.imaging.layout import Box


def _default_box(img_w: int, img_h: int, hint: str | None) -> Box:
    """~40% of image area, positioned per hint (or centered if no hint)."""
    area_w = int(img_w * 0.63)
    area_h = int(img_h * 0.63)
    if hint == "right-third":
        left = img_w - area_w
        left = max(left, int(img_w * 2 / 3) - area_w // 2)
        left = min(max(left, 0), img_w - area_w)
    elif hint == "left":
        left = 0
        left = min(max(left, 0), img_w - area_w)
    else:
        left = (img_w - area_w) // 2
    top = (img_h - area_h) // 2
    return Box(left=left, top=top, right=left + area_w, bottom=top + area_h)


def estimate_subject_box(
    img: Image.Image,
    *,
    hint: Literal["right-third", "center", "left"] | None = None,
    cutout: bytes | None = None,
) -> Box:
    """Bounding box of a cutout's alpha, or saliency-based (edge density) estimate biased by `hint`."""
    img_w, img_h = img.size

    if cutout is not None:
        try:
            import io as _io

            alpha_img = Image.open(_io.BytesIO(cutout)).convert("RGBA")
            if alpha_img.size != img.size:
                alpha_img = alpha_img.resize(img.size)
            alpha = np.asarray(alpha_img.split()[-1])
            ys, xs = np.nonzero(alpha > 10)
            if len(xs) > 0 and len(ys) > 0:
                return Box(
                    left=int(xs.min()),
                    top=int(ys.min()),
                    right=int(xs.max()) + 1,
                    bottom=int(ys.max()) + 1,
                )
        except Exception:
            pass
        return _default_box(img_w, img_h, hint)

    try:
        grid_w, grid_h = 64, 36
        gray = np.asarray(
            img.convert("L").resize((grid_w, grid_h), Image.Resampling.BILINEAR)
        ).astype(np.float32)

        gx = np.zeros_like(gray)
        gy = np.zeros_like(gray)
        gx[:, 1:-1] = gray[:, 2:] - gray[:, :-2]
        gy[1:-1, :] = gray[2:, :] - gray[:-2, :]
        edge = np.sqrt(gx**2 + gy**2)

        x0, x1 = 0, grid_w
        if hint == "right-third":
            x0 = int(grid_w * 2 / 3)
        elif hint == "left":
            x1 = int(grid_w / 3)

        region = edge[:, x0:x1]
        if region.size == 0 or float(region.max()) <= 0:
            return _default_box(img_w, img_h, hint)

        threshold = np.quantile(region, 0.75)
        mask = region >= threshold
        ys, xs = np.nonzero(mask)
        if len(xs) == 0:
            return _default_box(img_w, img_h, hint)

        xs = xs + x0
        scale_x = img_w / grid_w
        scale_y = img_h / grid_h

        left = int(xs.min() * scale_x)
        right = int((xs.max() + 1) * scale_x)
        top = int(ys.min() * scale_y)
        bottom = int((ys.max() + 1) * scale_y)

        if right <= left or bottom <= top:
            return _default_box(img_w, img_h, hint)

        return Box(left=left, top=top, right=right, bottom=bottom)
    except Exception:
        return _default_box(img_w, img_h, hint)


class RembgBackgroundRemover(BackgroundRemover):
    """Optional rembg-based cutout provider. Never a hard dependency, never raises."""

    def __init__(self, enabled_env: str = "THUMBNAIL_REMBG"):
        self._enabled_env = enabled_env

    def cutout(self, image_bytes: bytes) -> bytes | None:
        mode = os.environ.get(self._enabled_env, "auto").strip().lower()
        if mode == "off":
            return None
        try:
            import rembg
        except Exception:
            return None
        try:
            result = rembg.remove(image_bytes)
            return result if isinstance(result, bytes) else None
        except Exception:
            return None
