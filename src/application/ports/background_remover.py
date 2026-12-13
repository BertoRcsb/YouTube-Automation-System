from __future__ import annotations

from typing import Protocol


class BackgroundRemover(Protocol):
    """Provider-agnostic port for background removal (image cutout)."""

    def cutout(self, image_bytes: bytes) -> bytes | None:
        """Return RGBA PNG bytes with background removed, or None when unavailable."""
        ...
