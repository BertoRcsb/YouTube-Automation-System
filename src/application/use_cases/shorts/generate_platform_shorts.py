"""Generate platform-specific shorts by selecting moments and rendering clips."""

from __future__ import annotations

import os
from pathlib import Path

import structlog

from src.application.ports.ai_provider import ValueSignal
from src.application.services.knowledge_base import KnowledgeBase
from src.application.services.shorts_renderer import ShortsRenderer
from src.domain.services.value_signal_mapping import SIGNAL_CONFIDENCE_THRESHOLD

logger = structlog.get_logger(__name__)


class GeneratePlatformShortsUseCase:
    """Generate platform-specific shorts from analysis value signals and key moments."""

    def __init__(
        self,
        knowledge_base: KnowledgeBase | None = None,
        renderer: ShortsRenderer | None = None,
    ):
        """Initialize the use case.

        Args:
            knowledge_base: KnowledgeBase instance (loads from config if None)
            renderer: ShortsRenderer instance (creates new if None)
        """
        self.knowledge_base = knowledge_base or KnowledgeBase.load()
        self.renderer = renderer or ShortsRenderer()

    def select_moments(
        self,
        value_signals: list,
        key_moments: list,
        platform: str,
        max_clips: int,
    ) -> dict:
        """Select moments to convert to shorts for the given platform.

        Args:
            value_signals: List of value signal dicts with keys:
                - seconds: float (timestamp)
                - type: str (signal type)
                - confidence: float
                - description: str (optional)
            key_moments: List of key moment dicts with keys:
                - seconds: float (timestamp)
                - type: str (moment type)
                - description: str
                - confidence: float
            platform: Platform name (e.g., "tiktok", "reels")
            max_clips: Maximum number of clips to select

        Returns:
            Dict with keys:
            - clips: List of selected clip dicts, each with:
                - start: float (seconds)
                - end: float (seconds)
                - signal_type: str or None
                - confidence: float
                - source: str ("value_signal" or "key_moment")
            - reason: str or None (reason for empty list, if applicable)
        """
        platform_spec = self.knowledge_base.platform_spec(platform)
        sweet_spot = platform_spec.get("sweet_spot_s", [15, 34])
        editorial = self._editorial_rules()
        selection_rules = editorial.get("selection", {})
        configured_threshold = float(
            selection_rules.get("minimum_signal_confidence", SIGNAL_CONFIDENCE_THRESHOLD)
        )
        confidence_threshold = max(SIGNAL_CONFIDENCE_THRESHOLD, configured_threshold)
        configured_types = selection_rules.get("candidate_signal_types", [])
        allowed_types = (
            {str(signal_type).upper() for signal_type in configured_types}
            if isinstance(configured_types, list)
            else set()
        )

        # Step 1: Filter positive value signals with sufficient confidence
        positive_signals = []
        for signal in value_signals or []:
            if isinstance(signal, dict):
                signal_type = signal.get("type", "")
                confidence = float(signal.get("confidence", 0.0))
                seconds = float(signal.get("seconds", 0.0))
            else:
                # If it's a ValueSignal object
                signal_type = signal.signal_type
                confidence = float(signal.confidence)
                seconds = float(signal.timestamp)

            signal_type = str(signal_type).upper()
            if (
                signal_type in ValueSignal.POSITIVE_SIGNALS
                and confidence >= confidence_threshold
                and (not allowed_types or signal_type in allowed_types)
            ):
                positive_signals.append(
                    {
                        "seconds": seconds,
                        "type": signal_type,
                        "confidence": confidence,
                        "description": signal.get("description", "")
                        if isinstance(signal, dict)
                        else getattr(signal, "description", ""),
                    }
                )

        # Sort by confidence descending
        positive_signals.sort(key=lambda s: s["confidence"], reverse=True)

        clips: list[dict] = []

        # Step 2: Try to use positive signals first
        if positive_signals:
            clips = self._select_clips_from_signals(
                positive_signals, sweet_spot, max_clips, "value_signal"
            )
            return {"clips": clips, "reason": None}

        # Step 3: Fallback to key moments
        if key_moments:
            allow_unclassified = bool(selection_rules.get("allow_unclassified_key_moments", True))
            key_moments_sorted = sorted(
                (
                    m
                    for m in key_moments
                    if float(m.get("confidence", 0)) >= confidence_threshold
                    and (allow_unclassified or str(m.get("type", "")).upper() in allowed_types)
                ),
                key=lambda m: float(m.get("confidence", 0.0)),
                reverse=True,
            )
            clips = self._select_clips_from_signals(
                key_moments_sorted,
                sweet_spot,
                max_clips,
                "key_moment",
                is_key_moment=True,
            )
            if clips:
                return {"clips": clips, "reason": None}

        # Step 4: No moments found
        return {"clips": [], "reason": "NO_HIGH_VALUE_MOMENTS"}

    def _editorial_rules(self) -> dict:
        getter = getattr(self.knowledge_base, "shorts_editorial_rules", None)
        if not callable(getter):
            return {}
        rules = getter()
        return rules if isinstance(rules, dict) else {}

    def _select_clips_from_signals(
        self,
        signals: list[dict],
        sweet_spot: list[float],
        max_clips: int,
        source: str,
        is_key_moment: bool = False,
    ) -> list[dict]:
        """Select non-overlapping clips from signals.

        Args:
            signals: Sorted list of signal dicts
            sweet_spot: [min_duration, max_duration] in seconds
            max_clips: Maximum clips to select
            source: "value_signal" or "key_moment"
            is_key_moment: If True, set signal_type to None

        Returns:
            List of clip dicts
        """
        clips: list[dict] = []
        duration = sweet_spot[0]

        for signal in signals:
            if len(clips) >= max_clips:
                break

            peak_ts = float(signal.get("seconds", 0.0))
            confidence = float(signal.get("confidence", 0.0))
            signal_type = signal.get("type", None) if not is_key_moment else None

            # Calculate start and end
            start = max(0.0, peak_ts - 2.0)
            end = start + duration

            # Check for overlap with already accepted clips
            overlaps = False
            for clip in clips:
                if self._clips_overlap(start, end, clip["start"], clip["end"]):
                    overlaps = True
                    break

            if not overlaps:
                clips.append(
                    {
                        "start": start,
                        "end": end,
                        "signal_type": signal_type,
                        "confidence": confidence,
                        "source": source,
                        "description": signal.get("description", ""),
                    }
                )

        return clips

    @staticmethod
    def _clips_overlap(start1: float, end1: float, start2: float, end2: float) -> bool:
        """Check if two clips overlap.

        Args:
            start1, end1: First clip range
            start2, end2: Second clip range

        Returns:
            True if clips overlap, False otherwise
        """
        return start1 < end2 and start2 < end1

    async def generate(
        self,
        analysis: dict,
        platforms: list[str],
        max_clips: int = 3,
        execute: bool = False,
        source_video_path: str | None = None,
    ) -> dict:
        """Generate shorts for specified platforms.

        Args:
            analysis: Analysis dict with keys:
                - value_signals: List of value signal dicts
                - key_moments: List of key moment dicts
            platforms: List of platform names (e.g., ["tiktok", "reels"])
            max_clips: Maximum clips per platform
            execute: If True, actually render shorts; if False, dry-run only
            source_video_path: Path to source video file (required if execute=True)

        Returns:
            Dict with structure:
            {
                "platforms": {
                    platform_name: {
                        "clips": [...],
                        "reason": "..."
                    },
                    ...
                }
            }
        """
        result: dict[str, dict[str, dict]] = {"platforms": {}}

        value_signals = analysis.get("value_signals", [])
        key_moments = analysis.get("key_moments", [])
        editorial = self._editorial_rules()
        cta_options = editorial.get("cta", {}).get("options", [])
        min_source_height = int(editorial.get("quality", {}).get("minimum_real_source_height", 720))

        for platform in platforms:
            platform_result = self.select_moments(
                value_signals,
                key_moments,
                platform,
                max_clips,
            )

            # If execute and we have clips, render them
            if execute and source_video_path and platform_result["clips"]:
                rendered_clips = []
                for i, clip in enumerate(platform_result["clips"]):
                    try:
                        video_key = str(analysis.get("video_id") or Path(source_video_path).stem)
                        output_dir = (
                            Path(os.getenv("STORAGE_PATH", "./storage"))
                            / "shorts"
                            / video_key
                            / platform
                        )
                        output_dir.mkdir(parents=True, exist_ok=True)
                        output_path = str(output_dir / f"clip_{i:02d}.mp4")
                        cta_text = (
                            str(cta_options[i % len(cta_options)])
                            if isinstance(cta_options, list) and cta_options
                            else None
                        )
                        self.renderer.render(
                            source_video_path,
                            output_path,
                            start_seconds=clip["start"],
                            end_seconds=clip["end"],
                            dry_run=not execute,
                            cta_text=cta_text,
                            min_source_height=min_source_height,
                        )
                        clip["cta_text"] = cta_text
                        rendered_clips.append(clip)
                    except Exception as e:
                        logger.warning(
                            "render_failed",
                            platform=platform,
                            clip_index=i,
                            error=str(e),
                        )
                platform_result["clips"] = rendered_clips

            result["platforms"][platform] = platform_result

        return result
