"""Header text and badge compositing for brand identity."""

from __future__ import annotations

from math import ceil, floor
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw

from src.infrastructure.imaging.fonts import FontRegistry
from src.infrastructure.imaging.layout import DURATION_BADGE_ZONE, Box

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FONT_REGISTRY = FontRegistry()


def draw_header(
    canvas: Image.Image,
    text: str,
    *,
    accent_word: str | None = None,
    accent_rgb: tuple[int, int, int] = (46, 123, 255),
    pos: Literal["top-left", "top-right"] = "top-left",
    size: int = 44,
    stroke: int = 6,
    margin: int = 24,
) -> Image.Image:
    """Small single-line game-name header, with one word in accent color, both black-stroked."""
    out = canvas.copy().convert("RGB")
    draw = ImageDraw.Draw(out)
    font = _FONT_REGISTRY.load_font("header", size)

    words = text.split()
    accent_lower = (accent_word or "").strip().lower()

    # Measure total width first for right-aligned placement.
    spacer = " "
    widths = []
    for word in words:
        bbox = draw.textbbox((0, 0), word, font=font, stroke_width=stroke)
        widths.append(bbox[2] - bbox[0])
    space_bbox = draw.textbbox((0, 0), spacer, font=font, stroke_width=stroke)
    space_w = space_bbox[2] - space_bbox[0] or int(size * 0.3)
    total_w = sum(widths) + space_w * max(0, len(words) - 1)

    canvas_w, canvas_h = out.size
    x: float = margin if pos == "top-left" else canvas_w - margin - total_w
    y = margin

    for word, w_width in zip(words, widths, strict=False):
        color = accent_rgb if word.strip(".,:;!?").lower() == accent_lower else (255, 255, 255)
        draw.text((x, y), word, font=font, fill=color, stroke_width=stroke, stroke_fill=(0, 0, 0))
        x += w_width + space_w

    return out


def header_box(
    canvas_size: tuple[int, int],
    text: str,
    *,
    pos: Literal["top-left", "top-right"] = "top-left",
    size: int = 44,
    stroke: int = 6,
    margin: int = 24,
) -> Box:
    """Compute the bounding box `draw_header` will occupy, without drawing anything.

    Lets other elements (like the corner badge) avoid overlapping the header
    instead of only avoiding the title text and subject.
    """
    font = _FONT_REGISTRY.load_font("header", size)
    tmp = Image.new("L", (10, 10), 0)
    draw = ImageDraw.Draw(tmp)
    words = text.split()
    spacer = " "
    widths = [draw.textbbox((0, 0), word, font=font, stroke_width=stroke)[2] for word in words]
    space_bbox = draw.textbbox((0, 0), spacer, font=font, stroke_width=stroke)
    space_w = space_bbox[2] - space_bbox[0] or int(size * 0.3)
    total_w = sum(widths) + space_w * max(0, len(words) - 1)

    canvas_w, _canvas_h = canvas_size
    x = margin if pos == "top-left" else canvas_w - margin - total_w
    y = margin
    return Box(left=floor(x), top=y, right=ceil(x + total_w), bottom=y + size + stroke * 2)


def load_badge(name: Literal["no_ps5", "4k_ps5"]) -> Image.Image:
    """Load assets/branding/badge_{name}.png, raising a clear error if missing."""
    path = _REPO_ROOT / "assets" / "branding" / f"badge_{name}.png"
    if not path.exists():
        raise FileNotFoundError(
            f"Badge asset not found: {path}. Run `python3 scripts/make_badges.py` to generate it."
        )
    return Image.open(path).convert("RGBA")


def paste_badge(
    canvas: Image.Image,
    badge: Literal["no_ps5", "4k_ps5"] | None,
    *,
    corner: str = "auto",
    avoid: list[tuple[int, int, int, int]] | None = None,
) -> Image.Image:
    """Paste a badge into a corner, avoiding provided boxes and the duration-overlay zone."""
    if badge is None:
        return canvas

    badge_img = load_badge(badge)
    canvas_rgba = canvas.convert("RGBA")
    cw, ch = canvas_rgba.size
    bw, bh = badge_img.size
    margin = 24

    corners = {
        "top-left": (margin, margin),
        "top-right": (cw - margin - bw, margin),
        "bottom-left": (margin, ch - margin - bh),
        "bottom-right": (cw - margin - bw, ch - margin - bh),
    }

    avoid_boxes = [Box(*b) for b in (avoid or [])]
    avoid_boxes.append(Box(*DURATION_BADGE_ZONE))

    if corner != "auto" and corner in corners:
        chosen = corners[corner]
    else:
        best_name = None
        best_min_overlap = None
        for name, (x, y) in corners.items():
            candidate = Box(left=x, top=y, right=x + bw, bottom=y + bh)
            overlaps_any = any(candidate.overlaps(b) for b in avoid_boxes)
            # Prefer corners with no overlap; among those, any works, pick first found.
            score = 1 if overlaps_any else 0
            if best_min_overlap is None or score < best_min_overlap:
                best_min_overlap = score
                best_name = name
                if score == 0:
                    break
        chosen = corners[best_name or "top-right"]

    canvas_rgba.alpha_composite(badge_img, dest=(int(chosen[0]), int(chosen[1])))
    return canvas_rgba.convert("RGB")
