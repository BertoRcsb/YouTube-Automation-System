"""Overlay markers: targeting reticles and directional cues."""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFilter


def target_marker(
    canvas: Image.Image,
    cx: int,
    cy: int,
    *,
    size: int = 52,
    color: tuple[int, int, int] = (255, 46, 36),
) -> Image.Image:
    """Corner-bracket targeting reticle (4 L-shaped corners), soft glow pass then a crisp pass on top."""
    w, h = canvas.size
    rgba = canvas.convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    r = size
    tick = int(size * 0.42)
    lw = 4
    corners = [(-r, -r, 1, 1), (r, -r, -1, 1), (-r, r, 1, -1), (r, r, -1, -1)]
    for dx, dy, sx, sy in corners:
        x, y = cx + dx, cy + dy
        d.line([(x, y), (x + tick * sx, y)], fill=(*color, 255), width=lw)
        d.line([(x, y), (x, y + tick * sy)], fill=(*color, 255), width=lw)
    glow = overlay.filter(ImageFilter.GaussianBlur(3))
    rgba.alpha_composite(glow)
    rgba.alpha_composite(overlay)
    return rgba.convert("RGB")


def arrow_cue(
    canvas: Image.Image,
    from_xy: tuple[int, int],
    to_xy: tuple[int, int],
    *,
    width: int = 12,
    color: tuple[int, int, int, int] = (255, 70, 30, 255),
) -> Image.Image:
    """Bold arrow (outline + glow + crisp color passes).

    CAVEAT: this effect is NOT default-on. In the live session that produced the
    reference prototypes, naively applying an arrow cue to a vidIQ-scored thumbnail
    LOWERED the score from 83 to 80. Only invoke this when a scored A/B tournament
    has proven the arrow helps for the specific thumbnail/subject it is applied to.
    """
    w, h = canvas.size
    rgba = canvas.convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    outline_color = (0, 0, 0, 255)
    d.line([from_xy, to_xy], fill=outline_color, width=width + 6)
    _draw_arrowhead(d, from_xy, to_xy, width + 6, outline_color)

    glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dg = ImageDraw.Draw(glow_layer)
    dg.line([from_xy, to_xy], fill=color, width=width)
    _draw_arrowhead(dg, from_xy, to_xy, width, color)
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(8))

    rgba.alpha_composite(overlay)
    rgba.alpha_composite(glow_layer)

    crisp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dc = ImageDraw.Draw(crisp)
    dc.line([from_xy, to_xy], fill=color, width=width)
    _draw_arrowhead(dc, from_xy, to_xy, width, color)
    rgba.alpha_composite(crisp)

    return rgba.convert("RGB")


def _draw_arrowhead(
    draw: ImageDraw.ImageDraw,
    from_xy: tuple[int, int],
    to_xy: tuple[int, int],
    width: int,
    color: tuple[int, int, int, int],
) -> None:
    import math

    (x0, y0), (x1, y1) = from_xy, to_xy
    angle = math.atan2(y1 - y0, x1 - x0)
    head_len = width * 2.2
    spread = math.radians(28)
    left = (x1 - head_len * math.cos(angle - spread), y1 - head_len * math.sin(angle - spread))
    right = (x1 - head_len * math.cos(angle + spread), y1 - head_len * math.sin(angle + spread))
    draw.polygon([to_xy, left, right], fill=color)
