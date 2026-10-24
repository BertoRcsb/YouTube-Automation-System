"""Google Gemini implementations of the LLMProvider/VisionProvider/ImageGenerationProvider ports."""

from __future__ import annotations

import json
import os
from typing import Any

import structlog

from src.application.ports.providers import GeneratedImage
from src.application.ports.secret_provider import SecretProvider

logger = structlog.get_logger(__name__)

DEFAULT_TEXT_MODEL = "gemini-2.5-flash"
DEFAULT_VISION_MODEL = "gemini-2.5-flash"
# NOTE: this default image model name will need to be verified/updated against the
# live Gemini API by someone running `doctor --probe` once real credentials exist.
DEFAULT_IMAGE_MODEL = "gemini-2.5-flash-image"


class GeminiLLMProvider:
    """LLMProvider backed by Google Gemini."""

    name = "gemini"

    def __init__(self, secret_provider: SecretProvider, model: str | None = None):
        self.secret_provider = secret_provider
        self.model = model or os.getenv("GEMINI_TEXT_MODEL", DEFAULT_TEXT_MODEL)

    async def generate(self, prompt: str, *, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        from google import genai

        metadata = metadata or {}
        api_key = await self.secret_provider.get("gemini_api_key")
        client = genai.Client(api_key=api_key)

        full_prompt = prompt
        if metadata.get("system"):
            full_prompt = f"{metadata['system']}\n\n{prompt}"

        response = client.models.generate_content(model=self.model, contents=full_prompt)
        text = response.text or ""

        json_payload: dict[str, Any] | None = None
        if metadata.get("json_schema"):
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end != -1:
                json_payload = json.loads(text[start : end + 1])

        usage: dict[str, Any] = {}
        usage_meta = getattr(response, "usage_metadata", None)
        if usage_meta is not None:
            usage = {
                "input_tokens": getattr(usage_meta, "prompt_token_count", None),
                "output_tokens": getattr(usage_meta, "candidates_token_count", None),
            }

        return {
            "text": text,
            "json": json_payload,
            "provider": "gemini",
            "model": self.model,
            "usage": usage,
        }

    async def is_available(self) -> bool:
        try:
            has_secret = await self.secret_provider.exists("gemini_api_key")
        except Exception:
            return False
        if not has_secret:
            return False
        try:
            from google import genai  # noqa: F401
        except ImportError:
            return False
        return True


class GeminiVisionProvider:
    """VisionProvider backed by Google Gemini multimodal models."""

    name = "gemini"

    def __init__(self, secret_provider: SecretProvider, model: str | None = None):
        self.secret_provider = secret_provider
        self.model = model or os.getenv("GEMINI_VISION_MODEL", DEFAULT_VISION_MODEL)

    async def analyze_images(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int = 800
    ) -> dict[str, Any]:
        from google import genai
        from google.genai import types

        api_key = await self.secret_provider.get("gemini_api_key")
        client = genai.Client(api_key=api_key)

        parts: list[Any] = []
        for label, data in images:
            parts.append(label)
            parts.append(types.Part.from_bytes(data=data, mime_type="image/jpeg"))
        parts.append(prompt)

        response = client.models.generate_content(
            model=self.model,
            contents=parts,
            config=types.GenerateContentConfig(max_output_tokens=max_tokens),
        )
        text = response.text or ""
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            logger.info("gemini_vision_no_verdict", image_count=len(images))
            return {}
        return json.loads(text[start : end + 1])

    async def is_available(self) -> bool:
        try:
            has_secret = await self.secret_provider.exists("gemini_api_key")
        except Exception:
            return False
        if not has_secret:
            return False
        try:
            from google import genai  # noqa: F401
        except ImportError:
            return False
        return True


class GeminiImageProvider:
    """ImageGenerationProvider backed by Google Gemini image models."""

    name = "gemini"

    def __init__(self, secret_provider: SecretProvider, model: str | None = None):
        self.secret_provider = secret_provider
        self.model = model or os.getenv("GEMINI_IMAGE_MODEL", DEFAULT_IMAGE_MODEL)

    async def generate(
        self,
        prompt: str,
        *,
        negative_prompt: str | None = None,
        aspect_ratio: str = "16:9",
        reference_images: list[bytes] | None = None,
        seed: int | None = None,
        n: int = 1,
    ) -> list[GeneratedImage]:
        from google import genai
        from google.genai import types

        api_key = await self.secret_provider.get("gemini_api_key")
        client = genai.Client(api_key=api_key)

        parts: list[Any] = [prompt]
        if negative_prompt:
            parts.append(f"Avoid: {negative_prompt}")
        for ref in reference_images or []:
            parts.append(types.Part.from_bytes(data=ref, mime_type="image/png"))

        response = client.models.generate_content(
            model=self.model,
            contents=parts,
            config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
        )

        results: list[GeneratedImage] = []
        for candidate in response.candidates or []:
            for part in candidate.content.parts:
                inline = getattr(part, "inline_data", None)
                if inline is None:
                    continue
                results.append(
                    GeneratedImage(
                        image_bytes=inline.data,
                        mime="image/png",
                        provider="gemini",
                        model=self.model,
                        prompt=prompt,
                        negative_prompt=negative_prompt,
                        width=1280,
                        height=720,
                        cost_usd_estimate=self.estimate_cost_usd(1),
                        raw={},
                    )
                )
                if len(results) >= n:
                    return results
        return results

    async def edit(self, image: bytes, prompt: str, *, mask: bytes | None = None) -> GeneratedImage:
        """Edit via a generate() call with the source image as a style reference.

        Gemini's current API doesn't expose a dedicated inpainting/edit endpoint
        here, so this is a simple approximation: the source image is passed as a
        reference image alongside the edit prompt. Mask is currently ignored.
        """
        results = await self.generate(prompt, reference_images=[image], n=1)
        if not results:
            raise RuntimeError("gemini image edit produced no output")
        return results[0]

    def estimate_cost_usd(self, n: int = 1) -> float:
        return n * float(os.getenv("GEMINI_IMAGE_COST_USD", "0.134"))

    async def is_available(self) -> bool:
        try:
            has_secret = await self.secret_provider.exists("gemini_api_key")
        except Exception:
            return False
        if not has_secret:
            return False
        try:
            from google import genai  # noqa: F401
        except ImportError:
            return False
        return True
