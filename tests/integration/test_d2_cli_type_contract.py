"""Local regressions for typed CLI data boundaries (no remote calls)."""

from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

from src.infrastructure.imaging.metrics import dhash
from src.interfaces.cli.live_shorts_commands import _short_or_unknown
from src.interfaces.cli.pipeline_commands import _perceptual_dhash
from src.interfaces.cli.thumbnail_commands import _best_thumbnail_url

pytestmark = pytest.mark.integration


def test_local_cli_hash_matches_imaging_contract() -> None:
    image = Image.new("RGB", (31, 23))
    for x in range(image.width):
        for y in range(image.height):
            image.putpixel((x, y), (x * 7, y * 9, (x + y) * 4))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    assert _perceptual_dhash(buffer.getvalue()) == f"{dhash(image):064x}"


def test_thumbnail_url_rejects_malformed_entries() -> None:
    assert (
        _best_thumbnail_url(
            {"maxres": {"url": 17}, "high": {"url": "https://example.invalid/image"}}
        )
        == "https://example.invalid/image"
    )
    assert _best_thumbnail_url({"maxres": [1], "high": {"url": None}}) is None


def test_short_detection_preserves_explicit_and_duration_evidence() -> None:
    assert _short_or_unknown({"is_short": False, "duration": "PT10S"}) is False
    assert _short_or_unknown({"is_short": True, "duration": "PT4M"}) is True
    assert _short_or_unknown({"duration": "PT2M"}) is True
    assert _short_or_unknown({"duration": "PT5M"}) is False
    assert _short_or_unknown({}) is True
