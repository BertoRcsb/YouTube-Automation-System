"""Fallback/ensemble composition helpers over the LLMProvider/VisionProvider ports."""

from __future__ import annotations

from typing import Any, Literal

import structlog

from src.application.ports.providers import LLMProvider
from src.application.ports.vision_provider import VisionProvider

logger = structlog.get_logger(__name__)


class FallbackLLM:
    """Try each LLMProvider in order; return the first successful result."""

    def __init__(self, providers: list[LLMProvider]):
        self.providers = providers

    async def generate(
        self, prompt: str, *, metadata: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if not self.providers:
            raise ValueError("no providers configured")

        last_exception: Exception | None = None
        for provider in self.providers:
            try:
                return await provider.generate(prompt, metadata=metadata)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "fallback_llm_provider_failed",
                    provider=getattr(provider, "name", repr(provider)),
                    error=str(exc),
                )
                last_exception = exc
        assert last_exception is not None
        raise last_exception


class EnsembleVisionJudge:
    """Query one or more VisionProviders and either return the first verdict or merge numeric fields."""

    def __init__(
        self, providers: list[VisionProvider], mode: Literal["first", "all", "min"] = "first"
    ):
        self.providers = providers
        self.mode = mode

    async def analyze_images(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int = 800
    ) -> dict[str, Any]:
        if self.mode == "all":
            return await self._analyze_all(images, prompt, max_tokens=max_tokens)
        if self.mode == "min":
            return await self._analyze_min(images, prompt, max_tokens=max_tokens)
        return await self._analyze_first(images, prompt, max_tokens=max_tokens)

    async def _analyze_first(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int
    ) -> dict[str, Any]:
        for provider in self.providers:
            try:
                verdict = await provider.analyze_images(images, prompt, max_tokens=max_tokens)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "ensemble_vision_provider_failed",
                    provider=getattr(provider, "name", repr(provider)),
                    error=str(exc),
                )
                continue
            if verdict:
                return verdict
        return {}

    async def _analyze_all(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int
    ) -> dict[str, Any]:
        verdicts: list[dict[str, Any]] = []
        for provider in self.providers:
            try:
                verdict = await provider.analyze_images(images, prompt, max_tokens=max_tokens)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "ensemble_vision_provider_failed",
                    provider=getattr(provider, "name", repr(provider)),
                    error=str(exc),
                )
                continue
            if verdict:
                verdicts.append(verdict)

        if not verdicts:
            return {}

        merged: dict[str, Any] = dict(verdicts[0])
        for key, first_value in verdicts[0].items():
            if isinstance(first_value, (int, float)) and not isinstance(first_value, bool):
                values = [
                    v[key]
                    for v in verdicts
                    if key in v
                    and isinstance(v[key], (int, float))
                    and not isinstance(v[key], bool)
                ]
                if len(values) == len(verdicts):
                    merged[key] = sum(values) / len(values)
        return merged

    async def _analyze_min(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int
    ) -> dict[str, Any]:
        """For each numeric field present in ALL verdicts, use the minimum value."""
        verdicts: list[dict[str, Any]] = []
        for provider in self.providers:
            try:
                verdict = await provider.analyze_images(images, prompt, max_tokens=max_tokens)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "ensemble_vision_provider_failed",
                    provider=getattr(provider, "name", repr(provider)),
                    error=str(exc),
                )
                continue
            if verdict:
                verdicts.append(verdict)

        if not verdicts:
            return {}

        merged: dict[str, Any] = dict(verdicts[0])
        for key, first_value in verdicts[0].items():
            if isinstance(first_value, (int, float)) and not isinstance(first_value, bool):
                values = [
                    v[key]
                    for v in verdicts
                    if key in v
                    and isinstance(v[key], (int, float))
                    and not isinstance(v[key], bool)
                ]
                if len(values) == len(verdicts):
                    merged[key] = min(values)
        return merged
