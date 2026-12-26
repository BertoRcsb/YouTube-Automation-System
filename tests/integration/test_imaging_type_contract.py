"""Real Pillow and NumPy regressions with generated, local image fixtures."""

from __future__ import annotations

from io import BytesIO

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from src.infrastructure.imaging.background import build_background, cover_resize
from src.infrastructure.imaging.branding import draw_header, header_box
from src.infrastructure.imaging.fonts import FontRegistry
from src.infrastructure.imaging.grading import TEAL_ORANGE, film_grain, split_tone, vignette
from src.infrastructure.imaging.metrics import dhash, mobile_legibility
from src.infrastructure.imaging.subject import estimate_subject_box
from src.infrastructure.imaging.typography import GOLD, WordSpec, layered_title

pytestmark = pytest.mark.integration


def test_grayscale_hash_matches_reference_pixel_order() -> None:
    image = Image.new("RGB", (31, 23))
    for x in range(image.width):
        for y in range(image.height):
            image.putpixel((x, y), (x * 7, y * 9, (x + y) * 4))
    pixels = image.convert("L").resize((17, 16), Image.Resampling.LANCZOS)
    expected = 0
    for row in range(16):
        for column in range(16):
            expected = (expected << 1) | int(
                pixels.getpixel((column, row)) > pixels.getpixel((column + 1, row))
            )
    assert dhash(image) == expected


def test_real_grading_and_cover_resize_are_deterministic() -> None:
    image = Image.new("RGB", (96, 64), (100, 130, 160))
    arr = np.asarray(image, dtype=np.float32) / 255
    split = split_tone(
        arr,
        shadows_rgb=TEAL_ORANGE.shadows_rgb,
        highlights_rgb=TEAL_ORANGE.highlights_rgb,
    )
    assert split.shape == arr.shape
    assert 0 <= split.min() <= split.max() <= 1
    shaded = vignette(split * 255)
    one = film_grain(shaded, seed=7)
    two = film_grain(shaded, seed=7)
    assert np.array_equal(one, two)
    assert 0 <= one.min() <= one.max() <= 255
    out = build_background(image, None, grade=TEAL_ORANGE, size=(64, 36))
    assert out.mode == "RGB" and out.size == (64, 36)
    assert cover_resize(image, (32, 32)).size == (32, 32)


def test_actual_fonts_header_and_title_render_to_integer_boxes() -> None:
    image = Image.new("RGB", (320, 180), (30, 30, 30))
    words = [WordSpec("AÇÃO", GOLD)]
    font = FontRegistry().load_font("display", 32)
    for candidate_font in (font, ImageFont.load_default()):
        output, box = layered_title(image, words, font=candidate_font, size=32, y0=42)
        assert output.size == image.size
        assert output.tobytes() != image.tobytes()
        assert box.width > 0 and box.height > 0
        assert all(isinstance(value, int) for value in (box.left, box.top, box.right, box.bottom))
    header = draw_header(image, "ARMA PS5", accent_word="PS5", pos="top-right", size=20)
    box = header_box(image.size, "ARMA PS5", pos="top-right", size=20)
    assert header.tobytes() != image.tobytes() and box.right > box.left and box.bottom > box.top
    assert all(isinstance(value, int) for value in (box.left, box.top, box.right, box.bottom))


def test_subject_alpha_and_mobile_contrast_use_real_pixels() -> None:
    image = Image.new("RGB", (100, 80), (10, 10, 10))
    rgba = Image.new("RGBA", image.size)
    ImageDraw.Draw(rgba).rectangle((20, 15, 60, 45), fill=(255, 100, 50, 255))
    buffer = BytesIO()
    rgba.save(buffer, format="PNG")
    box = estimate_subject_box(image, cutout=buffer.getvalue())
    assert (box.left, box.top, box.right, box.bottom) == (20, 15, 61, 46)
    mask = Image.new("L", image.size)
    ImageDraw.Draw(mask).rectangle((20, 15, 60, 45), fill=255)
    ImageDraw.Draw(image).rectangle((20, 15, 60, 45), fill=(255, 255, 255))
    assert mobile_legibility(image, mask, size=image.size)["legible"] is True
