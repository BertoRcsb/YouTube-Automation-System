"""Overlay a format label on the verified source broadcast cover."""

import hashlib
import io
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from src.application.services.daily_session_store import read_json

SHORT_COVER_SIZE = (720, 1280)
SHORT_FOCUS_X = 0.33  # horizontal centre of the slice, as a fraction of the art width


def _vertical_short_cover(
    image: Image.Image, label: str, font_path: Path, focus_x: float
) -> Image.Image:
    """Crop a 9:16 slice of the live art around ``focus_x`` and stamp the format badge."""
    if not 0 <= focus_x <= 1:
        raise ValueError("Foco horizontal inválido.")
    crop_w = min(image.width, round(image.height * 9 / 16))
    x0 = max(0, min(image.width - crop_w, round(focus_x * image.width - crop_w / 2)))
    cover = image.crop((x0, 0, x0 + crop_w, image.height)).resize(
        SHORT_COVER_SIZE, Image.Resampling.LANCZOS
    )
    width, height = cover.size
    box = (round(0.12 * width), round(0.86 * height), round(0.88 * width), round(0.95 * height))
    draw = ImageDraw.Draw(cover)
    draw.rounded_rectangle(box, radius=22, fill="#981a13")
    font = ImageFont.truetype(str(font_path), max(1, round((box[3] - box[1]) * 0.72)))
    draw.text(
        ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2),
        label,
        fill="white",
        font=font,
        anchor="mm",
    )
    return cover


def make_derivative_cover(directory: Path, state: dict, kind: str) -> dict:
    label = {"shorts": "SHORT", "cuts": "CORTE", "gameplay": "GAMEPLAY"}[kind]
    live_id = state.get("live_id")
    art = state.get("art", {}).get("live", {})
    if not live_id or not art.get("path"):
        return {}
    digest = art["sha256"]
    receipts = read_json(directory / "remote_attestations.json")
    if receipts.get(live_id, {}).get("thumbnail_sha256") != digest:
        return {}
    raw = Path(art["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("A capa de origem mudou.")
    with Image.open(io.BytesIO(raw)) as original:
        image = original.convert("RGB")
    # Custom compositions can record the actual live badge bounds in original-image fractions.
    placement = directory / "covers" / f"{digest}.json"
    box = read_json(placement)["badge_box"] if placement.exists() else [0.03, 0.661, 0.205, 0.748]
    left, top, right, bottom = box
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("Área do selo inválida.")
    font_path = Path(__file__).resolve().parents[3] / "assets/fonts/Anton-Regular.ttf"
    if kind == "shorts":
        # The API only applies a Short cover that is vertical (9:16); a 16:9 one is
        # accepted but never served. Use a vertical slice of the live art instead.
        focus = (
            float(read_json(placement).get("short_focus_x", SHORT_FOCUS_X))
            if placement.exists()
            else SHORT_FOCUS_X
        )
        image = _vertical_short_cover(image, label, font_path, focus)
    else:
        x, y, r, b = [
            round(n * scale) for n, scale in zip(box, (image.width, image.height) * 2, strict=True)
        ]
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(str(font_path), max(1, round((b - y) * 0.72)))
        draw.rounded_rectangle((x, y, r, b), radius=max(1, (b - y) // 6), fill="#981a13")
        draw.text(((x + r) // 2, (y + b) // 2), label, fill="white", font=font, anchor="mm")
    out = directory / "covers" / f"{live_id}-{label}.jpg"
    out.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as stream:
        image.save(stream, format="JPEG", quality=90, optimize=True)
        tmp = Path(stream.name)
    tmp.replace(out)
    return {
        "valid": True,
        "path": str(out),
        "source": "live_cover",
        "live_id": live_id,
        "source_sha256": digest,
        "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    }
