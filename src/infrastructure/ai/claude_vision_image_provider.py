"""Anthropic (Claude) implementation of the VisionProvider port.

Mirrors the previous inline logic from thumbnail_generator.choose_best and
ThumbnailResearchService._extract_patterns_with_vision: same model
(claude-sonnet-4-5), same secret key ("anthropic_api_key"), same JSON
extraction (first '{' .. last '}').
"""

from __future__ import annotations

import base64
import json
from typing import Any

import structlog

from src.application.ports.secret_provider import SecretProvider

logger = structlog.get_logger(__name__)

DEFAULT_VISION_MODEL = "claude-sonnet-4-5"


class ClaudeVisionImageProvider:
    """VisionProvider backed by the Anthropic Messages API."""

    def __init__(self, secret_provider: SecretProvider, model: str = DEFAULT_VISION_MODEL):
        self.secret_provider = secret_provider
        self.model = model

    async def analyze_images(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int = 800
    ) -> dict[str, Any]:
        import anthropic
        from anthropic.types import ContentBlockParam, UserMessageParam

        api_key = await self.secret_provider.get("anthropic_api_key")
        client = anthropic.Anthropic(api_key=api_key)
        content: list[ContentBlockParam] = []
        for label, data in images:
            content.append({"type": "text", "text": label})
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": base64.standard_b64encode(data).decode(),
                    },
                }
            )
        content.append({"type": "text", "text": prompt})
        user_message: UserMessageParam = {"role": "user", "content": content}
        message = client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            messages=[user_message],
        )
        text = "".join(block.text for block in message.content if hasattr(block, "text"))
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            raise ValueError("vision response contained no JSON object")
        result = json.loads(text[start : end + 1])
        if not isinstance(result, dict):
            raise ValueError("vision response contained no JSON object")
        return result


class LocalVisionProvider:
    """Deterministic no-network fallback (AI_PROVIDER=local).

    Returns {} ("no verdict") so callers use their local heuristics
    (metric-based thumbnail winner, SYNTHESIZED_LOCAL brief), mirroring how
    LocalVisualAiProvider provides a no-LLM analysis path.
    """

    async def analyze_images(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int = 800
    ) -> dict[str, Any]:
        logger.info("local_vision_provider_no_verdict", image_count=len(images))
        return {}
