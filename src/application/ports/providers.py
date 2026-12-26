from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class LLMProvider(Protocol):
    async def generate(
        self, prompt: str, *, metadata: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Generate text from a prompt.

        Returns a dict shaped::

            {"text": str, "json": dict | None, "provider": str, "model": str, "usage": dict}

        ``metadata`` may carry::

            {"system": str, "max_tokens": int, "json_schema": dict | None, "temperature": float}
        """
        ...


@dataclass(slots=True)
class GeneratedImage:
    """A single AI-generated (or edited) image plus its provenance."""

    image_bytes: bytes
    mime: str  # "image/png" | "image/jpeg"
    provider: str  # "gemini" | "openai" | "vidiq"
    model: str
    prompt: str
    negative_prompt: str | None
    width: int
    height: int
    cost_usd_estimate: float | None
    request_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


class ImageGenerationProvider(Protocol):
    """Provider-agnostic port for AI image generation/editing."""

    name: str

    async def is_available(self) -> bool:
        """Return True when the API key is present and the SDK is importable.

        Must not perform a network call.
        """
        ...

    async def generate(
        self,
        prompt: str,
        *,
        negative_prompt: str | None = None,
        aspect_ratio: str = "16:9",
        reference_images: list[bytes] | None = None,
        seed: int | None = None,
        n: int = 1,
    ) -> list[GeneratedImage]: ...

    async def edit(self, image: bytes, prompt: str, *, mask: bytes | None = None) -> GeneratedImage:
        """Edit an existing image. May raise NotImplementedError when unsupported."""
        ...

    def estimate_cost_usd(self, n: int = 1) -> float: ...
