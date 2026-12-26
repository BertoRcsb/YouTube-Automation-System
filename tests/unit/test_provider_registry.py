"""Phase 1: AI provider registry tests.

All at the port boundary: no real network/SDK calls, fakes everywhere.
"""

from __future__ import annotations

import pytest

from src.application.ports.providers import GeneratedImage
from src.infrastructure.ai.anthropic_llm_provider import AnthropicLLMProvider
from src.infrastructure.ai.cli_text_providers import ClaudeCliTextProvider, CodexCliTextProvider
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
async def test_no_secrets_no_env_everything_empty(monkeypatch):
    # Hermetic: the Codex CLI login is machine state, not a secret (spec 017).
    async def _codex_unavailable(self) -> bool:
        return False

    monkeypatch.setattr(
        "src.infrastructure.ai.codex_cli_image_provider.CodexCliImageProvider.is_available",
        _codex_unavailable,
    )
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
        assert set(entry.keys()) == {
            "name",
            "kind",
            "enabled",
            "key_present",
            "sdk_importable",
            "model",
        }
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


# ---------------------------------------------------------------------------
# Spec 017: "codex" image provider (Codex CLI login, no API key)
# ---------------------------------------------------------------------------


def _codex_available(monkeypatch, available: bool) -> None:
    from src.infrastructure.ai.codex_cli_image_provider import CodexCliImageProvider

    async def fake_is_available(self) -> bool:
        return available

    monkeypatch.setattr(CodexCliImageProvider, "is_available", fake_is_available)


@pytest.mark.asyncio
async def test_codex_image_provider_selected_without_secret(monkeypatch):
    from src.infrastructure.ai.codex_cli_image_provider import CodexCliImageProvider

    _codex_available(monkeypatch, True)
    registry = ProviderRegistry(_FakeSecretProvider(), env={"THUMBNAIL_IMAGE_PROVIDERS": "codex"})
    providers = await registry.image_providers()
    assert len(providers) == 1
    assert isinstance(providers[0], CodexCliImageProvider)
    assert providers[0].name == "codex"


@pytest.mark.asyncio
async def test_codex_image_provider_skipped_when_unavailable(monkeypatch):
    _codex_available(monkeypatch, False)
    registry = ProviderRegistry(_FakeSecretProvider(), env={"THUMBNAIL_IMAGE_PROVIDERS": "codex"})
    assert await registry.image_providers() == []


@pytest.mark.asyncio
async def test_codex_listed_before_gemini_when_available(monkeypatch):
    from src.infrastructure.ai.codex_cli_image_provider import CodexCliImageProvider

    _codex_available(monkeypatch, True)
    secrets = _FakeSecretProvider({"gemini_api_key"})
    registry = ProviderRegistry(secrets, env={"THUMBNAIL_IMAGE_PROVIDERS": "codex,gemini"})
    providers = await registry.image_providers()
    assert [type(p) for p in providers] == [CodexCliImageProvider, GeminiImageProvider]
    assert providers[0].name == "codex"


@pytest.mark.asyncio
async def test_default_image_order_starts_with_codex_when_available(monkeypatch):
    # Spec 018 (T22): padrão de imagem = codex, gemini (sem OpenAI).
    from src.infrastructure.ai.codex_cli_image_provider import CodexCliImageProvider

    _codex_available(monkeypatch, True)
    secrets = _FakeSecretProvider({"gemini_api_key", "openai_api_key"})
    registry = ProviderRegistry(secrets, env={})
    providers = await registry.image_providers()
    assert [type(p) for p in providers] == [
        CodexCliImageProvider,
        GeminiImageProvider,
    ]


@pytest.mark.asyncio
async def test_default_image_chain_leaves_out_openai(monkeypatch):
    _codex_available(monkeypatch, False)
    registry = ProviderRegistry(_FakeSecretProvider({"openai_api_key"}), env={})
    assert await registry.image_providers() == []


def test_key_looks_complete_per_provider_format():
    from src.infrastructure.ai.registry import key_looks_complete

    assert key_looks_complete("anthropic_api_key", "sk-ant-" + "a" * 73)
    assert not key_looks_complete("anthropic_api_key", "sk-ant-" + "a" * 60)
    assert not key_looks_complete("anthropic_api_key", "xx-" + "a" * 90)
    assert key_looks_complete("openai_api_key", "sk-" + "b" * 40)
    assert not key_looks_complete("openai_api_key", "sk-" + "b" * 20)
    assert key_looks_complete("gemini_api_key", "A" * 35)
    assert not key_looks_complete("gemini_api_key", "A" * 34)
    # nome sem regra passa sempre
    assert key_looks_complete("YT_CLIENT_ID", "x")


@pytest.mark.asyncio
async def test_describe_includes_codex_image_row(monkeypatch):
    _codex_available(monkeypatch, True)
    registry = ProviderRegistry(_FakeSecretProvider(), env={})
    entries = await registry.describe()
    codex_rows = [e for e in entries if e["name"] == "codex"]
    assert len(codex_rows) == 1
    assert codex_rows[0]["kind"] == "image"
    assert codex_rows[0]["enabled"] is True


@pytest.mark.asyncio
async def test_refiner_is_codex_when_available_and_can_be_disabled(monkeypatch):
    async def available(self) -> bool:
        return True

    monkeypatch.setattr(
        "src.infrastructure.ai.codex_cli_image_provider.CodexCliImageProvider.is_available",
        available,
    )
    on = await ProviderRegistry(_FakeSecretProvider(), env={}).refiner()
    off = await ProviderRegistry(_FakeSecretProvider(), env={"THUMBNAIL_REFINER": ""}).refiner()

    assert on is not None and on.name == "codex"
    assert off is None


# ---------------------------------------------------------------------------
# CLI text providers (claude-cli / codex-cli): no key, present only when available
# ---------------------------------------------------------------------------


def _patch_cli_available(monkeypatch, value: bool) -> None:
    async def _available(self) -> bool:
        return value

    for cls in (ClaudeCliTextProvider, CodexCliTextProvider):
        monkeypatch.setattr(cls, "is_available", _available)


@pytest.mark.asyncio
async def test_claude_cli_enters_without_key_when_available(monkeypatch):
    _patch_cli_available(monkeypatch, True)
    registry = ProviderRegistry(_FakeSecretProvider(), env={"AI_TEXT_PROVIDERS": "claude-cli"})
    providers = await registry.text_providers()
    assert [type(p) for p in providers] == [ClaudeCliTextProvider]


@pytest.mark.asyncio
async def test_codex_cli_enters_without_key_when_available(monkeypatch):
    _patch_cli_available(monkeypatch, True)
    registry = ProviderRegistry(_FakeSecretProvider(), env={"AI_TEXT_PROVIDERS": "codex-cli"})
    providers = await registry.text_providers()
    assert [type(p) for p in providers] == [CodexCliTextProvider]


@pytest.mark.asyncio
async def test_cli_text_provider_out_of_service_is_not_listed(monkeypatch):
    _patch_cli_available(monkeypatch, False)
    registry = ProviderRegistry(
        _FakeSecretProvider({"anthropic_api_key"}),
        env={"AI_TEXT_PROVIDERS": "claude-cli,codex-cli,anthropic"},
    )
    providers = await registry.text_providers()
    assert [type(p) for p in providers] == [AnthropicLLMProvider]


@pytest.mark.asyncio
async def test_default_text_order_puts_cli_providers_first(monkeypatch):
    # Spec 018 (T22): padrão = claude-cli, codex-cli, gemini (sem OpenAI nem Anthropic de API).
    _patch_cli_available(monkeypatch, True)
    registry = ProviderRegistry(
        _FakeSecretProvider({"gemini_api_key", "openai_api_key", "anthropic_api_key"}), env={}
    )
    providers = await registry.text_providers()
    assert [type(p) for p in providers] == [
        ClaudeCliTextProvider,
        CodexCliTextProvider,
        GeminiLLMProvider,
    ]


@pytest.mark.asyncio
async def test_default_text_chain_leaves_out_openai_even_with_key(monkeypatch):
    _patch_cli_available(monkeypatch, False)
    registry = ProviderRegistry(_FakeSecretProvider({"openai_api_key"}), env={})
    assert await registry.text_providers() == []


@pytest.mark.asyncio
async def test_openai_text_still_works_when_listed_on_purpose(monkeypatch):
    _patch_cli_available(monkeypatch, False)
    registry = ProviderRegistry(
        _FakeSecretProvider({"openai_api_key"}), env={"AI_TEXT_PROVIDERS": "openai"}
    )
    providers = await registry.text_providers()
    assert [type(p) for p in providers] == [OpenAILLMProvider]


@pytest.mark.asyncio
async def test_describe_lists_cli_text_providers(monkeypatch):
    _patch_cli_available(monkeypatch, False)
    registry = ProviderRegistry(_FakeSecretProvider(), env={})
    rows = {(r["name"], r["kind"]): r for r in await registry.describe()}
    assert rows[("claude-cli", "text")]["enabled"] is False
    assert rows[("codex-cli", "text")]["enabled"] is False
    _patch_cli_available(monkeypatch, True)
    rows = {(r["name"], r["kind"]): r for r in await registry.describe()}
    assert rows[("claude-cli", "text")]["enabled"] is True
    assert rows[("codex-cli", "text")]["enabled"] is True
