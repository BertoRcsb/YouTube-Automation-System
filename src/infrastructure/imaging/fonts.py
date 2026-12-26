"""Font resolution registry with graceful fallback chains."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Literal

from PIL import ImageFont

_REPO_ROOT = Path(__file__).resolve().parents[3]

_UBUNTU_VARIABLE = "/usr/share/fonts/truetype/ubuntu/Ubuntu[wdth,wght].ttf"
_DEJAVU_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _try_truetype(path: str | Path, size: int) -> ImageFont.FreeTypeFont | None:
    try:
        return ImageFont.truetype(str(path), size)
    except (FileNotFoundError, OSError):
        return None


def _try_ubuntu_condensed_bold(size: int) -> ImageFont.FreeTypeFont | None:
    font = _try_truetype(_UBUNTU_VARIABLE, size)
    if font is None:
        return None
    with contextlib.suppress(Exception):
        font.set_variation_by_name(b"Condensed Bold")
    return font


class FontRegistry:
    """Resolves display/header fonts with a documented fallback chain, caching resolved paths."""

    def __init__(self, identity_config: dict | None = None):
        self._identity_config = identity_config or {}
        self._resolved_path: dict[str, str] = {}
        self._resolved_ubuntu: dict[str, bool] = {}

    def _configured_path(self, role: str) -> str | None:
        fonts_cfg = (
            (self._identity_config.get("fonts") or {})
            if isinstance(self._identity_config, dict)
            else {}
        )
        return fonts_cfg.get(role)

    def load_font(
        self, role: Literal["display", "header"], size: int
    ) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        # Fast path: we already resolved a concrete file path for this role.
        if role in self._resolved_path:
            font = _try_truetype(self._resolved_path[role], size)
            if font is not None:
                return font
        if self._resolved_ubuntu.get(role):
            font = _try_ubuntu_condensed_bold(size)
            if font is not None:
                return font

        candidates: list[str] = []
        configured = self._configured_path(role)
        if configured:
            candidates.append(
                str(_REPO_ROOT / configured) if not Path(configured).is_absolute() else configured
            )

        if role == "display":
            candidates += [
                str(_REPO_ROOT / "assets" / "fonts" / "Anton-Regular.ttf"),
                str(_REPO_ROOT / "assets" / "fonts" / "BebasNeue-Regular.ttf"),
            ]
        else:
            candidates += [
                str(_REPO_ROOT / "assets" / "fonts" / "Oswald-Bold.ttf"),
            ]

        for path in candidates:
            font = _try_truetype(path, size)
            if font is not None:
                self._resolved_path[role] = path
                return font

        font = _try_ubuntu_condensed_bold(size)
        if font is not None:
            self._resolved_ubuntu[role] = True
            return font

        font = _try_truetype(_DEJAVU_BOLD, size)
        if font is not None:
            self._resolved_path[role] = _DEJAVU_BOLD
            return font

        return ImageFont.load_default()
