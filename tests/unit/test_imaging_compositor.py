from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from src.infrastructure.imaging.background import build_background, cover_resize, hud_safe_crop
from src.infrastructure.imaging.branding import draw_header, load_badge, paste_badge
from src.infrastructure.imaging.fonts import FontRegistry
from src.infrastructure.imaging.grading import TEAL_ORANGE
from src.infrastructure.imaging.io import save_jpeg_under_2mb
from src.infrastructure.imaging.layout import (
    CANVAS,
    DURATION_BADGE_ZONE,
    Box,
    assert_rules,
    text_area_ratio,
)
from src.infrastructure.imaging.metrics import (
    dhash,
    hash_distance,
    image_metrics,
    mobile_legibility,
)
from src.infrastructure.imaging.subject import estimate_subject_box
from src.infrastructure.imaging.typography import (
    GOLD,
    WHITE,
    TextBox,
    WordSpec,
    fit_size,
    layered_title,
)

pytestmark = pytest.mark.unit


def _synthetic_source(size=(1920, 1080)) -> Image.Image:
    img = Image.new("RGB", size, (40, 60, 80))
    draw = ImageDraw.Draw(img)
    for i in range(0, size[0], 80):
        draw.line([(i, 0), (i, size[1])], fill=(90, 100, 110), width=3)
    for j in range(0, size[1], 60):
        draw.line([(0, j), (size[0], j)], fill=(70, 90, 100), width=3)
    draw.ellipse([size[0] // 3, size[1] // 3, size[0] // 2, size[1] // 2], fill=(200, 180, 60))
    return img


def test_build_background_size_and_mode():
    src = _synthetic_source()
    out = build_background(src, (0, 0, 1920, 1080), grade=TEAL_ORANGE)
    assert out.size == (1280, 720)
    assert out.mode == "RGB"


def test_build_background_custom_size():
    src = _synthetic_source()
    out = build_background(src, None, grade=TEAL_ORANGE, size=(640, 360))
    assert out.size == (640, 360)


def test_hud_safe_crop_respects_top_and_aspect():
    src = Image.new("RGB", (1280, 720))
    box = hud_safe_crop(src, hud_top_px=55)
    left, top, right, bottom = box
    assert top >= 55
    w = right - left
    h = bottom - top
    assert abs((w / h) - (16 / 9)) < 0.05


def test_cover_resize_fills_exact_size():
    src = _synthetic_source((1000, 2000))
    out = cover_resize(src, (1280, 720))
    assert out.size == (1280, 720)


def test_layered_title_deterministic_and_box():
    canvas = Image.new("RGB", (1280, 720), (10, 10, 10))
    registry = FontRegistry()
    font = registry.load_font("display", 168)
    words = [WordSpec("SOB ", WHITE), WordSpec("ATAQUE", GOLD)]

    img1, box1 = layered_title(canvas, words, font=font, size=168, y0=38)
    img2, box2 = layered_title(canvas, words, font=font, size=168, y0=38)

    assert img1.tobytes() == img2.tobytes()
    assert isinstance(box1, TextBox)
    assert box1.width > 0
    assert box1.height > 0
    assert box1 == box2

    mask = Image.new("L", (1280, 720), 0)
    from PIL import ImageDraw as _ImageDraw

    _ImageDraw.Draw(mask).rectangle([box1.left, box1.top, box1.right, box1.bottom], fill=255)
    assert text_area_ratio(mask) < 0.40


def test_fit_size_bounds():
    registry = FontRegistry()
    words = [
        WordSpec(w, WHITE) for w in ["THIS", "IS", "A", "VERY", "LONG", "TITLE", "FOR", "TESTING"]
    ]
    size = fit_size(
        words,
        lambda s: registry.load_font("display", s),
        max_width=300,
        max_height=200,
        start=168,
        floor=96,
    )
    assert 96 <= size <= 168


def test_font_registry_fallback_works_without_asset_fonts():
    registry = FontRegistry()
    display_font = registry.load_font("display", 48)
    header_font = registry.load_font("header", 48)
    assert display_font is not None
    assert header_font is not None


def test_image_metrics_keys_and_colorfulness():
    gray_img = Image.new("RGB", (200, 200), (128, 128, 128))
    metrics_gray = image_metrics(gray_img)
    expected_keys = {
        "sharpness",
        "contrast",
        "entropy",
        "brightness",
        "colorfulness",
        "saturation_mean",
    }
    assert expected_keys == set(metrics_gray.keys())
    for v in metrics_gray.values():
        assert isinstance(v, float)

    rng = np.random.default_rng(42)
    noisy_arr = rng.integers(0, 255, (200, 200, 3), dtype=np.uint8)
    noisy_img = Image.fromarray(noisy_arr, mode="RGB")
    metrics_noisy = image_metrics(noisy_img)

    assert metrics_noisy["colorfulness"] > metrics_gray["colorfulness"]
    assert metrics_gray["colorfulness"] < 1.0


def test_mobile_legibility_legible_and_not():
    dark_bg = Image.new("L", (1280, 720), 20)
    bright_mask_region = Image.new("L", (1280, 720), 0)
    draw = ImageDraw.Draw(bright_mask_region)
    draw.rectangle([100, 100, 500, 300], fill=255)

    img_with_bright_text = Image.new("RGB", (1280, 720), (20, 20, 20))
    draw2 = ImageDraw.Draw(img_with_bright_text)
    draw2.rectangle([100, 100, 500, 300], fill=(240, 240, 240))

    result = mobile_legibility(img_with_bright_text, bright_mask_region)
    assert result["legible"] is True

    flat_img = Image.new("RGB", (1280, 720), (128, 128, 128))
    result_flat = mobile_legibility(flat_img, bright_mask_region)
    assert result_flat["legible"] is False


def test_dhash_and_hash_distance():
    img = _synthetic_source((256, 256))
    h1 = dhash(img)
    h2 = dhash(img)
    assert hash_distance(h1, h2) == 0

    other = Image.new("RGB", (256, 256), (255, 0, 0))
    h3 = dhash(other)
    assert hash_distance(h1, h3) > 0


def test_save_jpeg_under_2mb(tmp_path):
    # Blocky noise upsampled with NEAREST compresses poorly (like real noisy photos)
    # but still yields to quality reduction, unlike per-pixel iid noise which is an
    # unrealistic worst case that JPEG can never shrink enough even at floor quality.
    rng = np.random.default_rng(1)
    small = rng.integers(0, 255, (300, 400, 3), dtype=np.uint8)
    big_img = Image.fromarray(small, mode="RGB").resize((4000, 3000), Image.NEAREST)
    out_path = tmp_path / "big.jpg"
    size = save_jpeg_under_2mb(big_img, out_path, floor=20)
    assert size <= 2_000_000
    assert out_path.stat().st_size == size


def test_badges_load_and_paste_none_is_noop():
    no_ps5 = load_badge("no_ps5")
    four_k = load_badge("4k_ps5")
    assert no_ps5.mode == "RGBA"
    assert four_k.mode == "RGBA"

    canvas = Image.new("RGB", (1280, 720), (10, 20, 30))
    unchanged = paste_badge(canvas, None)
    assert unchanged.tobytes() == canvas.tobytes()

    pasted = paste_badge(canvas, "no_ps5")
    assert pasted.tobytes() != canvas.tobytes()


def test_draw_header_renders_without_raising_and_changes_image():
    canvas = Image.new("RGB", (1280, 720), (5, 5, 5))
    out = draw_header(canvas, "ARMA REFORGER", accent_word="REFORGER")
    assert out.size == canvas.size
    assert out.tobytes() != canvas.tobytes()


def test_estimate_subject_box_with_cutout():
    img = Image.new("RGB", (400, 300), (0, 0, 0))
    cutout_img = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(cutout_img)
    draw.rectangle([100, 50, 300, 250], fill=(255, 255, 255, 255))
    import io as _io

    buf = _io.BytesIO()
    cutout_img.save(buf, format="PNG")

    box = estimate_subject_box(img, cutout=buf.getvalue())
    assert abs(box.left - 100) <= 5
    assert abs(box.top - 50) <= 5
    assert abs(box.right - 300) <= 5
    assert abs(box.bottom - 250) <= 5


def test_estimate_subject_box_saliency_right_third():
    img = Image.new("RGB", (900, 600), (30, 30, 30))
    draw = ImageDraw.Draw(img)
    # high-contrast rectangle in right third
    draw.rectangle([650, 150, 850, 450], fill=(255, 255, 255))
    box = estimate_subject_box(img, hint="right-third")

    region = Box(650, 150, 850, 450)
    overlap_left = max(box.left, region.left)
    overlap_top = max(box.top, region.top)
    overlap_right = min(box.right, region.right)
    overlap_bottom = min(box.bottom, region.bottom)
    overlap_area = max(0, overlap_right - overlap_left) * max(0, overlap_bottom - overlap_top)
    assert overlap_area > 0


def test_assert_rules_violations_and_clean():
    big_text_box = Box(0, 0, 1280, 300)  # > 40% of 720 height
    big_mask = Image.new("L", CANVAS, 0)
    ImageDraw.Draw(big_mask).rectangle([0, 0, 1280, 320], fill=255)
    violations = assert_rules(
        text_box=big_text_box, text_mask=big_mask, subject_box=None, face_box=None, badge_box=None
    )
    assert "TEXT_OVER_40PCT" in violations

    badge_in_zone = Box(*DURATION_BADGE_ZONE)
    small_mask = Image.new("L", CANVAS, 0)
    violations2 = assert_rules(
        text_box=Box(0, 0, 10, 10),
        text_mask=small_mask,
        subject_box=None,
        face_box=None,
        badge_box=badge_in_zone,
    )
    assert "IN_DURATION_ZONE" in violations2

    clean_mask = Image.new("L", CANVAS, 0)
    clean_violations = assert_rules(
        text_box=Box(0, 0, 10, 10),
        text_mask=clean_mask,
        subject_box=Box(0, 0, 1280, 500),
        face_box=None,
        badge_box=None,
    )
    assert clean_violations == []
