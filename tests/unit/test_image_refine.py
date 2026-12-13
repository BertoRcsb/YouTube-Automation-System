from __future__ import annotations

import asyncio
import io

import numpy as np
from PIL import Image, ImageDraw

from src.application.ports.providers import GeneratedImage
from src.application.services.image_refine import (
    MAX_ASPECT_DELTA,
    MAX_HASH_BITS,
    MAX_LUMA_MAD,
    REFINE_INSTRUCTIONS,
    build_refine_prompt,
    refine_image,
    structure_change,
    structure_ok,
)


class CodexQuotaError(Exception):
    pass


def _png(img: Image.Image) -> bytes:
    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    return buffer.getvalue()


def _scene(width: int = 640, height: int = 360) -> Image.Image:
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        draw.line((0, y, width, y), fill=(20, int(60 + 120 * y / height), 90))
    draw.rectangle((120, 90, 320, 280), fill=(200, 60, 40))
    draw.ellipse((380, 60, 560, 240), fill=(230, 220, 180))
    return img


def _noise(img: Image.Image, sigma: float, seed: int = 0) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.asarray(img).astype(np.float32) + rng.normal(0, sigma, (img.height, img.width, 3))
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def _different(width: int = 640, height: int = 360) -> Image.Image:
    rng = np.random.default_rng(42)
    arr = rng.integers(0, 256, (height, width, 3), dtype=np.uint8)
    return Image.fromarray(arr, "RGB")


class FakeRefiner:
    name = "codex"

    def __init__(self, result=None, error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls: list[dict] = []

    async def generate(
        self,
        prompt,
        *,
        negative_prompt=None,
        aspect_ratio="16:9",
        reference_images=None,
        seed=None,
        n=1,
    ):
        self.calls.append(
            {
                "prompt": prompt,
                "aspect_ratio": aspect_ratio,
                "reference_images": reference_images,
                "n": n,
            }
        )
        if self.error is not None:
            raise self.error
        return self.result if self.result is not None else []


def _generated(data: bytes) -> GeneratedImage:
    return GeneratedImage(
        image_bytes=data,
        mime="image/png",
        provider="codex",
        model="test",
        prompt="",
        negative_prompt=None,
        width=640,
        height=360,
        cost_usd_estimate=None,
    )


def _run(coro):
    return asyncio.run(coro)


def test_light_refinement_is_accepted():
    original = _png(_scene())
    candidate = _png(_noise(_scene(), sigma=3.0))
    refiner = FakeRefiner(result=[_generated(candidate)])

    result = _run(refine_image(original, refiner=refiner))

    assert result.refined is True
    assert result.reason is None
    assert result.image_bytes == candidate
    assert result.metrics["hash_bits"] <= MAX_HASH_BITS
    assert result.metrics["luma_mad"] <= MAX_LUMA_MAD


def test_totally_different_image_is_discarded_as_structure_change():
    original = _png(_scene())
    candidate = _png(_different())
    refiner = FakeRefiner(result=[_generated(candidate)])

    result = _run(refine_image(original, refiner=refiner))

    assert result.refined is False
    assert result.image_bytes == original
    assert result.reason is not None and result.reason.startswith("estrutura mudou")


def test_aspect_ratio_change_is_discarded():
    base = _scene(1600, 900)
    original = _png(base)
    # Same content stretched to 4:3: structure survives the resize back, the aspect does not.
    stretched = _png(base.resize((1200, 900)))
    refiner = FakeRefiner(result=[_generated(stretched)])

    result = _run(refine_image(original, refiner=refiner))

    assert result.refined is False
    assert result.image_bytes == original
    assert result.reason is not None and "proporção" in result.reason
    assert result.metrics["aspect_delta"] > MAX_ASPECT_DELTA


def test_quota_error_is_reported_by_class_name_and_never_raised():
    original = _png(_scene())
    refiner = FakeRefiner(error=CodexQuotaError("limite de uso atingido"))

    result = _run(refine_image(original, refiner=refiner))

    assert result.refined is False
    assert result.image_bytes == original
    assert result.metrics == {}
    assert result.reason is not None and "CodexQuotaError" in result.reason


def test_no_refiner_returns_original():
    original = _png(_scene())

    result = _run(refine_image(original, refiner=None))

    assert result.refined is False
    assert result.image_bytes == original
    assert result.reason == "sem refinador"
    assert result.metrics == {}


def test_refiner_returning_empty_list_returns_original():
    original = _png(_scene())
    refiner = FakeRefiner(result=[])

    result = _run(refine_image(original, refiner=refiner))

    assert result.refined is False
    assert result.image_bytes == original
    assert result.reason == "refinador sem imagem"


def test_refiner_receives_original_as_reference_image():
    original = _png(_scene())
    candidate = _png(_noise(_scene(), sigma=2.0))
    refiner = FakeRefiner(result=[_generated(candidate)])

    _run(
        refine_image(
            original, refiner=refiner, extra_instructions="ficha do NVG", aspect_ratio="16:9"
        )
    )

    assert len(refiner.calls) == 1
    call = refiner.calls[0]
    assert call["reference_images"] == [original]
    assert call["aspect_ratio"] == "16:9"
    assert call["n"] == 1
    assert call["prompt"].startswith(REFINE_INSTRUCTIONS)
    assert "ficha do NVG" in call["prompt"]


def test_build_refine_prompt_with_and_without_extra():
    assert build_refine_prompt() == REFINE_INSTRUCTIONS
    assert build_refine_prompt(None) == REFINE_INSTRUCTIONS
    assert build_refine_prompt("   ") == REFINE_INSTRUCTIONS
    with_extra = build_refine_prompt("Ficha: GPNVG-18")
    assert with_extra.startswith(REFINE_INSTRUCTIONS)
    assert with_extra.endswith("Ficha: GPNVG-18")


def test_structure_change_returns_three_numbers_and_identical_images_are_close():
    original = _png(_scene())

    metrics = structure_change(original, original)

    assert set(metrics) == {"hash_bits", "luma_mad", "aspect_delta"}
    assert metrics["hash_bits"] == 0
    assert metrics["luma_mad"] == 0.0
    assert metrics["aspect_delta"] == 0.0


def test_structure_ok_reports_the_limit_that_broke():
    ok, problem = structure_ok({"hash_bits": 0, "luma_mad": 0.0, "aspect_delta": 0.0})
    assert ok is True and problem is None

    ok, problem = structure_ok(
        {"hash_bits": MAX_HASH_BITS + 1, "luma_mad": 0.0, "aspect_delta": 0.0}
    )
    assert ok is False and str(MAX_HASH_BITS + 1) in problem

    ok, problem = structure_ok({"hash_bits": 0, "luma_mad": MAX_LUMA_MAD + 1, "aspect_delta": 0.0})
    assert ok is False and "luminância" in problem

    ok, problem = structure_ok(
        {"hash_bits": 0, "luma_mad": 0.0, "aspect_delta": MAX_ASPECT_DELTA + 0.01}
    )
    assert ok is False and "proporção" in problem


def test_protected_box_keeps_the_original_pixels_after_refinement():
    import io as _io

    from PIL import Image as _Image

    from src.application.services.image_refine import restore_regions

    def png(color):
        buf = _io.BytesIO()
        _Image.new("RGB", (200, 100), color).save(buf, "PNG")
        return buf.getvalue()

    out = _Image.open(
        _io.BytesIO(
            restore_regions(png((255, 0, 0)), png((0, 0, 255)), [[0.0, 0.0, 0.5, 1.0]], feather=0)
        )
    )

    assert out.getpixel((20, 50)) == (255, 0, 0)  # inside the locked box: original
    assert out.getpixel((180, 50)) == (0, 0, 255)  # outside: refined
