from __future__ import annotations

import asyncio

import pytest

from src.infrastructure.ai.gemini_moment_provider import GeminiMomentProvider

pytestmark = pytest.mark.unit


class _FakeVision:
    def __init__(self, verdict: dict) -> None:
        self.verdict = verdict
        self.calls = []

    async def analyze_images(self, images, prompt, *, max_tokens=800):
        self.calls.append((images, prompt))
        return self.verdict


def test_no_frames_returns_empty_result(tmp_path) -> None:
    provider = GeminiMomentProvider(_FakeVision({}))
    result = asyncio.run(provider.analyze_video("transcript", {}, {"frame_samples": []}))
    assert result.key_moments == []


def test_parses_valid_verdict_into_key_moments_and_signals(tmp_path) -> None:
    frame = tmp_path / "f1.jpg"
    frame.write_bytes(b"fake-frame")
    vision = _FakeVision(
        {
            "key_moments": [
                {
                    "timestamp_seconds": 12.0,
                    "moment_type": "action",
                    "description": "kill",
                    "confidence": 0.8,
                }
            ],
            "value_signals": [
                {
                    "timestamp_seconds": 12.0,
                    "signal_type": "action",
                    "confidence": 0.8,
                    "description": "combat",
                }
            ],
        }
    )
    provider = GeminiMomentProvider(vision)
    result = asyncio.run(
        provider.analyze_video(
            "transcript",
            {"game": "Arma Reforger"},
            {"frame_samples": [{"path": str(frame), "timestamp_seconds": 12.0}]},
        )
    )
    assert len(result.key_moments) == 1
    assert result.key_moments[0].moment_type == "ACTION"
    assert result.key_moments[0].description == "kill"
    assert len(result.value_signals) == 1
    assert vision.calls, "vision provider must be called with the real frame bytes"


def test_invalid_moment_type_is_dropped_not_fabricated(tmp_path) -> None:
    frame = tmp_path / "f1.jpg"
    frame.write_bytes(b"fake-frame")
    vision = _FakeVision(
        {
            "key_moments": [
                {
                    "timestamp_seconds": 1.0,
                    "moment_type": "NOT_REAL",
                    "description": "x",
                    "confidence": 0.9,
                }
            ]
        }
    )
    provider = GeminiMomentProvider(vision)
    result = asyncio.run(
        provider.analyze_video(
            "t", {}, {"frame_samples": [{"path": str(frame), "timestamp_seconds": 1.0}]}
        )
    )
    assert result.key_moments == []


def test_missing_frame_file_is_skipped(tmp_path) -> None:
    vision = _FakeVision({})
    provider = GeminiMomentProvider(vision)
    result = asyncio.run(
        provider.analyze_video(
            "t",
            {},
            {"frame_samples": [{"path": str(tmp_path / "missing.jpg"), "timestamp_seconds": 1.0}]},
        )
    )
    assert result.key_moments == []
    assert not vision.calls, "must not call the vision API with zero readable frames"
