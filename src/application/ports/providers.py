from __future__ import annotations

from typing import Any, Protocol


class LLMProvider(Protocol):
    async def generate(self, prompt: str, *, metadata: dict[str, Any] | None = None) -> dict[str, Any]: ...


class ResearchProvider(Protocol):
    async def research(self, query: str, *, market: str | None = None, language: str | None = None) -> list[dict[str, Any]]: ...


class ImageGenerationProvider(Protocol):
    async def generate(self, prompt: str, *, negative_prompt: str | None = None) -> dict[str, Any]: ...

    async def edit(self, image: str, prompt: str) -> dict[str, Any]: ...

    async def enhance(self, image: str, *, prompt: str | None = None) -> dict[str, Any]: ...

    async def remove_background(self, image: str) -> dict[str, Any]: ...

    async def outpaint(self, image: str, prompt: str) -> dict[str, Any]: ...


class AnalyticsProvider(Protocol):
    async def collect(self, video_id: str, *, periods: tuple[str, ...]) -> dict[str, Any]: ...


class VideoProcessingProvider(Protocol):
    async def analyze(self, video_id: str) -> dict[str, Any]: ...

    async def extract_frames(self, video_path: str, *, output_dir: str) -> list[str]: ...


class PublishingProvider(Protocol):
    async def publish(
        self,
        *,
        title: str,
        description: str,
        thumbnail: str | None,
        visibility: str,
        playlist: str | None = None,
    ) -> dict[str, Any]: ...

