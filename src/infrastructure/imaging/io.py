"""Image load/save helpers."""

from __future__ import annotations

import io as _io
from pathlib import Path

from PIL import Image


def save_jpeg_under_2mb(
    img: Image.Image, path: str | Path, *, start_quality: int = 93, floor: int = 60
) -> int:
    """Save as JPEG, stepping quality down from start_quality to floor until under 2MB. Returns final size."""
    path = Path(path)
    quality = start_quality
    rgb = img.convert("RGB")
    while True:
        rgb.save(path, "JPEG", quality=quality, optimize=True)
        size = path.stat().st_size
        if size < 2_000_000 or quality <= floor:
            return size
        quality -= 5


def load_rgb(path_or_bytes: str | Path | bytes) -> Image.Image:
    """Load an image from a path or raw bytes and convert to RGB."""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        return Image.open(_io.BytesIO(path_or_bytes)).convert("RGB")
    return Image.open(path_or_bytes).convert("RGB")
