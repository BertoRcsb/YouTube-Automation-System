"""Claude Vision-based video content analyzer using Anthropic API."""

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anthropic
import structlog
from anthropic.types import ContentBlockParam, UserMessageParam

from src.application.ports.ai_provider import (
    KeyMoment,
    PacingIssue,
    ValueSignal,
    VideoAnalysisResult,
)
from src.application.ports.secret_provider import SecretProvider
from src.application.ports.video_understanding_provider import (
    ProviderCapabilityError,
    TransientProviderError,
)
from src.domain.value_objects.content_identity import ContentIdentity
from src.domain.value_objects.timestamp import Timestamp
from src.infrastructure.video.ffmpeg_processor import FrameSample

logger = structlog.get_logger(__name__)


@dataclass
class ClaudeVisionSettings:
    """Claude Vision provider settings."""

    api_key: str
    model: str = "claude-sonnet-4-5"
    max_frames_per_batch: int = 20


class ClaudeVisionProvider:
    """Analyzes video frames using Claude Vision API with structured output."""

    def __init__(
        self,
        secret_provider: SecretProvider,
        model: str = "claude-sonnet-4-5",
        max_frames_per_batch: int = 20,
    ):
        self.secret_provider = secret_provider
        self.model = model
        self.max_frames_per_batch = max_frames_per_batch
        self._client: anthropic.Anthropic | None = None

    async def _get_client(self) -> anthropic.Anthropic:
        """Lazily initialize and cache Anthropic client."""
        if self._client is None:
            api_key = await self.secret_provider.get("anthropic_api_key")
            self._client = anthropic.Anthropic(api_key=api_key)
        return self._client

    async def analyze_video(
        self,
        transcript: str,
        metadata: dict[str, Any],
        frames_analysis: dict[str, Any] | None = None,
    ) -> VideoAnalysisResult:
        """
        Analyze video content using Claude Vision over extracted frames.

        Args:
            transcript: Full transcript or summary text of the video content
            metadata: Video metadata (title, description, duration, game, resolution, fps, source, youtube_video_id)
            frames_analysis: Dict with "frame_paths": list[str] paths to extracted frame images

        Returns:
            VideoAnalysisResult with scenes, key_moments, engagement_score, recommendations
        """
        if not frames_analysis or "frame_paths" not in frames_analysis:
            logger.warning(
                "no_frames_provided",
                transcript_length=len(transcript),
                metadata_keys=list(metadata.keys()),
            )
            return VideoAnalysisResult(
                key_moments=[],
                pacing_issues=[],
                engagement_score=0.5,
                recommendations=["No video frames provided for analysis"],
                capability="PARTIAL",
                scenes=None,
            )

        frame_samples = self._normalize_frame_samples(frames_analysis)
        video_duration = metadata.get("video_duration_seconds", 0)

        if not frame_samples:
            logger.warning("empty_frame_paths")
            return VideoAnalysisResult(
                key_moments=[],
                pacing_issues=[],
                engagement_score=0.5,
                recommendations=["No frame paths provided"],
                capability="PARTIAL",
                scenes=None,
            )

        try:
            client = await self._get_client()

            # Process frames in batches to respect payload limits
            all_scenes = []
            raw_key_moments: list[dict[str, Any]] = []
            engagement_scores = []
            identity_candidates: list[ContentIdentity] = []

            for batch_start in range(0, len(frame_samples), self.max_frames_per_batch):
                batch_end = min(batch_start + self.max_frames_per_batch, len(frame_samples))
                batch_samples = frame_samples[batch_start:batch_end]

                logger.info(
                    "analyze_frame_batch",
                    batch_start=batch_start,
                    batch_end=batch_end,
                    total_frames=len(frame_samples),
                )

                result = await self._analyze_frame_batch(
                    client,
                    batch_samples,
                    transcript,
                    metadata,
                    video_duration,
                )

                if result:
                    all_scenes.extend(result.get("scenes", []))
                    raw_key_moments.extend(result.get("key_moments", []))
                    engagement_scores.append(result.get("engagement_score", 0.5))
                    identity = self._parse_identity(result.get("identity"))
                    if identity is not None:
                        identity_candidates.append(identity)

            # Aggregate results
            avg_engagement = (
                sum(engagement_scores) / len(engagement_scores) if engagement_scores else 0.5
            )

            all_key_moments = [
                KeyMoment(
                    timestamp=Timestamp(int(moment.get("timestamp_seconds", 0) * 1000)),
                    moment_type=moment.get("moment_type", "unknown"),
                    description=moment.get("description", ""),
                    confidence=float(moment.get("hook_strength", 0.5)),
                )
                for moment in raw_key_moments
            ]

            # Derive pacing issues from scene gaps or low-engagement scenes
            pacing_issues = [
                PacingIssue(
                    start=Timestamp(int(scene.get("start_seconds", 0) * 1000)),
                    end=Timestamp(int(scene.get("end_seconds", 10) * 1000)),
                    issue_type="low_engagement",
                    severity=1.0 - scene.get("tension_score", 0.5),
                )
                for scene in all_scenes
                if scene.get("tension_score", 0.5) < 0.3
            ]

            # Classify real scene/moment analysis into ValueSignal instances
            # (used downstream by the editor to keep/cut segments by value).
            value_signals = self._derive_value_signals(all_scenes, raw_key_moments)

            logger.info(
                "analyze_video_complete",
                scene_count=len(all_scenes),
                key_moment_count=len(all_key_moments),
                engagement_score=avg_engagement,
                pacing_issue_count=len(pacing_issues),
            )

            return VideoAnalysisResult(
                key_moments=all_key_moments,
                pacing_issues=pacing_issues,
                engagement_score=avg_engagement,
                recommendations=[
                    "Review key moments for retention hooks",
                    "Consider reducing low-engagement segments",
                    "Analyze competitive titles for this niche",
                ],
                capability="AVAILABLE",
                scenes=all_scenes,
                value_signals=value_signals,
                identity=(
                    max(identity_candidates, key=lambda item: item.confidence)
                    if identity_candidates
                    else None
                ),
            )

        except anthropic.RateLimitError as exc:
            logger.warning(
                "claude_rate_limit", retry_after_seconds=getattr(exc, "retry_after", None)
            )
            raise TransientProviderError(f"Claude API rate limit: {exc}") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                logger.warning("claude_api_error_transient", status=exc.status_code)
                raise TransientProviderError(f"Claude API error: {exc}") from exc
            logger.error("claude_api_error_permanent", status=exc.status_code)
            raise ProviderCapabilityError(f"Claude API error: {exc}") from exc

    @staticmethod
    def _derive_value_signals(
        scenes: list[dict[str, Any]],
        key_moments: list[dict[str, Any]],
    ) -> list[ValueSignal]:
        """Classify real Claude Vision scene/moment output into ValueSignal instances.

        This maps the actual scores and labels returned by the vision analysis
        (action/tension/information scores, scene labels, moment types) onto the
        ValueSignal taxonomy so downstream editing can keep/cut segments by value.
        """
        signals: list[ValueSignal] = []

        moment_type_to_signal = {
            "hook": "SURPRISE",
            "climax": "TENSION",
            "discovery": "STORY_PROGRESS",
            "failure": "NO_PROGRESS",
            "humor": "FUNNY",
        }
        for moment in key_moments:
            moment_type = str(moment.get("moment_type", "")).strip().lower()
            signal_type = moment_type_to_signal.get(moment_type, "PAYOFF")
            signals.append(
                ValueSignal(
                    timestamp=Timestamp(int(moment.get("timestamp_seconds", 0) * 1000)),
                    signal_type=signal_type,
                    confidence=float(moment.get("hook_strength", 0.5)),
                    description=str(moment.get("description", "")),
                )
            )

        label_to_signal = {
            "combat": "ACTION",
            "traversal": "USELESS_TRAVEL",
            "objective": "STORY_PROGRESS",
            "dialogue": "TACTICAL_DIALOGUE",
            "loading": "LOADING",
            "menu": "MENU",
        }
        for scene in scenes:
            label = str(scene.get("label", "")).strip().lower()
            action_score = float(scene.get("action_score", 0.0))
            tension_score = float(scene.get("tension_score", 0.5))
            information_score = float(scene.get("information_score", 0.0))

            if label in label_to_signal:
                signal_type = label_to_signal[label]
            elif action_score >= 0.6:
                signal_type = "ACTION"
            elif tension_score >= 0.6:
                signal_type = "TENSION"
            elif information_score >= 0.6:
                signal_type = "INFORMATION"
            elif action_score < 0.2 and tension_score < 0.2:
                signal_type = "DEAD_TIME"
            else:
                # Not confident enough about real signal derived from this scene.
                continue

            signals.append(
                ValueSignal(
                    timestamp=Timestamp(int(scene.get("start_seconds", 0) * 1000)),
                    signal_type=signal_type,
                    confidence=max(action_score, tension_score, information_score),
                    description=str(scene.get("description", "")),
                )
            )

        return signals

    async def _analyze_frame_batch(
        self,
        client: anthropic.Anthropic,
        frame_samples: list[FrameSample],
        transcript: str,
        metadata: dict[str, Any],
        video_duration: float,
    ) -> dict[str, Any] | None:
        """Analyze a single batch of frames using Claude Vision."""
        # Convert frames to base64 content
        frame_contents: list[ContentBlockParam] = []
        for sample in frame_samples:
            try:
                frame_path = Path(sample.path)
                if not frame_path.exists():
                    logger.warning("frame_file_not_found", path=sample.path)
                    continue
                with open(frame_path, "rb") as f:
                    frame_data = base64.standard_b64encode(f.read()).decode("utf-8")
                    frame_contents.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/jpeg",
                                "data": frame_data,
                            },
                        }
                    )
            except Exception as exc:
                logger.warning("frame_read_error", path=sample.path, error=str(exc))
                continue

        if not frame_contents:
            logger.warning("no_valid_frames_in_batch")
            return None

        # Build analysis prompt
        title = metadata.get("title", "Untitled Video")
        game = metadata.get("game", "Unknown Game")
        frames_per_second = metadata.get("fps", 30)
        batch_start_seconds = frame_samples[0].timestamp_seconds if frame_samples else 0.0
        batch_end_seconds = (
            frame_samples[-1].timestamp_seconds if frame_samples else batch_start_seconds
        )

        prompt = f"""Analyze this video game footage and provide a detailed breakdown.

Video Information:
- Title: {title}
- Game: {game}
- Duration: ~{video_duration:.0f} seconds ({video_duration / 60:.1f} minutes)
- FPS: {frames_per_second}
- Frames shown: Real extracted timestamps from {batch_start_seconds:.2f}s to {batch_end_seconds:.2f}s

Transcript/Summary:
{transcript}

For the frames provided, perform this analysis:

1. Identify each distinct scene/segment and describe what's happening
2. Rate each scene on:
   - Action (0-1): Amount of combat, movement, interaction
   - Tension (0-1): Risk, stakes, suspense
   - Information (0-1): Important tactical or narrative info conveyed
   - Visual (0-1): Visual clarity, composition, visibility of key elements

3. Identify key moments (peaks of engagement, memorable events, hooks)
4. Overall engagement score (0-1) for this section
5. List recommendations for retention/optimization

Format your response as a valid JSON object with this structure:
{{
  "scenes": [
    {{
      "start_seconds": <int>,
      "end_seconds": <int>,
      "label": "<string: e.g. Combat, Traversal, Objective>",
      "description": "<string>",
      "action_score": <float 0-1>,
      "tension_score": <float 0-1>,
      "information_score": <float 0-1>,
      "visual_score": <float 0-1>
    }}
  ],
  "key_moments": [
    {{
      "timestamp_seconds": <int>,
      "description": "<string>",
      "moment_type": "<string: Hook, Climax, Discovery, Failure, Humor, etc>",
      "hook_strength": <float 0-1>
    }}
  ],
  "engagement_score": <float 0-1>,
  "recommendations": [<string>, ...],
  "identity": {{
    "game": "<string: exact name of the game shown in the frames; identify it yourself from HUD, UI, art style and transcript — do not just repeat the provided metadata if it says Unknown; null if you cannot tell>",
    "subject": "<string: what this video is about, one short phrase>",
    "content_type": "<string: gameplay, highlights, tutorial, review, vlog, etc>",
    "confidence": <float 0-1: how sure you are about the game identification>,
    "evidence": [<string: short reasons, e.g. 'Arma Reforger HUD visible', 'narrator names the game'>]
  }}
}}"""

        # Call Claude with vision capability
        frame_contents.append({"type": "text", "text": prompt})
        user_message: UserMessageParam = {"role": "user", "content": frame_contents}
        try:
            message = client.messages.create(
                model=self.model,
                max_tokens=2000,
                messages=[user_message],
            )

            # Extract and parse JSON response
            first_block = message.content[0]
            response_text = str(getattr(first_block, "text", ""))
            json_start = response_text.find("{")
            json_end = response_text.rfind("}") + 1

            if json_start == -1 or json_end <= json_start:
                logger.warning("no_json_in_response", response=response_text[:200])
                return None

            result = json.loads(response_text[json_start:json_end])
            if not isinstance(result, dict):
                return None

            # Adjust timestamps based on the real extraction timestamps.
            # The model returns offsets relative to the batch; we anchor them
            # to the first real timestamp in this batch.
            for scene in result.get("scenes", []):
                scene["start_seconds"] = int(batch_start_seconds + scene.get("start_seconds", 0))
                scene["end_seconds"] = int(batch_start_seconds + scene.get("end_seconds", 5))

            for moment in result.get("key_moments", []):
                moment["timestamp_seconds"] = int(
                    batch_start_seconds + moment.get("timestamp_seconds", 0)
                )

            logger.info("frame_batch_analyzed", scenes=len(result.get("scenes", [])))
            return result

        except json.JSONDecodeError as exc:
            logger.warning("json_parse_error", error=str(exc))
            return None
        except anthropic.APIError as exc:
            logger.error("claude_batch_error", error=str(exc))
            raise

    @staticmethod
    def _parse_identity(raw: Any) -> ContentIdentity | None:
        """Defensively parse the model's identity block; None on missing/invalid data."""
        if not isinstance(raw, dict):
            return None
        game = raw.get("game")
        if (
            not isinstance(game, str)
            or not game.strip()
            or game.strip().lower() in {"null", "none", "unknown", "unknown game"}
        ):
            return None
        evidence = raw.get("evidence")
        if not isinstance(evidence, (list, tuple)):
            evidence = ()
        try:
            return ContentIdentity(
                game=game,
                subject=str(raw.get("subject") or ""),
                content_type=str(raw.get("content_type") or ""),
                confidence=raw.get("confidence", 0.0),
                evidence=tuple(str(item) for item in evidence),
            )
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _normalize_frame_samples(frames_analysis: dict[str, Any] | None) -> list[FrameSample]:
        samples = (frames_analysis or {}).get("frame_samples") or []
        normalized: list[FrameSample] = []
        for sample in samples:
            if isinstance(sample, FrameSample):
                normalized.append(sample)
            elif isinstance(sample, dict) and sample.get("path"):
                normalized.append(
                    FrameSample(
                        path=str(sample["path"]),
                        timestamp_seconds=float(sample.get("timestamp_seconds", 0.0)),
                        source_width=sample.get("source_width"),
                        source_height=sample.get("source_height"),
                    )
                )
        if normalized:
            return normalized

        frame_paths = (frames_analysis or {}).get("frame_paths") or []
        return [FrameSample(path=str(path), timestamp_seconds=0.0) for path in frame_paths]
