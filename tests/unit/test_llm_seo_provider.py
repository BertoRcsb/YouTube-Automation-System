"""Tests for the optional LLMSeoProvider."""

from __future__ import annotations

import pytest

from src.infrastructure.ai.llm_seo_provider import LLMSeoProvider


class _FakeLLM:
    def __init__(self, response=None, raises=False):
        self.response = response
        self.raises = raises

    async def generate(self, prompt, *, metadata=None):
        if self.raises:
            raise RuntimeError("LLM exploded")
        return self.response


@pytest.mark.unit
class TestLLMSeoProvider:
    @pytest.mark.asyncio
    async def test_happy_path_with_json_key(self):
        llm = _FakeLLM(
            response={
                "json": {
                    "titles": ["Title A", "Title B"],
                    "description": "A description",
                    "tags": ["tag1", "tag2"],
                    "claims": [
                        {"text": "servidor brasileiro", "evidence": "mentioned in transcript"},
                        {"text": "unverified claim", "evidence": ""},
                    ],
                }
            }
        )
        provider = LLMSeoProvider(llm)

        result = await provider.generate_candidates(
            title_patterns=["Game: {hook}"],
            narrative="narrative text",
            keywords=["kw1"],
            game="Arma Reforger",
        )

        assert len(result) == 1
        candidate = result[0]
        assert candidate["titles"] == ["Title A", "Title B"]
        assert candidate["description"] == "A description"
        assert candidate["tags"] == ["tag1", "tag2"]
        assert candidate["claims"] == [
            {"text": "servidor brasileiro", "evidence": "mentioned in transcript"}
        ]

    @pytest.mark.asyncio
    async def test_llm_raises_returns_empty_list(self):
        llm = _FakeLLM(raises=True)
        provider = LLMSeoProvider(llm)

        result = await provider.generate_candidates(
            title_patterns=[], narrative="", keywords=[], game=None
        )

        assert result == []

    @pytest.mark.asyncio
    async def test_malformed_text_returns_empty_list(self):
        llm = _FakeLLM(response={"text": "not json at all"})
        provider = LLMSeoProvider(llm)

        result = await provider.generate_candidates(
            title_patterns=[], narrative="", keywords=[], game=None
        )

        assert result == []

    @pytest.mark.asyncio
    async def test_text_fallback_parses_embedded_json(self):
        llm = _FakeLLM(
            response={"text": 'prefix {"titles": ["T1"], "description": "d", "tags": []} suffix'}
        )
        provider = LLMSeoProvider(llm)

        result = await provider.generate_candidates(
            title_patterns=[], narrative="", keywords=[], game=None
        )

        assert len(result) == 1
        assert result[0]["titles"] == ["T1"]

    @pytest.mark.asyncio
    async def test_all_claims_missing_evidence_are_dropped(self):
        llm = _FakeLLM(
            response={
                "json": {
                    "titles": ["T1"],
                    "description": "d",
                    "tags": [],
                    "claims": [{"text": "x", "evidence": ""}],
                }
            }
        )
        provider = LLMSeoProvider(llm)

        result = await provider.generate_candidates(
            title_patterns=[], narrative="", keywords=[], game=None
        )

        assert "claims" not in result[0]
