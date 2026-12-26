"""Optional LLM-backed title/description/tags generator. Currently only
exercised by tests (tests/unit/test_llm_seo_provider.py); not wired into any
production code path. The deterministic MetadataRecoverySeoProvider remains the
production-only default.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

_SYSTEM_PROMPT = (
    "You write YouTube titles/descriptions for a gaming channel. Respond ONLY "
    'with a JSON object: {"titles": [...], "description": str, "tags": [...], '
    '"claims": [{"text":str,"evidence":str}]}. Never invent statistics, view '
    "counts, or claims with no evidence from the given context."
)


class LLMSeoProvider:
    """Generates title/description/tag candidates via an LLMProvider, with
    evidenced claims only — any claim without evidence is dropped silently.
    """

    def __init__(self, llm: Any):
        self.llm = llm

    async def generate_candidates(
        self,
        *,
        title_patterns: list[str],
        narrative: str,
        keywords: list[str],
        game: str | None,
        n: int = 5,
    ) -> list[dict[str, Any]]:
        """Return up to `n` title candidates plus a description, tags, and
        evidenced claims. Returns [] on any failure (this is an optional
        enhancement — callers fall back to the deterministic path).
        """
        prompt = self._build_prompt(
            title_patterns=title_patterns, narrative=narrative, keywords=keywords, game=game, n=n
        )
        metadata = {
            "system": _SYSTEM_PROMPT,
            "json_schema": {
                "type": "object",
                "properties": {
                    "titles": {"type": "array", "items": {"type": "string"}},
                    "description": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "claims": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "text": {"type": "string"},
                                "evidence": {"type": "string"},
                            },
                        },
                    },
                },
            },
            "max_tokens": 800,
        }

        try:
            result = await self.llm.generate(prompt, metadata=metadata)
        except Exception as e:
            logger.error("llm_seo_provider_generate_failed", error=str(e))
            return []

        try:
            data = self._extract_json(result)
        except Exception as e:
            logger.error("llm_seo_provider_parse_failed", error=str(e))
            return []

        if not isinstance(data, dict):
            return []

        titles = data.get("titles") or []
        if not isinstance(titles, list):
            return []

        claims = [
            claim
            for claim in (data.get("claims") or [])
            if isinstance(claim, dict) and str(claim.get("evidence") or "").strip()
        ]

        candidate = {
            "titles": titles[:n],
            "description": data.get("description", ""),
            "tags": (data.get("tags") or [])[:15],
        }
        if claims:
            candidate["claims"] = claims

        return [candidate]

    def _build_prompt(
        self,
        *,
        title_patterns: list[str],
        narrative: str,
        keywords: list[str],
        game: str | None,
        n: int,
    ) -> str:
        patterns_text = "\n".join(f"- {p}" for p in title_patterns) or "(no examples given)"
        keywords_text = ", ".join(keywords) if keywords else "(none)"
        return (
            f"Game: {game or 'unknown'}\n"
            f"Narrative/context: {narrative}\n"
            f"Known keywords: {keywords_text}\n"
            f"Title style examples:\n{patterns_text}\n\n"
            f"Generate up to {n} title candidates following that style, a short description draft, "
            "up to 15 tags, and a claims list citing evidence from the narrative/keywords above for "
            "any factual claim made in the description."
        )

    @staticmethod
    def _extract_json(result: Any) -> dict[str, Any] | None:
        if isinstance(result, dict) and result.get("json") is not None:
            data = result["json"]
            return data if isinstance(data, dict) else None
        text = result.get("text", "") if isinstance(result, dict) else str(result)
        if not isinstance(text, str):
            return None
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end < start:
            return None
        data = json.loads(text[start : end + 1])
        return data if isinstance(data, dict) else None
