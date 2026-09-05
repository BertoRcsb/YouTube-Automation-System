"""Provider-agnostic vision port for image analysis.

Contract
--------
``analyze_images(images, prompt) -> dict``

- ``images``: list of ``(label, jpeg_bytes)`` tuples. The label is rendered
  as a text block immediately before each image (e.g. ``"Thumbnail A:"`` or
  ``"Competitor thumbnail (video xyz):"``) so the model can reference
  individual images in its answer.
- ``prompt``: the final instruction. It MUST ask the model to answer with a
  single JSON object; the provider extracts and parses that object.
- Returns the parsed JSON object as a ``dict``. A provider that cannot (or
  deliberately does not) perform vision analysis returns ``{}`` — callers
  treat an empty dict as "no verdict" and use their local fallback
  (metric-based winner / SYNTHESIZED_LOCAL brief).
- Raises on transport/parse errors; callers already wrap vision usage in
  graceful-fallback try/except blocks.

Both current call sites (thumbnail winner selection and competitor
thumbnail pattern extraction) parse a JSON verdict, so ``dict`` is the
minimal shared contract. Adding OpenAI/Gemini later means implementing this
Protocol plus a ``build_vision_provider`` factory entry — no application
code changes.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class VisionProvider(Protocol):
    """Analyze a set of labeled images with a JSON-answer prompt."""

    async def analyze_images(
        self, images: list[tuple[str, bytes]], prompt: str, *, max_tokens: int = 800
    ) -> dict[str, Any]:
        """Return the model's JSON verdict as a dict ({} = no verdict)."""
        ...
