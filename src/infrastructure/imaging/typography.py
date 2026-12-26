"""Layered title compositing, ported from the thumbnail-session prototypes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

WHITE: tuple[tuple[int, int, int], tuple[int, int, int]] = ((255, 255, 255), (198, 198, 198))
GOLD: tuple[tuple[int, int, int], tuple[int, int, int]] = ((255, 221, 90), (255, 120, 0))


@dataclass(frozen=True)
class WordSpec:
    text: str
    gradient: tuple[tuple[int, int, int], tuple[int, int, int]]


@dataclass(frozen=True)
class ShadowSpec:
    dx: int = 12
    dy: int = 16
    opacity: float = 0.8
    blur: int = 9


@dataclass(frozen=True)
class GlowSpec:
    color: tuple[int, int, int] = (255, 150, 30)
    blur: int = 14
    opacity: float = 0.65


@dataclass(frozen=True)
class TextBox:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


def _vgrad(top: tuple[int, int, int], bottom: tuple[int, int, int], h: int, w: int) -> np.ndarray:
    g = np.linspace(0, 1, h)[:, None]
    col = (
        np.array(top)[None, None, :] * (1 - g[..., None])
        + np.array(bottom)[None, None, :] * g[..., None]
    )
    return np.repeat(col, w, axis=1)


def layered_title(
    canvas: Image.Image,
    words: list[WordSpec],
    *,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    size: int = 168,
    x0: int | None = None,
    y0: int = 40,
    stroke_ratio: float = 1 / 8,
    shadow: ShadowSpec = ShadowSpec(),
    glow: GlowSpec = GlowSpec(),
    bevel: float = 0.30,
) -> tuple[Image.Image, TextBox]:
    """Deterministic 5-step layered title render (shadow, glow, stroke seal, gradient fill, bevel)."""
    w, h = canvas.size
    sw = max(12, int(size * stroke_ratio))

    tmp = Image.new("L", (10, 10), 0)
    d0 = ImageDraw.Draw(tmp)
    bboxes = [d0.textbbox((0, 0), word.text, font=font, stroke_width=sw) for word in words]
    total_w = sum(bb[2] - bb[0] for bb in bboxes)

    start_x = (w - total_w) // 2 if x0 is None else x0

    xs: list[float] = []
    x = start_x
    for bb in bboxes:
        xs.append(x)
        x += bb[2] - bb[0]

    top_y = min(bb[1] for bb in bboxes) + y0
    bot_y = max(bb[3] for bb in bboxes) + y0
    text_h = bot_y - top_y
    left_x = start_x
    right_x = start_x + total_w

    full_mask = Image.new("L", (w, h), 0)
    per_word_interior: list[Image.Image] = []
    for word, wx in zip(words, xs, strict=False):
        ImageDraw.Draw(full_mask).text(
            (wx, y0), word.text, font=font, fill=255, stroke_width=sw, stroke_fill=255
        )
        im_mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(im_mask).text((wx, y0), word.text, font=font, fill=255, stroke_width=0)
        per_word_interior.append(im_mask)

    interior_union = Image.new("L", (w, h), 0)
    for m in per_word_interior:
        interior_union = ImageChops.lighter(interior_union, m)

    out = canvas.copy()

    # 1) drop shadow
    sh = Image.new("L", (w, h), 0)
    sh.paste(full_mask.point(lambda p: int(p * shadow.opacity)), (shadow.dx, shadow.dy))
    sh = sh.filter(ImageFilter.GaussianBlur(shadow.blur))
    out = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), out, sh)

    # 2) outer glow
    glow_mask = full_mask.filter(ImageFilter.GaussianBlur(glow.blur))
    garr = np.asarray(out).astype(np.float32)
    ga = (np.asarray(glow_mask).astype(np.float32) / 255.0) * glow.opacity
    garr = garr + ga[..., None] * np.array(glow.color, dtype=np.float32)
    out = Image.fromarray(np.clip(garr, 0, 255).astype(np.uint8))

    # 3) seal black stroke
    out = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), out, full_mask)

    # 4) gradient fill per word (interior only)
    base_arr = np.asarray(out).astype(np.float32)
    for word, im_mask in zip(words, per_word_interior, strict=False):
        g = _vgrad(word.gradient[0], word.gradient[1], h, w)
        mask_array = np.asarray(im_mask).astype(np.float32) / 255.0
        base_arr = base_arr * (1 - mask_array[..., None]) + g * mask_array[..., None]
    out = Image.fromarray(np.clip(base_arr, 0, 255).astype(np.uint8))

    # 5) bevel highlight band, confined to top ~32% of glyph bbox and interior union
    band_top = top_y
    band_bot = top_y + text_h * 0.32
    yy = np.arange(h)
    band = np.clip((band_bot - yy) / max(1.0, (band_bot - band_top)), 0, 1)
    band[yy < band_top] = 0
    band_img = np.tile(band[:, None], (1, w))
    m_int = np.asarray(interior_union).astype(np.float32) / 255.0
    bevel_mask = band_img * m_int
    barr = np.asarray(out).astype(np.float32)
    barr = barr + (bevel_mask * bevel)[..., None] * np.array([255.0, 255.0, 255.0])
    out = Image.fromarray(np.clip(barr, 0, 255).astype(np.uint8))

    box = TextBox(left=int(left_x), top=int(top_y), right=int(right_x), bottom=int(bot_y))
    return out, box


def fit_size(
    words: list[WordSpec],
    font_loader: Callable[[int], ImageFont.FreeTypeFont | ImageFont.ImageFont],
    max_width: int,
    max_height: int,
    *,
    start: int = 168,
    floor: int = 96,
) -> int:
    """Linear search downward from `start` to `floor` for the largest size that fits within bounds."""
    tmp = Image.new("L", (10, 10), 0)
    d0 = ImageDraw.Draw(tmp)

    def fits(size: int) -> bool:
        f = font_loader(size)
        sw = max(12, int(size / 8))
        bboxes = [d0.textbbox((0, 0), word.text, font=f, stroke_width=sw) for word in words]
        total_w = sum(bb[2] - bb[0] for bb in bboxes)
        total_h = max(bb[3] - bb[1] for bb in bboxes)
        return total_w <= max_width and total_h <= max_height

    size = start
    while size > floor:
        if fits(size):
            return size
        size -= 4
    return floor
