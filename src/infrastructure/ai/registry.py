"""Composition root for the AI provider registry (text/vision/image).

Later integration steps will wire src.infrastructure.ai.provider_factory to
delegate to ProviderRegistry; this module intentionally has no dependency on
provider_factory to avoid coupling before that step happens.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

import structlog

from src.application.ports.providers import ImageGenerationProvider, LLMProvider
from src.application.ports.secret_provider import SecretProvider
from src.application.ports.vision_provider import VisionProvider
from src.infrastructure.ai.anthropic_llm_provider import AnthropicLLMProvider
from src.infrastructure.ai.cli_text_providers import ClaudeCliTextProvider, CodexCliTextProvider
from src.infrastructure.ai.fallback import EnsembleVisionJudge, FallbackLLM
from src.infrastructure.ai.gemini_providers import (
    GeminiImageProvider,
    GeminiLLMProvider,
    GeminiVisionProvider,
)
from src.infrastructure.ai.openai_providers import (
    OpenAIImageProvider,
    OpenAILLMProvider,
    OpenAIVisionProvider,
)

logger = structlog.get_logger(__name__)

SECRET_KEY_BY_PROVIDER = {
    "anthropic": "anthropic_api_key",
    "gemini": "gemini_api_key",
    "openai": "openai_api_key",
}

_TEXT_PROVIDER_CLASSES: dict[str, type] = {
    "claude-cli": ClaudeCliTextProvider,
    "codex-cli": CodexCliTextProvider,
    "anthropic": AnthropicLLMProvider,
    "gemini": GeminiLLMProvider,
    "openai": OpenAILLMProvider,
}

# Text providers that authenticate through a local CLI login (no SecretProvider key).
_KEYLESS_TEXT_PROVIDERS = frozenset({"claude-cli", "codex-cli"})
_CLI_BIN_ENV = {"claude-cli": "CLAUDE_CLI_BIN", "codex-cli": "CODEX_CLI_BIN"}
_CLI_TEXT_MODEL_ENV = {"claude-cli": "CLAUDE_CLI_TEXT_MODEL", "codex-cli": "CODEX_TEXT_MODEL"}

_VISION_PROVIDER_CLASSES: dict[str, type] = {
    "gemini": GeminiVisionProvider,
    "openai": OpenAIVisionProvider,
    # "anthropic" is resolved lazily in vision_providers() to avoid import cost
}

_IMAGE_PROVIDER_CLASSES: dict[str, type] = {
    "gemini": GeminiImageProvider,
    "openai": OpenAIImageProvider,
}


# Spec 018 (T22): sem OpenAI na cadeia padrão; "openai" continua válido quando listado de propósito.
DEFAULT_TEXT_PROVIDERS = "claude-cli,codex-cli,gemini"
DEFAULT_VISION_PROVIDERS = "anthropic,gemini,openai"
# vidIQ is handled out-of-band by ThumbnailStudio._maybe_build_vidiq_tools()
# and does not participate in the registry composition
# Spec 017: "codex" (Codex CLI, ChatGPT login, no API key) goes first.
DEFAULT_IMAGE_PROVIDERS = "codex,gemini"

# Formato mínimo de cada chave (spec 018, T22): prefixo esperado e tamanho mínimo.
# Chave mais curta que isso costuma ter sido colada cortada.
SECRET_KEY_FORMAT: dict[str, tuple[str, int]] = {
    "anthropic_api_key": ("sk-ant-", 80),
    "openai_api_key": ("sk-", 40),
    "gemini_api_key": ("", 35),
}


def key_looks_complete(name: str, value: str) -> bool:
    """True se ``value`` tem prefixo e tamanho de uma chave completa para ``name``.

    Nomes fora de ``SECRET_KEY_FORMAT`` não têm regra e passam sempre.
    """
    if name not in SECRET_KEY_FORMAT:
        return True
    prefix, minimum = SECRET_KEY_FORMAT[name]
    return value.startswith(prefix) and len(value) >= minimum


# Providers that authenticate outside the SecretProvider (CLI login).
_KEYLESS_IMAGE_PROVIDERS = frozenset({"codex"})


def _parse_provider_names(raw: str) -> list[str]:
    seen: list[str] = []
    for name in raw.split(","):
        normalized = name.strip().lower()
        if normalized and normalized not in seen:
            seen.append(normalized)
    return seen


class ProviderRegistry:
    """Composition root selecting and constructing AI providers from env + secrets."""

    def __init__(self, secret_provider: SecretProvider, env: Mapping[str, str] | None = None):
        self.secret_provider = secret_provider
        self.env = env if env is not None else os.environ

    async def text_providers(self) -> list[LLMProvider]:
        names = _parse_provider_names(self.env.get("AI_TEXT_PROVIDERS", DEFAULT_TEXT_PROVIDERS))
        providers: list[LLMProvider] = []
        for name in names:
            cls = _TEXT_PROVIDER_CLASSES.get(name)
            if cls is None:
                logger.debug("provider_registry_unknown_text_provider", name=name)
                continue
            if name in _KEYLESS_TEXT_PROVIDERS:
                cli_provider = cls(
                    self.secret_provider, binary=self.env.get(_CLI_BIN_ENV[name]) or None
                )
                if await cli_provider.is_available():
                    providers.append(cli_provider)
                else:
                    logger.debug("provider_registry_cli_text_unavailable", name=name)
                continue
            secret_key = SECRET_KEY_BY_PROVIDER[name]
            if await self.secret_provider.exists(secret_key):
                providers.append(cls(self.secret_provider))
        return providers

    async def vision_providers(self) -> list[VisionProvider]:
        names = _parse_provider_names(self.env.get("AI_VISION_PROVIDERS", DEFAULT_VISION_PROVIDERS))
        providers: list[VisionProvider] = []
        for name in names:
            if name == "anthropic":
                from src.infrastructure.ai.claude_vision_image_provider import (
                    ClaudeVisionImageProvider,
                )

                cls: Any = ClaudeVisionImageProvider
            else:
                cls = _VISION_PROVIDER_CLASSES.get(name)
            if cls is None:
                logger.debug("provider_registry_unknown_vision_provider", name=name)
                continue
            secret_key = SECRET_KEY_BY_PROVIDER.get(name)
            if secret_key is None:
                continue
            if await self.secret_provider.exists(secret_key):
                providers.append(cls(self.secret_provider))
        return providers

    async def image_providers(self) -> list[ImageGenerationProvider]:
        names = _parse_provider_names(
            self.env.get("THUMBNAIL_IMAGE_PROVIDERS", DEFAULT_IMAGE_PROVIDERS)
        )
        providers: list[ImageGenerationProvider] = []
        for name in names:
            if name in _KEYLESS_IMAGE_PROVIDERS:
                from src.infrastructure.ai.codex_cli_image_provider import CodexCliImageProvider

                codex = CodexCliImageProvider(self.secret_provider)
                if await codex.is_available():
                    providers.append(codex)
                else:
                    logger.debug("provider_registry_codex_unavailable")
                continue
            cls = _IMAGE_PROVIDER_CLASSES.get(name)
            if cls is None:
                logger.debug("provider_registry_unknown_image_provider", name=name)
                continue
            secret_key = SECRET_KEY_BY_PROVIDER[name]
            if await self.secret_provider.exists(secret_key):
                providers.append(cls(self.secret_provider))
        return providers

    async def refiner(self) -> ImageGenerationProvider | None:
        """Detail-only image refiner (spec 017): ``THUMBNAIL_REFINER=codex`` (default) or empty to disable."""
        name = self.env.get("THUMBNAIL_REFINER", "codex").strip().lower()
        if name != "codex":
            return None
        from src.infrastructure.ai.codex_cli_image_provider import CodexCliImageProvider

        codex = CodexCliImageProvider(self.secret_provider)
        return codex if await codex.is_available() else None

    async def primary_text(self) -> LLMProvider | None:
        providers = await self.text_providers()
        if not providers:
            return None
        return FallbackLLM(providers)

    async def judge(self, mode: str | None = None) -> VisionProvider | None:
        providers = await self.vision_providers()
        if not providers:
            return None
        resolved_mode = mode or self.env.get("THUMBNAIL_JUDGE_MODE", "first")
        return EnsembleVisionJudge(providers, mode=resolved_mode)  # type: ignore[arg-type]

    async def describe(self) -> list[dict[str, Any]]:
        """Describe every known provider x kind for `doctor` diagnostics."""
        results: list[dict[str, Any]] = []

        text_names = set(
            _parse_provider_names(self.env.get("AI_TEXT_PROVIDERS", DEFAULT_TEXT_PROVIDERS))
        )
        vision_names = set(
            _parse_provider_names(self.env.get("AI_VISION_PROVIDERS", DEFAULT_VISION_PROVIDERS))
        )
        image_names = set(
            _parse_provider_names(
                self.env.get("THUMBNAIL_IMAGE_PROVIDERS", DEFAULT_IMAGE_PROVIDERS)
            )
        )

        for name, secret_key in SECRET_KEY_BY_PROVIDER.items():
            try:
                key_present = await self.secret_provider.exists(secret_key)
            except Exception:
                key_present = False

            for kind, enabled_names, model_env in (
                (
                    "text",
                    text_names,
                    {
                        "anthropic": "ANTHROPIC_TEXT_MODEL",
                        "gemini": "GEMINI_TEXT_MODEL",
                        "openai": "OPENAI_TEXT_MODEL",
                    },
                ),
                (
                    "vision",
                    vision_names,
                    {
                        "anthropic": None,
                        "gemini": "GEMINI_VISION_MODEL",
                        "openai": "OPENAI_VISION_MODEL",
                    },
                ),
                (
                    "image",
                    image_names,
                    {"gemini": "GEMINI_IMAGE_MODEL", "openai": "OPENAI_IMAGE_MODEL"},
                ),
            ):
                if kind == "image" and name == "anthropic":
                    continue

                sdk_importable = await self._sdk_importable(name)
                enabled = name in enabled_names and key_present and sdk_importable

                model_env_var = model_env.get(name)
                model = self.env.get(model_env_var) if model_env_var else None

                results.append(
                    {
                        "name": name,
                        "kind": kind,
                        "enabled": enabled,
                        "key_present": key_present,
                        "sdk_importable": sdk_importable,
                        "model": model,
                    }
                )

        for name, cls in (
            ("claude-cli", ClaudeCliTextProvider),
            ("codex-cli", CodexCliTextProvider),
        ):
            cli_provider = cls(
                self.secret_provider, binary=self.env.get(_CLI_BIN_ENV[name]) or None
            )
            cli_available = await cli_provider.is_available()
            results.append(
                {
                    "name": name,
                    "kind": "text",
                    "enabled": name in text_names and cli_available,
                    "key_present": cli_available,
                    "sdk_importable": cli_available,
                    "model": self.env.get(_CLI_TEXT_MODEL_ENV[name]),
                }
            )

        from src.infrastructure.ai.codex_cli_image_provider import CodexCliImageProvider

        codex_available = await CodexCliImageProvider(self.secret_provider).is_available()
        results.append(
            {
                "name": "codex",
                "kind": "image",
                "enabled": "codex" in image_names and codex_available,
                "key_present": codex_available,
                "sdk_importable": codex_available,
                "model": self.env.get("CODEX_IMAGE_MODEL"),
            }
        )
        return results

    @staticmethod
    async def _sdk_importable(name: str) -> bool:
        try:
            if name == "anthropic":
                import anthropic  # noqa: F401
            elif name == "gemini":
                from google import genai  # noqa: F401
            elif name == "openai":
                import openai  # noqa: F401
            else:
                return False
        except ImportError:
            return False
        return True
