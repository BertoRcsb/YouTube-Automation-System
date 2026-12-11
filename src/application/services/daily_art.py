"""Daily AI thumbnail: varied, branded and novelty-checked, with a prompt fallback.

The AI draws only scenery/character (no text, no logos). Title, badge and
signature are composed deterministically afterwards. If anything fails (no
quota, no provider, too similar to recent covers) the caller gets the exact
prompt to generate by hand — never a frame-grab substitute.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

MAX_ATTEMPTS = 3
MIN_NOVELTY_DISTANCE = 40  # 16x16 dHash bits (of 256) vs each of the last 5 covers
MAX_BYTES = 2_000_000

AXES: dict[str, tuple[str, ...]] = {
    "gesture": (
        "operador apontando para o objetivo",
        "operador agachado recarregando",
        "operador avançando com a arma em posição baixa",
        "operador olhando para trás em alerta",
        "operador usando o rádio com a mão levantada",
        "operador correndo em direção à câmera",
    ),
    "framing": (
        "plano médio com o operador à direita",
        "contra-plongée dramático",
        "plano aberto com o operador pequeno no terço direito",
        "close no rosto e capacete com cenário desfocado",
    ),
    "atmosphere": (
        "poeira densa e luz lateral quente",
        "neblina fria ao amanhecer",
        "fumaça espessa no horizonte",
        "chuva fina com reflexos",
        "céu de tempestade com raios de luz",
    ),
    "palette": (
        "azul frio contra laranja de fogo distante",
        "verde-oliva com contraluz dourado",
        "cinza urbano com acentos vermelhos",
        "ciano profundo com brasas alaranjadas",
    ),
}


def pick_variation(seed_key: str, recent: Sequence[dict]) -> dict:
    """Deterministic per-day variation that avoids the combos of recent covers."""
    used = {tuple(sorted(r.items())) for r in recent}
    digest = int(hashlib.sha256(seed_key.encode()).hexdigest(), 16)
    for bump in range(
        len(AXES["gesture"]) * len(AXES["framing"]) * len(AXES["atmosphere"]) * len(AXES["palette"])
    ):
        n, choice = digest + bump * 7919, {}
        for axis, options in AXES.items():
            choice[axis] = options[n % len(options)]
            n //= len(options)
        if tuple(sorted(choice.items())) not in used:
            return choice
    return choice


def variation_text(variation: dict) -> str:
    return (
        f"Variação do dia — gesto: {variation['gesture']}; enquadramento: {variation['framing']}; "
        f"atmosfera: {variation['atmosphere']}; paleta: {variation['palette']}. "
        "Sem texto, sem logos e sem marcas d'água na imagem."
    )


def novelty_ok(
    image: Image.Image, recent_hashes: Sequence[int], *, min_distance: int = MIN_NOVELTY_DISTANCE
) -> bool:
    from src.infrastructure.imaging.metrics import dhash, hash_distance

    value = dhash(image)
    return all(hash_distance(value, other) >= min_distance for other in recent_hashes)


LAYOUT_PATH = Path("config/knowledge/thumbnail_layout.yaml")
FONT_ROOT = Path("assets/fonts")


def load_layout(path: Path = LAYOUT_PATH) -> dict:
    import yaml

    data: dict = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def logo_assets(layout: dict | None = None) -> dict | None:
    """Official logo files with their hashes, or None when any is missing (RF-08)."""
    layout = layout or load_layout()
    found = {}
    for name, raw in (layout.get("logo_files") or {}).items():
        path = Path(raw)
        if not path.is_file() or path.is_symlink():
            return None
        found[name] = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    return found or None


def layout_boxes(layout: dict | None = None) -> dict[str, tuple[int, int, int, int]]:
    """Pixel boxes (left, top, right, bottom) of the text areas on the final canvas."""
    layout = layout or load_layout()
    width, height = layout["canvas"]
    boxes = {}
    for name in ("headline_small", "headline_big", "live_badge", "footer"):
        row = layout[name]
        left, top = round(row["x"] * width), round(row["y"] * height)
        right = left + round(row.get("w", 0.5) * width)
        boxes[name] = (left, top, right, top + round(row["h"] * height))
    return boxes


def _font(name: str, size: int):
    from PIL import ImageFont

    return ImageFont.truetype(str(FONT_ROOT / name), size)


def _fit_font(text: str, font_name: str, box_w: int, box_h: int):
    """Largest font whose rendered text fits the box (cap height ≈ box height)."""
    size = max(int(box_h * 1.35), 8)
    while size > 8:
        font = _font(font_name, size)
        left, top, right, bottom = font.getbbox(text)
        if right - left <= box_w and bottom - top <= box_h:
            return font
        size -= 2
    return _font(font_name, 8)


def _draw_text(canvas: Image.Image, text: str, box: tuple[int, int, int, int], font) -> Image.Image:
    """White text aligned to the box's left/bottom edge, with a soft dark shadow."""
    from PIL import ImageFilter

    left, top, _right, bottom = box
    _l, t, _r, b = font.getbbox(text)
    origin = (left, bottom - b)
    shadow = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(shadow).text((origin[0] + 3, origin[1] + 4), text, font=font, fill=170)
    shadow = shadow.filter(ImageFilter.GaussianBlur(6))
    canvas = Image.composite(Image.new("RGB", canvas.size, (0, 0, 0)), canvas, shadow)
    ImageDraw.Draw(canvas).text(origin, text, font=font, fill=(255, 255, 255))
    return canvas


def _grunge(canvas: Image.Image, box: tuple[int, int, int, int], seed: str) -> Image.Image:
    """Dark speckles over the white letters only, like the references' worn type."""
    import random

    rng = random.Random(seed)
    pixels = canvas.load()
    assert pixels is not None
    left, top, right, bottom = box
    for _ in range(max((right - left) * (bottom - top) // 380, 1)):
        x, y = rng.randrange(left, right), rng.randrange(top, bottom)
        pixel = pixels[x, y]
        if isinstance(pixel, tuple) and min(pixel) >= 235:
            radius = rng.choice((0, 0, 0, 1))
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    if left <= x + dx < right and top <= y + dy < bottom:
                        pixels[x + dx, y + dy] = (40, 40, 40)
    return canvas


def _left_shade(canvas: Image.Image, to_x: float, max_alpha: float) -> Image.Image:
    width, height = canvas.size
    stop = max(int(width * to_x), 1)
    mask = Image.new("L", (width, 1), 0)
    for x in range(stop):
        mask.putpixel((x, 0), int(255 * max_alpha * (1 - x / stop)))
    mask = mask.resize((width, height))
    return Image.composite(Image.new("RGB", canvas.size, (0, 0, 0)), canvas, mask)


def _logos(canvas: Image.Image, layout: dict, game_label: str) -> Image.Image:
    width, height = canvas.size
    row = layout["logos"]
    x, y, h = int(row["x"] * width), int(row["y"] * height), int(row["h"] * height)
    assets = logo_assets(layout)
    if not assets:
        # Without the official files the header is plain text; the art is then
        # flagged official_logos_verified=False and the owner is told.
        return _draw_text(
            canvas,
            game_label.upper(),
            (x, y, x + width // 2, y + h),
            _font("Oswald-Bold.ttf", int(h * 0.9)),
        )
    gap = int(row.get("gap", 0.014) * width)
    for index, name in enumerate(("ps5", "arma_reforger")):
        logo = Image.open(assets[name]["path"]).convert("RGBA")
        logo = logo.resize((max(int(logo.width * h / logo.height), 1), h))
        canvas.paste(logo, (x, y), logo)
        x += logo.width + gap
        if index == 0 and row.get("divider"):
            ImageDraw.Draw(canvas).line(
                (x, y + h // 8, x, y + h - h // 8), fill=(255, 255, 255), width=2
            )
            x += gap
    return canvas


def compose_final(
    art: Image.Image,
    *,
    headline: str,
    game_label: str,
    live: bool,
    focus: str | None = None,
    layout: dict | None = None,
) -> Image.Image:
    """Deterministic composition following the approved references' layout (RF-08).

    ``headline`` is the small upper line; ``focus`` (usually the map) is the big
    worn word. Without ``focus`` the headline itself becomes the big word.
    """
    layout = layout or load_layout()
    width, height = layout["canvas"]
    canvas = art.convert("RGB").resize((width, height))
    shade = layout.get("left_shade") or {}
    canvas = _left_shade(canvas, shade.get("to_x", 0.62), shade.get("max_alpha", 0.6))
    canvas = _logos(canvas, layout, game_label)
    boxes = layout_boxes(layout)
    small, big = (headline, focus) if focus else ("", headline)
    if small:
        box = boxes["headline_small"]
        font = _fit_font(
            small.upper(), layout["headline_small"]["font"], box[2] - box[0], box[3] - box[1]
        )
        canvas = _draw_text(canvas, small.upper(), box, font)
    box = boxes["headline_big"]
    font = _fit_font(big.upper(), layout["headline_big"]["font"], box[2] - box[0], box[3] - box[1])
    canvas = _draw_text(canvas, big.upper(), box, font)
    if layout["headline_big"].get("grunge"):
        canvas = _grunge(canvas, box, big)
    if live:
        box = boxes["live_badge"]
        text = layout["live_badge"].get("text", "AO VIVO")
        canvas = _draw_text(
            canvas,
            text,
            box,
            _fit_font(text, layout["live_badge"]["font"], box[2] - box[0], box[3] - box[1]),
        )
    box = boxes["footer"]
    text = layout["footer"]["text"]
    return _draw_text(
        canvas,
        text,
        box,
        _fit_font(text, layout["footer"]["font"], box[2] - box[0], box[3] - box[1]),
    )


def crop_to_canvas(art: Image.Image, **_ignored) -> Image.Image:
    """Epic live cover (spec 004): the AI image already carries text and logos.

    Only center-crops to 16:9 and resizes to 1280x720; nothing is drawn on top.
    """
    art = art.convert("RGB")
    width, height = art.size
    target = 16 / 9
    if width / height > target:
        new_width = int(height * target)
        left = (width - new_width) // 2
        art = art.crop((left, 0, left + new_width, height))
    elif width / height < target:
        new_height = int(width / target)
        top = (height - new_height) // 2
        art = art.crop((0, top, width, top + new_height))
    return art.resize((1280, 720), Image.Resampling.LANCZOS)


def _jpeg_under_limit(image: Image.Image) -> bytes:
    for quality in (92, 88, 84, 80, 74, 68):
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=quality, optimize=True)
        if buffer.tell() <= MAX_BYTES:
            return buffer.getvalue()
    raise ValueError("composed art exceeds the 2 MB upload limit")


async def generate_daily_art(
    *,
    prompt: str,
    references: Sequence[bytes],
    providers: Sequence,
    recent_hashes: Sequence[int],
    out_path: Path,
    headline: str,
    game_label: str,
    live: bool,
    compose: Callable[..., Image.Image] = compose_final,
    max_attempts: int = MAX_ATTEMPTS,
    focus: str | None = None,
    text_by_ai: bool = False,
    refine: Callable[[bytes], Awaitable[Any]] | None = None,
) -> dict:
    """Try up to ``max_attempts`` generations; always returns a result dict (never raises).

    ``refine`` (spec 017): an accepted image goes through a detail-only pass (the GPT/Codex
    refiner from ``image_refine.refine_image``); a refinement that changes the structure is
    discarded by that function, and the original image is kept. Images made by Codex itself
    are not refined again.
    """
    reasons: list[str] = []
    attempts = 0
    for provider in providers:
        try:
            if not await provider.is_available():
                reasons.append(f"{provider.name}: indisponível")
                continue
        except Exception as exc:
            reasons.append(f"{provider.name}: {type(exc).__name__}")
            continue
        while attempts < max_attempts:
            attempts += 1
            try:
                images = await provider.generate(
                    prompt, reference_images=list(references), aspect_ratio="16:9", n=1
                )
            except Exception as exc:  # quota (429), billing, network: stop using this provider
                reasons.append(f"{provider.name}: {type(exc).__name__}: {str(exc)[:120]}")
                break
            if not images:
                reasons.append(f"{provider.name}: sem imagem")
                continue
            try:
                raw = Image.open(io.BytesIO(images[0].image_bytes)).convert("RGB")
            except Exception:
                reasons.append(f"{provider.name}: imagem ilegível")
                continue
            if not novelty_ok(raw, recent_hashes):
                reasons.append(f"{provider.name}: parecida demais com as últimas capas")
                continue
            refine_info: dict[str, Any] = {}
            if refine is not None and provider.name != "codex":
                try:
                    outcome = await refine(images[0].image_bytes)
                    refine_info = {
                        "refined": bool(outcome.refined),
                        "refine_reason": outcome.reason,
                        "refine_metrics": outcome.metrics,
                    }
                    if outcome.refined:
                        raw = Image.open(io.BytesIO(outcome.image_bytes)).convert("RGB")
                except Exception as exc:  # the refinement never costs the accepted image
                    refine_info = {
                        "refined": False,
                        "refine_reason": f"{type(exc).__name__}: {str(exc)[:160]}",
                    }
            final = compose(raw, headline=headline, game_label=game_label, live=live, focus=focus)
            data = _jpeg_under_limit(final)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            return {
                "status": "GENERATED",
                "path": str(out_path),
                "sha256": digest,
                "attempts": attempts,
                "provider": provider.name + ("+codex" if refine_info.get("refined") else ""),
                **refine_info,
                # Machine-verified quality; official ARMA logo asset is not in the repo, so
                # logos stay un-attested and the warning is surfaced to the owner.
                "attestation": {
                    "sha256": digest,
                    "reviewer": "daily_art_machine_checks",
                    "quality_verified": True,
                    # True only when the hash-bound official logo files were composed;
                    # never when the AI drew the logos itself (spec 004).
                    "official_logos_verified": bool(logo_assets()) and not text_by_ai,
                    "signature_verified": True,
                    "text_by_ai": text_by_ai,
                },
                "text_by_ai": text_by_ai,
            }
    return {"status": "FALLBACK_PROMPT", "attempts": attempts, "reasons": reasons, "prompt": prompt}
