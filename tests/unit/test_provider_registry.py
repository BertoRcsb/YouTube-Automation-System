"""Phase 1: AI provider registry tests.

All at the port boundary: no real network/SDK calls, fakes everywhere.
"""

from __future__ import annotations

import pytest

from src.application.ports.providers import GeneratedImage
from src.infrastructure.ai.anthropic_llm_provider import AnthropicLLMProvider
from src.infrastructure.ai.fallback import EnsembleVisionJudge, FallbackLLM
from src.infrastructure.ai.gemini_providers import GeminiImageProvider, GeminiLLMProvider
from src.infrastructure.ai.openai_providers import OpenAIImageProvider, OpenAILLMProvider
from src.infrastructure.ai.registry import ProviderRegistry


class _FakeSecretProvider:
    """SecretProvider fake controllable per-key."""

    def __init__(self, present_keys: set[str] | None = None):
        self.present_keys = present_keys or set()

    async def get(self, key: str) -> str:
        return "fake-value"

    async def set(self, key: str, value: str) -> None:
        self.present_keys.add(key)

    async def exists(self, key: str) -> bool:
        return key in self.present_keys


# ---------------------------------------------------------------------------
# ProviderRegistry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_secrets_no_env_everything_empty():
    registry = ProviderRegistry(_FakeSecretProvider(), env={})
    assert await registry.text_providers() == []
    assert await registry.vision_providers() == []
    assert await registry.image_providers() == []
    assert await registry.primary_text() is None
    assert await registry.judge() is None


@pytest.mark.asyncio
async def test_single_text_provider_selected_when_secret_present():
    secrets = _FakeSecretProvider({"anthropic_api_key"})
    registry = ProviderRegistry(secrets, env={"AI_TEXT_PROVIDERS": "anthropic"})
    providers = await registry.text_providers()
    assert len(providers) == 1
    assert isinstance(providers[0], AnthropicLLMProvider)


@pytest.mark.asyncio
async def test_text_provider_order_respected():
    secrets = _FakeSecretProvider({"anthropic_api_key", "openai_api_key"})
    registry = ProviderRegistry(secrets, env={"AI_TEXT_PROVIDERS": "openai,anthropic"})
    providers = await registry.text_providers()
    assert [type(p) for p in providers] == [OpenAILLMProvider, AnthropicLLMProvider]


@pytest.mark.asyncio
async def test_unknown_provider_names_silently_skipped():
    secrets = _FakeSecretProvider({"anthropic_api_key"})
    registry = ProviderRegistry(secrets, env={"AI_TEXT_PROVIDERS": "anthropic,bogus,another_fake"})
    providers = await registry.text_providers()
    assert len(providers) == 1
    assert isinstance(providers[0], AnthropicLLMProvider)


@pytest.mark.asyncio
async def test_image_providers_skip_vidiq_silently():
    secrets = _FakeSecretProvider({"gemini_api_key", "openai_api_key"})
    registry = ProviderRegistry(secrets, env={"THUMBNAIL_IMAGE_PROVIDERS": "gemini,vidiq,openai"})
    providers = await registry.image_providers()
    assert [type(p) for p in providers] == [GeminiImageProvider, OpenAIImageProvider]


# ---------------------------------------------------------------------------
# FallbackLLM
# ---------------------------------------------------------------------------


class _FakeLLMProvider:
    def __init__(self, result=None, exc=None):
        self.result = result
        self.exc = exc

    async def generate(self, prompt, *, metadata=None):
        if self.exc:
            raise self.exc
        return self.result


@pytest.mark.asyncio
async def test_fallback_llm_uses_second_when_first_raises():
    failing = _FakeLLMProvider(exc=RuntimeError("boom"))
    succeeding = _FakeLLMProvider(result={"text": "ok", "provider": "fake2"})
    fallback = FallbackLLM([failing, succeeding])
    result = await fallback.generate("hi")
    assert result == {"text": "ok", "provider": "fake2"}


@pytest.mark.asyncio
async def test_fallback_llm_raises_last_exception_when_all_fail():
    first = _FakeLLMProvider(exc=RuntimeError("first"))
    second = _FakeLLMProvider(exc=ValueError("second"))
    fallback = FallbackLLM([first, second])
    with pytest.raises(ValueError, match="second"):
        await fallback.generate("hi")


@pytest.mark.asyncio
async def test_fallback_llm_empty_list_raises_value_error():
    fallback = FallbackLLM([])
    with pytest.raises(ValueError):
        await fallback.generate("hi")


# ---------------------------------------------------------------------------
# EnsembleVisionJudge
# ---------------------------------------------------------------------------


class _FakeVisionProvider:
    def __init__(self, verdict):
        self.verdict = verdict

    async def analyze_images(self, images, prompt, *, max_tokens=800):
        return self.verdict


@pytest.mark.asyncio
async def test_ensemble_vision_judge_first_mode_falls_through_empty_verdict():
    empty = _FakeVisionProvider({})
    real = _FakeVisionProvider({"winner": "b"})
    judge = EnsembleVisionJudge([empty, real], mode="first")
    result = await judge.analyze_images([], "prompt")
    assert result == {"winner": "b"}


@pytest.mark.asyncio
async def test_ensemble_vision_judge_all_mode_averages_numeric_fields():
    a = _FakeVisionProvider({"score": 80, "note": "a"})
    b = _FakeVisionProvider({"score": 90, "note": "b"})
    judge = EnsembleVisionJudge([a, b], mode="all")
    result = await judge.analyze_images([], "prompt")
    assert result["score"] == 85
    assert result["note"] == "a"


# ---------------------------------------------------------------------------
# describe()
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_describe_shape():
    registry = ProviderRegistry(_FakeSecretProvider(), env={})
    entries = await registry.describe()
    assert entries
    for entry in entries:
        assert set(entry.keys()) == {"name", "kind", "enabled", "key_present", "sdk_importable", "model"}
        assert isinstance(entry["sdk_importable"], bool)
        assert isinstance(entry["enabled"], bool)
        assert isinstance(entry["key_present"], bool)


# ---------------------------------------------------------------------------
# GeneratedImage
# ---------------------------------------------------------------------------


def test_generated_image_defaults():
    image = GeneratedImage(
        image_bytes=b"abc",
        mime="image/png",
        provider="gemini",
        model="some-model",
        prompt="a prompt",
        negative_prompt=None,
        width=1280,
        height=720,
        cost_usd_estimate=0.1,
    )
    assert image.request_id is None
    assert image.raw == {}
