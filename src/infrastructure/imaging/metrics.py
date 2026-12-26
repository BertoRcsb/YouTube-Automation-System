"""Image quality / similarity metrics. Zero dependency on src/application/*."""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter, ImageStat


def image_metrics(img: Image.Image) -> dict:
    """Sharpness/contrast/entropy/brightness (re-derived, same approach as thumbnail scoring)
    plus colorfulness (Hasler-Susstrunk) and mean saturation."""
    gray = img.convert("L")
    edges = gray.filter(ImageFilter.FIND_EDGES)
    sharpness = ImageStat.Stat(edges).var[0]
    contrast = ImageStat.Stat(gray).stddev[0]
    brightness = ImageStat.Stat(gray).mean[0]
    entropy = gray.entropy()

    rgb = np.asarray(img.convert("RGB")).astype(np.float32)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    rg = r - g
    yb = 0.5 * (r + g) - b
    rg_std, rg_mean = np.std(rg), np.mean(rg)
    yb_std, yb_mean = np.std(yb), np.mean(yb)
    std_root = np.sqrt(rg_std**2 + yb_std**2)
    mean_root = np.sqrt(rg_mean**2 + yb_mean**2)
    colorfulness = float(std_root + 0.3 * mean_root)

    hsv = img.convert("HSV")
    saturation_mean = float(ImageStat.Stat(hsv).mean[1])

    return {
        "sharpness": float(sharpness),
        "contrast": float(contrast),
        "entropy": float(entropy),
        "brightness": float(brightness),
        "colorfulness": colorfulness,
        "saturation_mean": saturation_mean,
    }


def mobile_legibility(
    img: Image.Image, text_mask: Image.Image, *, size: tuple[int, int] = (320, 180)
) -> dict:
    """Mean luminance inside vs outside the text mask, at a mobile thumbnail-list scale."""
    small_img = img.convert("L").resize(size, Image.Resampling.LANCZOS)
    small_mask = text_mask.resize(size, Image.Resampling.NEAREST)

    arr = np.asarray(small_img).astype(np.float32)
    mask_arr = np.asarray(small_mask).astype(np.float32) > 127

    inside = float(arr[mask_arr].mean()) if mask_arr.any() else 0.0
    outside = float(arr[~mask_arr].mean()) if (~mask_arr).any() else 0.0

    delta = abs(inside - outside)
    return {
        "inside_luminance": inside,
        "outside_luminance": outside,
        "contrast_delta": delta,
        "legible": delta > 40,
    }


def dhash(image: Image.Image, hash_size: int = 16) -> int:
    """Perceptual difference-hash, matching pipeline_commands.py's _perceptual_dhash algorithm."""
    resized = image.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = resized.tobytes()  # L mode: one byte per pixel, row-major.
    stride = hash_size + 1
    value = 0
    for row in range(hash_size):
        for column in range(hash_size):
            offset = row * stride + column
            value = (value << 1) | int(pixels[offset] > pixels[offset + 1])
    return value


def hash_distance(a: int, b: int) -> int:
    """Hamming distance between two dhash ints."""
    return bin(a ^ b).count("1")
