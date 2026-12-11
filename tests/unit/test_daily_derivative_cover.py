import hashlib
import json
from pathlib import Path

from PIL import Image

from src.application.services.daily_derivative_cover import SHORT_COVER_SIZE, make_derivative_cover


def _session(tmp_path: Path):
    art = tmp_path / "art.png"
    Image.new("RGB", (1376, 768), "#223344").save(art)
    digest = hashlib.sha256(art.read_bytes()).hexdigest()
    (tmp_path / "remote_attestations.json").write_text(
        json.dumps({"LIVE1234567": {"thumbnail_sha256": digest}}), encoding="utf-8"
    )
    return {"live_id": "LIVE1234567", "art": {"live": {"path": str(art), "sha256": digest}}}


def test_short_cover_is_a_vertical_slice_and_long_formats_stay_landscape(tmp_path):
    state = _session(tmp_path)
    short = make_derivative_cover(tmp_path, state, "shorts")
    assert short["valid"] and short["path"].endswith("LIVE1234567-SHORT.jpg")
    with Image.open(short["path"]) as image:
        assert image.size == SHORT_COVER_SIZE and image.height > image.width
    cut = make_derivative_cover(tmp_path, state, "cuts")
    with Image.open(cut["path"]) as image:
        assert image.size == (1376, 768)
