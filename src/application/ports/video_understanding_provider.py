from __future__ import annotations

from typing import Protocol


class VideoSourceUnavailableError(Exception):
    """Raised when the video source cannot be accessed."""


class ProviderCapabilityError(Exception):
    """Raised when the provider cannot perform the requested capability."""


class TransientProviderError(Exception):
    """Raised when a provider error may succeed on retry."""


class DeterministicAnalysisError(Exception):
    """Raised for deterministic failures that must not be retried."""


class VideoUnderstandingResult(dict):
    """Structured evidence payload produced by a video understanding provider."""


class VideoUnderstandingProvider(Protocol):
    async def analyze_video(self, video_id: str, *, private: bool = False) -> VideoUnderstandingResult:
        ...

    async def get_transcript(self, video_id: str, *, private: bool = False) -> str | None:
        ...
