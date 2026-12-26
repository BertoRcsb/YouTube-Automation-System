"""Spec 002 RF-08 (CA-06): composition follows the references' layout gabarito."""

from PIL import Image

from src.application.services import daily_art


def _white_share(image, box):
    crop = image.crop(box)
    pixels = list(crop.getdata())
    return sum(1 for p in pixels if min(p) >= 235) / len(pixels)


def test_text_lands_inside_each_gabarito_box_and_not_on_the_subject_side():
    art = Image.new("RGB", (1672, 941), (90, 90, 90))
    out = daily_art.compose_final(
        art,
        headline="Guerra urbana em",
        focus="Manhattan",
        game_label="PS5 | Arma Reforger",
        live=True,
    )
    assert out.size == (1280, 720)
    boxes = daily_art.layout_boxes()
    for name in ("headline_small", "headline_big", "live_badge", "footer"):
        assert _white_share(out, boxes[name]) > 0.03, name
    assert _white_share(out, (800, 0, 1280, 720)) == 0  # right third stays for the subject


def test_official_logos_are_hash_bound_and_flagged(tmp_path):
    layout = daily_art.load_layout()
    layout["logo_files"] = {
        "ps5": str(tmp_path / "ps5.png"),
        "arma_reforger": str(tmp_path / "arma.png"),
    }
    assert daily_art.logo_assets(layout) is None  # missing files: not verified
    for name in ("ps5", "arma"):
        Image.new("RGBA", (300, 80), (255, 255, 255, 255)).save(tmp_path / f"{name}.png")
    assets = daily_art.logo_assets(layout)
    assert set(assets) == {"ps5", "arma_reforger"} and all(
        len(v["sha256"]) == 64 for v in assets.values()
    )
    out = daily_art.compose_final(
        Image.new("RGB", (1280, 720), (90, 90, 90)),
        headline="Ao vivo",
        game_label="x",
        live=False,
        layout=layout,
    )
    row = layout["logos"]
    top = int(row["y"] * 720) + 5
    assert out.getpixel((int(row["x"] * 1280) + 10, top)) == (255, 255, 255)
