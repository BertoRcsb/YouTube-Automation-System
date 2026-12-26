"""Second-pass refinement of an approved image (spec 017).

A second model (Codex/GPT) may improve only fine details of an image that is
already good. The refined result is kept only when the structure is preserved:
the perceptual hash, the coarse luminance layout and the aspect ratio must stay
within limits. Otherwise the refined version is discarded and the original is
returned with the reason. This module never raises.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageFilter

REFINE_INSTRUCTIONS = (
    "ref_0.png is the approved image. Improve ONLY fine details: sharpness, realistic textures "
    "of fabric, metal and skin, hands and fingers anatomy, crisp lettering and logos exactly as "
    "they are. Do NOT touch the night vision goggles on the helmet or their mount at all: keep them "
    "exactly as they are, pixel for pixel (owner's order). Do NOT change "
    "the composition, framing, camera angle, poses, positions or sizes of any element, the head "
    "angle, the colors and lighting, the background, or any text content. Same aspect ratio."
)

HASH_SIZE = 16  # dhash default in metrics.dhash: 16x16 = 256 bits
HASH_BITS = HASH_SIZE * HASH_SIZE
MAX_HASH_BITS = int(HASH_BITS * 0.20)  # 51 of 256 bits
MAX_LUMA_MAD = 18.0
MAX_ASPECT_DELTA = 0.03
_LUMA_SIZE = (64, 36)


@dataclass(frozen=True)
class RefineResult:
    image_bytes: bytes
    refined: bool
    reason: str | None
    metrics: dict


def build_refine_prompt(extra: str | None = None) -> str:
    if extra and extra.strip():
        return f"{REFINE_INSTRUCTIONS}\n\n{extra.strip()}"
    return REFINE_INSTRUCTIONS


def _luma_small(img: Image.Image) -> Image.Image:
    return (
        img.convert("L")
        .resize(_LUMA_SIZE, Image.Resampling.LANCZOS)
        .filter(ImageFilter.GaussianBlur(1))
    )


def structure_change(original: bytes, candidate: bytes) -> dict:
    """Structural distance between the original and the refined candidate."""
    from src.infrastructure.imaging.metrics import dhash, hash_distance

    base = Image.open(io.BytesIO(original)).convert("RGB")
    cand_raw = Image.open(io.BytesIO(candidate)).convert("RGB")
    # Aspect is read before resizing; resizing to the original size would hide any change.
    aspect_delta = abs(base.width / base.height - cand_raw.width / cand_raw.height)
    cand = cand_raw.resize(base.size, Image.Resampling.LANCZOS)

    hash_bits = hash_distance(dhash(base, HASH_SIZE), dhash(cand, HASH_SIZE))

    luma_mad = _mean_abs_diff(_luma_small(base), _luma_small(cand))

    return {
        "hash_bits": int(hash_bits),
        "luma_mad": float(luma_mad),
        "aspect_delta": float(aspect_delta),
    }


def _mean_abs_diff(a: Image.Image, b: Image.Image) -> float:
    import numpy as np

    arr_a = np.asarray(a, dtype=np.float32)
    arr_b = np.asarray(b, dtype=np.float32)
    return float(np.abs(arr_a - arr_b).mean())


def structure_ok(metrics: dict) -> tuple[bool, str | None]:
    if metrics["hash_bits"] > MAX_HASH_BITS:
        return False, f"hash {metrics['hash_bits']} bits (máx {MAX_HASH_BITS})"
    if metrics["luma_mad"] > MAX_LUMA_MAD:
        return False, f"luminância {metrics['luma_mad']:.1f} (máx {MAX_LUMA_MAD})"
    if metrics["aspect_delta"] > MAX_ASPECT_DELTA:
        return False, f"proporção {metrics['aspect_delta']:.3f} (máx {MAX_ASPECT_DELTA})"
    return True, None


async def refine_image(
    image_bytes: bytes,
    *,
    refiner: Any,
    extra_instructions: str | None = None,
    aspect_ratio: str = "16:9",
    protect: Sequence[Sequence[float]] | None = None,
) -> RefineResult:
    if refiner is None:
        return RefineResult(image_bytes, False, "sem refinador", {})
    try:
        images = await refiner.generate(
            build_refine_prompt(extra_instructions),
            aspect_ratio=aspect_ratio,
            reference_images=[image_bytes],
            n=1,
        )
        if not images:
            return RefineResult(image_bytes, False, "refinador sem imagem", {})
        candidate = images[0].image_bytes
        metrics = structure_change(image_bytes, candidate)
    except Exception as exc:  # the refiner must never break the flow
        message = str(exc)[:200]
        return RefineResult(image_bytes, False, f"{type(exc).__name__}: {message}", {})

    ok, problem = structure_ok(metrics)
    if not ok:
        return RefineResult(image_bytes, False, f"estrutura mudou: {problem}", metrics)
    if protect:
        candidate = restore_regions(image_bytes, candidate, protect)
        metrics = {**metrics, "protegido": len(protect)}
    return RefineResult(candidate, True, None, metrics)


def restore_regions(
    original: bytes, candidate: bytes, boxes: Sequence[Sequence[float]], feather: float = 6.0
) -> bytes:
    """Put the original pixels back inside ``boxes`` (relative 0..1 coordinates) with a soft edge.

    Used for parts the owner locked, such as the night vision goggles drawn by Gemini: the refinement
    may improve everything else, never these regions (owner's order of 2026-12-11).
    """
    from PIL import ImageDraw

    base = Image.open(io.BytesIO(original)).convert("RGB")
    refined = (
        Image.open(io.BytesIO(candidate)).convert("RGB").resize(base.size, Image.Resampling.LANCZOS)
    )
    mask = Image.new("L", base.size, 0)
    draw = ImageDraw.Draw(mask)
    width, height = base.size
    for x0, y0, x1, y1 in boxes:
        draw.rectangle((x0 * width, y0 * height, x1 * width, y1 * height), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(feather))
    out = io.BytesIO()
    Image.composite(base, refined, mask).save(out, "PNG")
    return out.getvalue()
