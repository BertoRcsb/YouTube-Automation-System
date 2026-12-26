"""Numpy-based color grading primitives, ported from the thumbnail-session prototypes."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageEnhance, ImageOps


@dataclass(frozen=True)
class GradePreset:
    shadows_rgb: tuple[float, float, float]
    highlights_rgb: tuple[float, float, float]


TEAL_ORANGE = GradePreset(shadows_rgb=(0.0, 0.08, 0.12), highlights_rgb=(0.14, 0.05, -0.08))
DESATURATED_BLUE = GradePreset(shadows_rgb=(-0.02, 0.06, 0.14), highlights_rgb=(0.0, 0.0, 0.0))

GRADE_PRESETS: dict[str, GradePreset] = {
    "teal_orange": TEAL_ORANGE,
    "desaturated_blue": DESATURATED_BLUE,
}


def split_tone(
    arr: np.ndarray,
    *,
    shadows_rgb: tuple[float, float, float],
    highlights_rgb: tuple[float, float, float],
    shadow_gain: float = 0.5,
    highlight_gain: float = 0.5,
) -> np.ndarray:
    """arr is HxWx3 float32 in [0,1]. Returns a new array, same shape, clipped to [0,1]."""
    arr = np.asarray(arr, dtype=np.float32)
    luma = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    shadow_mask = np.clip(1.0 - luma * 1.6, 0.0, 1.0)[..., None]
    highlight_mask = np.clip((luma - 0.3) * 1.6, 0.0, 1.0)[..., None]
    shadows = np.array(shadows_rgb, dtype=np.float32)
    highlights = np.array(highlights_rgb, dtype=np.float32)
    out = arr + shadow_mask * shadows * shadow_gain + highlight_mask * highlights * highlight_gain
    return np.asarray(np.clip(out, 0.0, 1.0))


def vignette(
    arr: np.ndarray,
    *,
    center: tuple[float, float] = (0.46, 0.55),
    strength: float = 0.42,
    floor: float = 0.45,
) -> np.ndarray:
    """arr is HxWx3 float32 in [0,1] (or [0,255]). Applies a radial vignette, returns same shape/scale."""
    arr = np.asarray(arr, dtype=np.float32)
    h, w = arr.shape[0], arr.shape[1]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w * center[0], h * center[1]
    d = np.sqrt(((xx - cx) / (w * 0.8)) ** 2 + ((yy - cy) / (h * 0.8)) ** 2)
    vig = np.clip(1.0 - (d**2) * strength, floor, 1.0)[..., None]
    return np.asarray(arr * vig)


def film_grain(arr: np.ndarray, *, sigma: float = 5.0, seed: int = 7) -> np.ndarray:
    """arr is HxWx3 in [0,255] float/uint. Adds gaussian grain, returns float32 clipped to [0,255]."""
    arr = np.asarray(arr, dtype=np.float32)
    h, w = arr.shape[0], arr.shape[1]
    rng = np.random.default_rng(seed)
    grain = rng.normal(0, sigma, (h, w, 1)).astype(np.float32)
    return np.asarray(np.clip(arr + grain, 0, 255))


def enhance_pipeline(
    img: Image.Image,
    *,
    sharpness: float = 1.6,
    contrast: float = 1.25,
    color: float = 1.15,
    brightness: float = 1.0,
    autocontrast_cutoff: int = 1,
) -> Image.Image:
    """PIL ImageOps.autocontrast + ImageEnhance.Sharpness/Contrast/Color/Brightness, in that order."""
    out = ImageOps.autocontrast(img, cutoff=autocontrast_cutoff)
    out = ImageEnhance.Sharpness(out).enhance(sharpness)
    out = ImageEnhance.Contrast(out).enhance(contrast)
    out = ImageEnhance.Color(out).enhance(color)
    if brightness != 1.0:
        out = ImageEnhance.Brightness(out).enhance(brightness)
    return out
