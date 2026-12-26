"""Anthropic (Claude) implementation of the LLMProvider port."""

from __future__ import annotations

import json
import os
from typing import Any

import structlog

from src.application.ports.secret_provider import SecretProvider

logger = structlog.get_logger(__name__)

DEFAULT_TEXT_MODEL = "claude-sonnet-4-5"


class AnthropicLLMProvider:
    """LLMProvider backed by the Anthropic Messages API."""

    name = "anthropic"

    def __init__(self, secret_provider: SecretProvider, model: str | None = None):
        self.secret_provider = secret_provider
        self.model = model or os.getenv("ANTHROPIC_TEXT_MODEL", DEFAULT_TEXT_MODEL)

    async def generate(
        self, prompt: str, *, metadata: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        import anthropic

        metadata = metadata or {}
        api_key = await self.secret_provider.get("anthropic_api_key")
        client = anthropic.AsyncAnthropic(api_key=api_key)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": metadata.get("max_tokens", 1024),
            "messages": [{"role": "user", "content": prompt}],
        }
        if metadata.get("system"):
            kwargs["system"] = metadata["system"]
        if metadata.get("temperature") is not None:
            kwargs["temperature"] = metadata["temperature"]

        message = await client.messages.create(**kwargs)
        text = "".join(block.text for block in message.content if hasattr(block, "text"))

        json_payload: dict[str, Any] | None = None
        if metadata.get("json_schema"):
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end != -1:
                json_payload = json.loads(text[start : end + 1])

        usage: dict[str, Any] = {}
        if getattr(message, "usage", None) is not None:
            usage = {
                "input_tokens": getattr(message.usage, "input_tokens", None),
                "output_tokens": getattr(message.usage, "output_tokens", None),
            }

        return {
            "text": text,
            "json": json_payload,
            "provider": "anthropic",
            "model": self.model,
            "usage": usage,
        }

    async def is_available(self) -> bool:
        try:
            has_secret = await self.secret_provider.exists("anthropic_api_key")
        except Exception:
            return False
        if not has_secret:
            return False
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True
