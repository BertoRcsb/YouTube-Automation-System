"""Make a cover image the creator brings acceptable to YouTube (spec 016).

ChatGPT and Gemini return 1536x1024, square or WebP images; YouTube wants a 16:9
(or 9:16 for Shorts) PNG/JPEG under 2 MB. A valid file is returned untouched, so
its hash (and any attestation bound to it) stays the same; anything else is
center-cropped to the right aspect, resized and saved as JPEG next to the session.
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 2_000_000
_SIZES = {"short": (1080, 1920)}
_DEFAULT_SIZE = (1280, 720)


def _target(kind: str) -> tuple[int, int]:
    return _SIZES.get(kind, _DEFAULT_SIZE)


def is_upload_ready(path: Path, kind: str = "live") -> bool:
    width, height = _target(kind)
    try:
        with Image.open(path) as image:
            ok_format = str(image.format or "").upper() in {"PNG", "JPEG"}
            ok_size = image.width >= width and image.height >= height
            ok_ratio = abs(image.width / image.height - width / height) <= 0.03
    except (OSError, UnidentifiedImageError, ValueError, ZeroDivisionError):
        return False
    return ok_format and ok_size and ok_ratio and path.stat().st_size <= MAX_BYTES


def fit_cover(path: Path, out_dir: Path, kind: str = "live") -> Path:
    """Return ``path`` if upload-ready, else a fitted JPEG copy in ``out_dir``."""
    path = Path(path)
    if is_upload_ready(path, kind):
        return path
    width, height = _target(kind)
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, UnidentifiedImageError) as exc:
        raise ValueError(
            f"Não consegui abrir a imagem {path.name}: use PNG, JPEG ou WebP."
        ) from exc
    fitted = ImageOps.fit(
        image, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5)
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{path.stem}-{width}x{height}.jpg"
    for quality in (92, 88, 84, 80, 75, 70, 60):
        buffer = io.BytesIO()
        fitted.save(buffer, "JPEG", quality=quality, optimize=True, progressive=True)
        if buffer.tell() <= MAX_BYTES:
            target.write_bytes(buffer.getvalue())
            return target
    raise ValueError(f"{path.name} continua acima de 2 MB mesmo comprimida.")
