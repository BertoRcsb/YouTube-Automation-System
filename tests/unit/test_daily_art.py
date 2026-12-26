import asyncio
import io

from PIL import Image

from src.application.ports.providers import GeneratedImage
from src.application.services.daily_art import AXES, generate_daily_art, novelty_ok, pick_variation
from src.infrastructure.imaging.metrics import dhash


def _png(color, noise=False):
    image = Image.new("RGB", (1280, 720), color)
    if noise:
        for x in range(0, 1280, 40):
            for y in range(0, 720, 40):
                image.putpixel((x, y), (255 - x % 255, y % 255, (x * y) % 255))
        from PIL import ImageDraw

        d = ImageDraw.Draw(image)
        d.ellipse((100, 100, 700, 600), fill=(250, 10, 10))
        d.rectangle((800, 50, 1200, 300), fill=(10, 10, 250))
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


class Provider:
    name = "fake"

    def __init__(self, outputs, available=True):
        self.outputs, self.available, self.calls = list(outputs), available, 0

    async def is_available(self):
        return self.available

    async def generate(self, prompt, **kw):
        self.calls += 1
        item = self.outputs.pop(0)
        if isinstance(item, Exception):
            raise item
        return [
            GeneratedImage(
                image_bytes=item,
                mime="image/png",
                provider="fake",
                model="fake",
                prompt=prompt,
                negative_prompt=None,
                width=1280,
                height=720,
                cost_usd_estimate=None,
            )
        ]


def _run(provider, tmp_path, recent=()):
    return asyncio.run(
        generate_daily_art(
            prompt="PROMPT",
            references=[b"r"],
            providers=[provider],
            recent_hashes=recent,
            out_path=tmp_path / "art.jpg",
            headline="Guerra urbana",
            game_label="ARMA REFORGER PS5",
            live=True,
        )
    )


def test_variation_is_deterministic_varies_by_day_and_avoids_recent():
    a = pick_variation("2026-12-01", [])
    assert a == pick_variation("2026-12-01", [])
    assert a != pick_variation("2026-12-02", [])
    assert pick_variation("2026-12-01", [a]) != a
    assert all(a[k] in AXES[k] for k in AXES)


def test_generates_composes_and_attests(tmp_path):
    result = _run(Provider([_png((10, 20, 30), noise=True)]), tmp_path)
    assert result["status"] == "GENERATED"
    data = (tmp_path / "art.jpg").read_bytes()
    assert len(data) <= 2_000_000
    assert Image.open(tmp_path / "art.jpg").size == (1280, 720)
    assert result["attestation"]["sha256"] == result["sha256"]
    assert result["attestation"]["official_logos_verified"] is False


def test_quota_error_falls_back_to_prompt_without_retrying(tmp_path):
    provider = Provider([RuntimeError("429 RESOURCE_EXHAUSTED")])
    result = _run(provider, tmp_path)
    assert result["status"] == "FALLBACK_PROMPT" and result["prompt"] == "PROMPT"
    assert provider.calls == 1 and "RESOURCE_EXHAUSTED" in result["reasons"][0]


def test_too_similar_to_recent_cover_is_rejected_up_to_three_attempts(tmp_path):
    same = _png((10, 20, 30), noise=True)
    recent = [dhash(Image.open(io.BytesIO(same)))]
    provider = Provider([same, same, same, same])
    result = _run(provider, tmp_path, recent)
    assert result["status"] == "FALLBACK_PROMPT" and provider.calls == 3
    assert not novelty_ok(Image.open(io.BytesIO(same)), recent)


def test_unavailable_provider_falls_back(tmp_path):
    result = _run(Provider([], available=False), tmp_path)
    assert result["status"] == "FALLBACK_PROMPT" and "indisponível" in result["reasons"][0]


def test_crop_to_canvas_sizes():
    from src.application.services.daily_art import crop_to_canvas

    for size in ((1600, 900), (1000, 1000), (2000, 900)):
        assert crop_to_canvas(Image.new("RGB", size, (1, 2, 3))).size == (1280, 720)


def test_epic_generation_marks_text_by_ai(tmp_path):
    from src.application.services.daily_art import crop_to_canvas

    result = asyncio.run(
        generate_daily_art(
            prompt="P",
            references=[],
            providers=[Provider([_png((200, 30, 30), noise=True)])],
            recent_hashes=[],
            out_path=tmp_path / "art.jpg",
            headline="X",
            game_label="",
            live=True,
            compose=crop_to_canvas,
            text_by_ai=True,
        )
    )
    assert result["status"] == "GENERATED"
    assert result["attestation"]["official_logos_verified"] is False
    assert result["attestation"]["text_by_ai"] is True
    assert Image.open(result["path"]).size == (1280, 720)


# --- refino pelo GPT/Codex (spec 017) ---------------------------------------------


class _Outcome:
    def __init__(self, image_bytes, refined, reason=None):
        self.image_bytes, self.refined, self.reason, self.metrics = (
            image_bytes,
            refined,
            reason,
            {"hash_bits": 3},
        )


def _run_refined(provider, tmp_path, refine):
    return asyncio.run(
        generate_daily_art(
            prompt="PROMPT",
            references=[],
            providers=[provider],
            recent_hashes=(),
            out_path=tmp_path / "art.jpg",
            headline="Guerra urbana",
            game_label="",
            live=True,
            refine=refine,
        )
    )


def test_accepted_refinement_replaces_the_image_and_marks_the_provider(tmp_path):
    seen = []

    async def refine(image):
        seen.append(image)
        return _Outcome(_png((20, 200, 20), noise=True), True)

    result = _run_refined(Provider([_png((200, 20, 20), noise=True)]), tmp_path, refine)

    assert result["status"] == "GENERATED"
    assert result["provider"] == "fake+codex" and result["refined"] is True
    assert seen  # the generated image was sent to the refiner


def test_discarded_refinement_keeps_the_original(tmp_path):
    async def refine(image):
        return _Outcome(image, False, "estrutura mudou: hash_bits=90")

    result = _run_refined(Provider([_png((200, 20, 20), noise=True)]), tmp_path, refine)

    assert result["provider"] == "fake" and result["refined"] is False
    assert "estrutura mudou" in result["refine_reason"]


def test_refiner_failure_never_costs_the_image(tmp_path):
    async def refine(image):
        raise RuntimeError("CodexQuotaError: cota")

    result = _run_refined(Provider([_png((200, 20, 20), noise=True)]), tmp_path, refine)

    assert result["status"] == "GENERATED" and result["refined"] is False


def test_codex_images_are_not_refined_again(tmp_path):
    calls = []

    async def refine(image):
        calls.append(1)
        return _Outcome(image, True)

    provider = Provider([_png((200, 20, 20), noise=True)])
    provider.name = "codex"

    result = _run_refined(provider, tmp_path, refine)

    assert calls == [] and result["provider"] == "codex" and "refined" not in result
