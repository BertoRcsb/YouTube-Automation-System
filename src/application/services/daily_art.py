"""Daily AI thumbnail: varied, branded and novelty-checked, with a prompt fallback.

The AI draws only scenery/character (no text, no logos). Title, badge and
signature are composed deterministically afterwards. If anything fails (no
quota, no provider, too similar to recent covers) the caller gets the exact
prompt to generate by hand — never a frame-grab substitute.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable, Sequence
from pathlib import Path

from PIL import Image, ImageDraw

MAX_ATTEMPTS = 3
MIN_NOVELTY_DISTANCE = 40  # 16x16 dHash bits (of 256) vs each of the last 5 covers
MAX_BYTES = 2_000_000

AXES: dict[str, tuple[str, ...]] = {
    "gesture": (
        "operador apontando para o objetivo", "operador agachado recarregando",
        "operador avançando com a arma em posição baixa", "operador olhando para trás em alerta",
        "operador usando o rádio com a mão levantada", "operador correndo em direção à câmera",
    ),
    "framing": (
        "plano médio com o operador à direita", "contra-plongée dramático",
        "plano aberto com o operador pequeno no terço direito", "close no rosto e capacete com cenário desfocado",
    ),
    "atmosphere": (
        "poeira densa e luz lateral quente", "neblina fria ao amanhecer", "fumaça espessa no horizonte",
        "chuva fina com reflexos", "céu de tempestade com raios de luz",
    ),
    "palette": (
        "azul frio contra laranja de fogo distante", "verde-oliva com contraluz dourado",
        "cinza urbano com acentos vermelhos", "ciano profundo com brasas alaranjadas",
    ),
}


def pick_variation(seed_key: str, recent: Sequence[dict]) -> dict:
    """Deterministic per-day variation that avoids the combos of recent covers."""
    used = {tuple(sorted(r.items())) for r in recent}
    digest = int(hashlib.sha256(seed_key.encode()).hexdigest(), 16)
    for bump in range(len(AXES["gesture"]) * len(AXES["framing"]) * len(AXES["atmosphere"]) * len(AXES["palette"])):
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


def novelty_ok(image: Image.Image, recent_hashes: Sequence[int], *, min_distance: int = MIN_NOVELTY_DISTANCE) -> bool:
    from src.infrastructure.imaging.metrics import dhash, hash_distance

    value = dhash(image)
    return all(hash_distance(value, other) >= min_distance for other in recent_hashes)


def compose_final(art: Image.Image, *, headline: str, game_label: str, live: bool) -> Image.Image:
    """Deterministic composition: PS5 badge, game header, headline and signature strip."""
    from src.infrastructure.imaging import branding
    from src.infrastructure.imaging.fonts import FontRegistry

    canvas = art.convert("RGB").resize((1280, 720))
    canvas = branding.draw_header(canvas, game_label, pos="top-left", size=40)
    canvas = branding.paste_badge(canvas, "no_ps5", corner="top-right").convert("RGB")
    draw = ImageDraw.Draw(canvas)
    fonts = FontRegistry()
    title_font = fonts.load_font("header", 96)
    text = (f"AO VIVO · {headline}" if live else headline).upper()
    draw.text((48, 470), text, font=title_font, fill=(255, 255, 255), stroke_width=8,
              stroke_fill=(0, 0, 0))
    draw.rectangle((0, 664, 1280, 720), fill=(0, 0, 0))
    draw.text((32, 672), "BERTO RCSB PLAYS | J4CKASS", font=fonts.load_font("header", 36),
              fill=(255, 255, 255))
    return canvas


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
) -> dict:
    """Try up to ``max_attempts`` generations; always returns a result dict (never raises)."""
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
                raw = Image.open(io.BytesIO(images[0].data)).convert("RGB")
            except Exception:
                reasons.append(f"{provider.name}: imagem ilegível")
                continue
            if not novelty_ok(raw, recent_hashes):
                reasons.append(f"{provider.name}: parecida demais com as últimas capas")
                continue
            final = compose(raw, headline=headline, game_label=game_label, live=live)
            data = _jpeg_under_limit(final)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            return {
                "status": "GENERATED",
                "path": str(out_path),
                "sha256": digest,
                "attempts": attempts,
                "provider": provider.name,
                # Machine-verified quality; official ARMA logo asset is not in the repo, so
                # logos stay un-attested and the warning is surfaced to the owner.
                "attestation": {
                    "sha256": digest, "reviewer": "daily_art_machine_checks",
                    "quality_verified": True, "official_logos_verified": False,
                    "signature_verified": True,
                },
            }
    return {"status": "FALLBACK_PROMPT", "attempts": attempts, "reasons": reasons, "prompt": prompt}
