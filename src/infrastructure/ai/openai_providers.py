"""OpenAI implementations of the LLMProvider/VisionProvider/ImageGenerationProvider ports."""

from __future__ import annotations

import base64
import io
import json
import os
from typing import Any

import structlog

from src.application.ports.providers import GeneratedImage
from src.application.ports.secret_provider import SecretProvider

logger = structlog.get_logger(__name__)

DEFAULT_TEXT_MODEL = "gpt-5.4-mini"
DEFAULT_VISION_MODEL = "gpt-5.4-mini"
DEFAULT_IMAGE_MODEL = "gpt-image-1"
DEFAULT_IMAGE_SIZE = "1536x1024"


class OpenAILLMProvider:
    """LLMProvider backed by the OpenAI Chat Completions API."""

    name = "openai"

    def __init__(self, secret_provider: SecretProvider, model: str | None = None):
        self.secret_provider = secret_provider
        self.model = model or os.getenv("OPENAI_TEXT_MODEL", DEFAULT_TEXT_MODEL)

    async def generate(
        self, prompt: str, *, metadata: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        import openai

        metadata = metadata or {}
        api_key = await self.secret_provider.get("openai_api_key")
        client = openai.AsyncOpenAI(api_key=api_key)

        messages: list[dict[str, Any]] = []
        if metadata.get("system"):
            messages.append({"role": "system", "content": metadata["system"]})
        messages.append({"role": "user", "content": prompt})

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
        }

        # Use max_completion_tokens for reasoning models, max_tokens for others
        max_token_value = metadata.get("max_tokens", 1024)
        if self.model.startswith(("o1", "o3", "gpt-5")):
            kwargs["max_completion_tokens"] = max_token_value
        else:
            kwargs["max_tokens"] = max_token_value

        if metadata.get("temperature") is not None:
            kwargs["temperature"] = metadata["temperature"]

        completion = await client.chat.completions.create(**kwargs)
        text = completion.choices[0].message.content or ""

        json_payload: dict[str, Any] | None = None
        if metadata.get("json_schema"):
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end != -1:
                json_payload = json.loads(text[start : end + 1])

        usage: dict[str, Any] = {}
        if getattr(completion, "usage", None) is not None:
            usage = {
                "input_tokens": getattr(completion.usage, "prompt_tokens", None),
                "output_tokens": getattr(completion.usage, "completion_tokens", None),
            }

        return {
            "text": text,
            "json": json_payload,
            "provider": "openai",
            "model": self.model,
            "usage": usage,
        }

    async def is_available(self) -> bool:
        try:
            has_secret = await self.secret_provider.exists("openai_api_key")
        except Exception:
            return False
        if not has_secret:
            return False
        try:
            import openai  # noqa: F401
        except ImportError:
            return False
        return True


class OpenAIVisionProvider:
    """VisionProvider backed by OpenAI multimodal chat models."""

    name = "openai"

    def __init__(self, secret_provider: SecretProvider, model: str | None = None):
        self.secret_provider = secret_provider
        self.model = model or os.getenv("OPENAI_VISION_MODEL", DEFAULT_VISION_MODEL)

    async def analyze_images(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int = 800
    ) -> dict[str, Any]:
        import openai

        api_key = await self.secret_provider.get("openai_api_key")
        client = openai.AsyncOpenAI(api_key=api_key)

        from openai.types.chat import ChatCompletionContentPartParam, ChatCompletionUserMessageParam

        content: list[ChatCompletionContentPartParam] = []
        for label, data in images:
            content.append({"type": "text", "text": label})
            b64 = base64.standard_b64encode(data).decode()
            content.append(
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}
            )
        content.append({"type": "text", "text": prompt})

        user_message: ChatCompletionUserMessageParam = {"role": "user", "content": content}
        completion = await client.chat.completions.create(
            model=self.model,
            messages=[user_message],
            max_tokens=max_tokens,
        )
        text = completion.choices[0].message.content or ""
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            logger.info("openai_vision_no_verdict", image_count=len(images))
            return {}
        result = json.loads(text[start : end + 1])
        if not isinstance(result, dict):
            return {}
        return result

    async def is_available(self) -> bool:
        try:
            has_secret = await self.secret_provider.exists("openai_api_key")
        except Exception:
            return False
        if not has_secret:
            return False
        try:
            import openai  # noqa: F401
        except ImportError:
            return False
        return True


class OpenAIImageProvider:
    """ImageGenerationProvider backed by the OpenAI Images API."""

    name = "openai"

    def __init__(self, secret_provider: SecretProvider, model: str | None = None):
        self.secret_provider = secret_provider
        self.model = model or os.getenv("OPENAI_IMAGE_MODEL", DEFAULT_IMAGE_MODEL)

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
        import openai
        from PIL import Image

        api_key = await self.secret_provider.get("openai_api_key")
        client = openai.AsyncOpenAI(api_key=api_key)

        full_prompt = prompt
        if negative_prompt:
            full_prompt = f"{prompt}\nAvoid: {negative_prompt}"

        response = await client.images.generate(
            model=self.model,
            prompt=full_prompt,
            size=DEFAULT_IMAGE_SIZE,
            n=n,
        )

        results: list[GeneratedImage] = []
        if response.data is None:
            raise ValueError("OpenAI image response contained no image data")
        for item in response.data:
            encoded = item.b64_json
            if not isinstance(encoded, str) or not encoded:
                raise ValueError("OpenAI image response contained no base64 image")
            raw_bytes = base64.b64decode(encoded, validate=True)
            img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
            cropped = _center_crop_16_9(img)
            buf = io.BytesIO()
            cropped.save(buf, format="PNG")
            results.append(
                GeneratedImage(
                    image_bytes=buf.getvalue(),
                    mime="image/png",
                    provider="openai",
                    model=self.model,
                    prompt=prompt,
                    negative_prompt=negative_prompt,
                    width=cropped.width,
                    height=cropped.height,
                    cost_usd_estimate=self.estimate_cost_usd(1),
                    raw={},
                )
            )
        return results

    async def edit(self, image: bytes, prompt: str, *, mask: bytes | None = None) -> GeneratedImage:
        raise NotImplementedError(
            "OpenAI Images API does not expose image editing via the client library; "
            "consider using image generation with reference_images instead"
        )

    def estimate_cost_usd(self, n: int = 1) -> float:
        return n * float(os.getenv("OPENAI_IMAGE_COST_USD", "0.04"))

    async def is_available(self) -> bool:
        try:
            has_secret = await self.secret_provider.exists("openai_api_key")
        except Exception:
            return False
        if not has_secret:
            return False
        try:
            import openai  # noqa: F401
        except ImportError:
            return False
        return True


def _center_crop_16_9(img: Any) -> Any:
    width, height = img.size
    target_ratio = 16 / 9
    current_ratio = width / height
    if current_ratio > target_ratio:
        new_width = int(height * target_ratio)
        left = (width - new_width) // 2
        return img.crop((left, 0, left + new_width, height))
    if current_ratio < target_ratio:
        new_height = int(width / target_ratio)
        top = (height - new_height) // 2
        return img.crop((0, top, width, top + new_height))
    return img
