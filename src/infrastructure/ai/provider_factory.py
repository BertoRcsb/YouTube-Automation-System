"""Composition root for AiProvider selection.

Runtime is agent-agnostic: the pipeline must work whether it is driven by
Claude, Codex, another coding agent, or invoked directly by a human — none
of them are required at execution time. AI_PROVIDER selects the video
content analyzer:

- "local" (default): deterministic local analysis (FFmpeg/FFprobe/Whisper),
  no external LLM call, no API key required.
- "anthropic": Claude Vision, when a real API key is configured.

There is no implicit fallback from "anthropic" to "local" on construction
failure: callers that want resilience against a missing/invalid API key
should catch errors around actual use (frame analysis), not around
selection, since ClaudeVisionProvider only touches the network lazily.
"""

from __future__ import annotations

import os

from src.application.ports.ai_provider import AiProvider
from src.application.ports.secret_provider import SecretProvider
from src.application.ports.vision_provider import VisionProvider


def build_ai_provider(secret_provider: SecretProvider) -> AiProvider:
    provider_name = os.getenv("AI_PROVIDER", "local").strip().lower()
    if provider_name in ("anthropic", "claude"):
        from src.infrastructure.ai.claude_vision_provider import ClaudeVisionProvider

        return ClaudeVisionProvider(secret_provider)

    from src.infrastructure.ai.local_visual_provider import LocalVisualAiProvider

    return LocalVisualAiProvider()


def build_vision_provider(secret_provider: SecretProvider) -> VisionProvider:
    """Select the image VisionProvider (thumbnail selection / pattern research).

    - "anthropic" (alias "claude"): Claude Vision over the Anthropic API.
    - anything else / "local" (default): deterministic no-network fallback
      that returns no verdict, so callers use their local heuristics.

    Adding OpenAI/Gemini later is a new implementation class + entry here.
    """
    provider_name = os.getenv("AI_PROVIDER", "local").strip().lower()
    if provider_name in ("anthropic", "claude"):
        from src.infrastructure.ai.claude_vision_image_provider import ClaudeVisionImageProvider

        return ClaudeVisionImageProvider(secret_provider)

    from src.infrastructure.ai.claude_vision_image_provider import LocalVisionProvider

    return LocalVisionProvider()
