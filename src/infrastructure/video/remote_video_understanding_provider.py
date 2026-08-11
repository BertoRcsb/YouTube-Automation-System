from __future__ import annotations

from dataclasses import dataclass

from src.application.ports.video_understanding_provider import (
    ProviderCapabilityError,
    VideoUnderstandingProvider,
    VideoUnderstandingResult,
)


@dataclass(frozen=True)
class RemoteVideoUnderstandingProvider(VideoUnderstandingProvider):
    """Runtime adapter for remote video understanding.

    This project does not currently ship a real vidIQ transport. The provider
    exposes the capability boundary explicitly instead of faking watch data.
    """

    transport_name: str = "VIDIQ_RUNTIME_INTEGRATION_REQUIRED"

    async def analyze_video(self, video_id: str, *, private: bool = False) -> VideoUnderstandingResult:
        raise ProviderCapabilityError(
            "VIDIQ_RUNTIME_INTEGRATION_REQUIRED"
        )

    async def get_transcript(self, video_id: str, *, private: bool = False) -> str | None:
        raise ProviderCapabilityError(
            "PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE" if private else "VIDIQ_RUNTIME_INTEGRATION_REQUIRED"
        )
