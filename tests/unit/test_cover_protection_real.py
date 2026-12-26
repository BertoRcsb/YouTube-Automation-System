import asyncio
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from src.application.services.daily_cover_flow import _refine_inbox_bytes, inbox_protect
from src.application.services.image_refine import restore_regions
from src.interfaces.cli.improvement_commands import _refiner_for


def _png(color: tuple[int, int, int]) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (96, 96), color).save(output, "PNG")
    return output.getvalue()


@pytest.mark.parametrize(
    "payload",
    [
        "{",
        "{}",
        '{"boxes": null}',
        '{"boxes": [[0,0,1,1],[1,2]]}',
        '{"boxes": [[0,0,2,1]]}',
        '{"boxes": [[0,0,NaN,1]]}',
        '{"boxes": [[false,0,1,1]]}',
        '{"boxes": [[0,0,"1",1]]}',
    ],
)
def test_invalid_protection_retains_original(tmp_path: Path, payload: str) -> None:
    folder = tmp_path / "cover_inbox" / "video"
    folder.mkdir(parents=True)
    (folder / "protect.json").write_text(payload, encoding="utf-8")
    original = _png((255, 0, 0))
    # The actual CLI adapter with no configured provider is local-only. A
    # malformed lock must be rejected before even this adapter is invoked.
    result = asyncio.run(_refine_inbox_bytes(tmp_path, "video", _refiner_for([]), original))
    assert result[0] == original and result[1] is False
    assert result[2].startswith("protect.json inválido")


def test_valid_protection_restores_actual_pixels(tmp_path: Path) -> None:
    folder = tmp_path / "cover_inbox" / "video"
    folder.mkdir(parents=True)
    (folder / "protect.json").write_text(
        json.dumps({"boxes": [[0.0, 0.0, 0.5, 1.0]]}), encoding="utf-8"
    )
    boxes = inbox_protect(tmp_path, "video")
    assert boxes == [[0.0, 0.0, 0.5, 1.0]]
    original, candidate = _png((255, 0, 0)), _png((0, 0, 255))
    result = restore_regions(original, candidate, boxes, feather=0)
    with Image.open(io.BytesIO(result)) as restored:
        assert restored.getpixel((12, 48)) == (255, 0, 0)
        assert restored.getpixel((80, 48)) == (0, 0, 255)
    with Image.open(io.BytesIO(original)) as retained:
        assert retained.getpixel((80, 48)) == (255, 0, 0)
