"""AiProvider (analyze_video) adapter backed by Gemini multimodal vision.

Used as a fallback moment-detection provider for src.application.services.
live_moment_detection when no valid Anthropic API key is available. Reuses
the existing GeminiVisionProvider.analyze_images building block rather than
duplicating the Gemini client wiring.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import structlog

from src.application.ports.ai_provider import KeyMoment, ValueSignal, VideoAnalysisResult
from src.domain.value_objects.timestamp import Timestamp
from src.infrastructure.ai.gemini_providers import GeminiVisionProvider

logger = structlog.get_logger(__name__)

_MOMENT_TYPES = (
    "ACTION",
    "SOCIAL_INTERACTION",
    "TACTICAL_DIALOGUE",
    "STORY_PROGRESS",
    "TENSION",
    "SURPRISE",
    "PAYOFF",
    "INFORMATION",
    "FUNNY",
)
_SIGNAL_TYPES = tuple(ValueSignal.ALL_SIGNALS.keys())

_PROMPT_TEMPLATE = """You are reviewing real frames extracted from a gameplay live stream
(game: {game}), each labeled with its real timestamp in seconds. You also have a real
transcript excerpt from the stream's audio.

Only describe what you can actually observe in the frames or hear in the transcript.
Never invent an event that is not visually or textually evidenced. If nothing notable is
visible, return an empty key_moments list — do not fabricate a moment to fill it.

Transcript excerpt (may be partial): {transcript}

For each genuinely notable moment you can observe (combat, a clear mistake, a funny
reaction, a tense standoff, a clear objective progress, a surprising event), return one
entry. Use the EXACT timestamp of the frame that shows it (do not interpolate between
frames). moment_type must be one of: {moment_types}.

Also list any value_signals you observe, each with signal_type one of: {signal_types}.

Respond with ONLY a JSON object, no prose, in this exact shape:
{{"key_moments": [{{"timestamp_seconds": <number from an actual labeled frame>,
"moment_type": "<one of the list>", "description": "<short factual description of what
is visible/audible>", "confidence": <0.0-1.0, how certain you are this is a real,
clearly-evidenced moment>}}],
"value_signals": [{{"timestamp_seconds": <number>, "signal_type": "<one of the list>",
"confidence": <0.0-1.0>, "description": "<short factual note>"}}]}}
"""


_CLIP_REVIEW_PROMPT = """Review this sequence of timestamped gameplay frames. Return only
a JSON object with a "clips" array. Include a clip only when the opening frame already
shows the meaningful action, it makes sense without lengthy context, and the consequence
is clearly visible. Exclude menus, loading, inactivity, and unresolved contact. The
first second must contain visible action. Never use the transcript or sound alone to
infer a visual event or a result. Never fill a quota.

Each clip must have:
- "event_type": "combat", "explosion", "elimination", "unexpected_event", or "epic_moment"
- "factual_summary": a concise observable summary in Brazilian Portuguese
- "standalone", "no_idle_over_2_seconds", "enemy_visible": booleans
- "beats": an object with "hook", "escalation", "climax" and "payoff", each containing
  "timestamp_seconds" from an exact labeled frame and a distinct "description" in Portuguese.
  The four frame times must be strictly chronological.
- "scores": independent integer ratings from 0 to 5 for clarity, hook_strength,
  risk, progression, payoff, and final_legibility. Score each aspect from the frames.
Return {"clips": []} when no clip meets these criteria."""


class GeminiMomentProvider:
    """AiProvider implementation for live-moment detection, backed by Gemini vision."""

    def __init__(self, vision_provider: GeminiVisionProvider) -> None:
        self._vision = vision_provider

    async def analyze_video(
        self,
        transcript: str,
        metadata: dict[str, Any],
        frames_analysis: dict[str, Any] | None = None,
    ) -> VideoAnalysisResult:
        frames_analysis = frames_analysis or {}
        frame_samples = frames_analysis.get("frame_samples") or []
        if not frame_samples:
            logger.warning("gemini_moment_provider_no_frames")
            return VideoAnalysisResult(
                key_moments=[],
                pacing_issues=[],
                engagement_score=0.0,
                recommendations=["No frames provided"],
                capability="PARTIAL",
                scenes=[],
            )

        images: list[tuple[str, bytes]] = []
        for sample in frame_samples:
            path = Path(str(sample["path"]))
            if not path.is_file():
                continue
            ts = float(sample.get("timestamp_seconds", 0.0))
            images.append((f"Frame at t={ts:.1f}s:", path.read_bytes()))

        if not images:
            return VideoAnalysisResult(
                key_moments=[],
                pacing_issues=[],
                engagement_score=0.0,
                recommendations=["No readable frame files"],
                capability="PARTIAL",
                scenes=[],
            )

        if metadata.get("shorts_clip_review"):
            verdict = await self._vision.analyze_images(
                images, _CLIP_REVIEW_PROMPT, max_tokens=3000
            )
            clips = (verdict or {}).get("clips", [])
            return VideoAnalysisResult(
                key_moments=[],
                pacing_issues=[],
                engagement_score=0.0,
                recommendations=[],
                capability="AVAILABLE" if verdict else "PARTIAL",
                scenes=[clip for clip in clips if isinstance(clip, dict)]
                if isinstance(clips, list)
                else [],
            )

        prompt = _PROMPT_TEMPLATE.format(
            game=metadata.get("game", "unknown"),
            transcript=transcript[:4000],
            moment_types=", ".join(_MOMENT_TYPES),
            signal_types=", ".join(_SIGNAL_TYPES),
        )

        # 39 labeled frames can produce a long key_moments/value_signals JSON
        # body; 2000 tokens truncates it mid-object and breaks json.loads in
        # GeminiVisionProvider.analyze_images. Give it enough room to finish.
        verdict = await self._vision.analyze_images(images, prompt, max_tokens=8000)
        if not verdict:
            logger.warning("gemini_moment_provider_no_verdict")
            return VideoAnalysisResult(
                key_moments=[],
                pacing_issues=[],
                engagement_score=0.0,
                recommendations=["Vision provider returned no verdict"],
                capability="PARTIAL",
                scenes=[],
            )

        key_moments = []
        for raw in verdict.get("key_moments", []):
            try:
                moment_type = str(raw.get("moment_type", "")).upper()
                if moment_type not in _MOMENT_TYPES:
                    continue
                key_moments.append(
                    KeyMoment(
                        timestamp=Timestamp(int(float(raw["timestamp_seconds"]) * 1000)),
                        moment_type=moment_type,
                        description=str(raw.get("description", "")).strip(),
                        confidence=float(raw.get("confidence", 0.0)),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue

        value_signals = []
        for raw in verdict.get("value_signals", []):
            try:
                signal_type = str(raw.get("signal_type", "")).upper()
                if signal_type not in _SIGNAL_TYPES:
                    continue
                value_signals.append(
                    ValueSignal(
                        timestamp=Timestamp(int(float(raw["timestamp_seconds"]) * 1000)),
                        signal_type=signal_type,
                        confidence=float(raw.get("confidence", 0.0)),
                        description=str(raw.get("description", "")).strip(),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue

        return VideoAnalysisResult(
            key_moments=key_moments,
            pacing_issues=[],
            engagement_score=0.5,
            recommendations=[],
            capability="AVAILABLE",
            scenes=[],
            value_signals=value_signals,
        )
