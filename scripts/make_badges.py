#!/usr/bin/env python3
"""Generate brand badge PNGs under assets/branding/. Pure PIL, no other dependencies.

Run with: python3 scripts/make_badges.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "assets" / "branding"

WIDTH, HEIGHT = 280, 90
RADIUS = 18
SUPERSAMPLE = 4

DEFAULT_COLOR_HEX = "#0070D1"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        REPO_ROOT / "assets" / "fonts" / "Anton-Regular.ttf",
        REPO_ROOT / "assets" / "fonts" / "Oswald-Bold.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(str(path), size)
        except (FileNotFoundError, OSError):
            continue
    return ImageFont.load_default()


def _make_badge(text: str, color_hex: str, *, border: bool = False) -> Image.Image:
    sw, sh = WIDTH * SUPERSAMPLE, HEIGHT * SUPERSAMPLE
    radius = RADIUS * SUPERSAMPLE
    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    bg = _hex_to_rgb(color_hex)
    draw.rounded_rectangle([(0, 0), (sw - 1, sh - 1)], radius=radius, fill=(*bg, 255))

    if border:
        border_width = 4 * SUPERSAMPLE
        draw.rounded_rectangle(
            [(border_width // 2, border_width // 2), (sw - 1 - border_width // 2, sh - 1 - border_width // 2)],
            radius=radius,
            outline=(255, 255, 255, 255),
            width=border_width,
        )

    font_size = int(sh * 0.42)
    font = _load_font(font_size)
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=int(sh * 0.02))
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    x = (sw - text_w) // 2 - bbox[0]
    y = (sh - text_h) // 2 - bbox[1]
    draw.text(
        (x, y),
        text,
        font=font,
        fill=(255, 255, 255, 255),
        stroke_width=int(sh * 0.015),
        stroke_fill=(0, 0, 0, 255),
    )

    return img.resize((WIDTH, HEIGHT), Image.LANCZOS)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    no_ps5 = _make_badge("NO PS5", DEFAULT_COLOR_HEX, border=False)
    no_ps5.save(OUT_DIR / "badge_no_ps5.png")

    four_k_ps5 = _make_badge("4K PS5", DEFAULT_COLOR_HEX, border=True)
    four_k_ps5.save(OUT_DIR / "badge_4k_ps5.png")

    print(f"wrote {OUT_DIR / 'badge_no_ps5.png'}")
    print(f"wrote {OUT_DIR / 'badge_4k_ps5.png'}")


if __name__ == "__main__":
    main()
