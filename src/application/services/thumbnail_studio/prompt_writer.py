from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from src.application.ports.providers import LLMProvider
    from src.application.services.thumbnail_studio.models import CandidateSpec

logger = structlog.get_logger(__name__)


class PromptWriter:
    def __init__(self, llm: LLMProvider | None = None):
        self.llm = llm

    async def hero_prompt(
        self, spec: CandidateSpec, *, reference_descriptions: list[str] | None = None
    ) -> tuple[str, str]:
        negative_prompt = spec.hero.negative
        fallback = self._fallback_prompt(spec, reference_descriptions)
        if self.llm is None:
            return fallback, negative_prompt
        try:
            instruction = (
                f"Subject: {spec.hero.subject}. POV: {spec.hero.pov}. "
                f"FX elements: {', '.join(spec.hero.fx) or 'none'}. Grading mood: {spec.hero.grading}. "
            )
            if reference_descriptions:
                instruction += "Reference context: " + "; ".join(reference_descriptions) + ". "
            response = await self.llm.generate(
                instruction,
                metadata={
                    "system": (
                        "You write concise, vivid photoreal image-generation prompts for YouTube "
                        "thumbnail hero art. Output ONLY the prompt text, no explanation."
                    ),
                    "max_tokens": 200,
                },
            )
            text = (response or {}).get("text")
            if isinstance(text, str) and text.strip():
                return text.strip(), negative_prompt
        except Exception as exc:
            logger.warning("thumbnail_prompt_writer_llm_failed", error=str(exc)[:200])
        return fallback, negative_prompt

    @staticmethod
    def _fallback_prompt(spec: CandidateSpec, reference_descriptions: list[str] | None) -> str:
        fx = ", ".join(spec.hero.fx) if spec.hero.fx else "dramatic action elements"
        pov_text = (
            "first-person holosight view"
            if spec.hero.pov == "first_person_holosight"
            else "third-person cinematic view"
        )
        refs = f" Context: {'; '.join(reference_descriptions)}." if reference_descriptions else ""
        return (
            f"Photoreal cinematic {pov_text} of {spec.hero.subject}, surrounded by {fx}, "
            f"dramatic {spec.hero.grading.replace('_', ' ')} color grading, high detail, "
            f"sharp focus, YouTube thumbnail hero art.{refs}"
        )
