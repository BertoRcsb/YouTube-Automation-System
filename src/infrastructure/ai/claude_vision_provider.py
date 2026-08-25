"""Claude Vision-based video content analyzer using Anthropic API."""

import asyncio
import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anthropic
import structlog

from src.application.ports.ai_provider import AiProvider, VideoAnalysisResult
from src.application.ports.secret_provider import SecretProvider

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

        frame_paths = frames_analysis.get("frame_paths", [])
        video_duration = metadata.get("video_duration_seconds", 0)

        if not frame_paths:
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
            all_key_moments = []
            engagement_scores = []

            for batch_start in range(0, len(frame_paths), self.max_frames_per_batch):
                batch_end = min(batch_start + self.max_frames_per_batch, len(frame_paths))
                batch_paths = frame_paths[batch_start:batch_end]

                logger.info(
                    "analyze_frame_batch",
                    batch_start=batch_start,
                    batch_end=batch_end,
                    total_frames=len(frame_paths),
                )

                result = await self._analyze_frame_batch(
                    client,
                    batch_paths,
                    transcript,
                    metadata,
                    video_duration,
                    batch_start,
                )

                if result:
                    all_scenes.extend(result.get("scenes", []))
                    all_key_moments.extend(result.get("key_moments", []))
                    engagement_scores.append(result.get("engagement_score", 0.5))

            # Aggregate results
            avg_engagement = (
                sum(engagement_scores) / len(engagement_scores)
                if engagement_scores
                else 0.5
            )

            # Derive pacing issues from scene gaps or low-engagement scenes
            pacing_issues = [
                {
                    "start": scene.get("start_seconds", 0),
                    "end": scene.get("end_seconds", 10),
                    "reason": "Low engagement or downtime detected",
                }
                for scene in all_scenes
                if scene.get("tension_score", 0.5) < 0.3
            ]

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
            )

        except anthropic.RateLimitError as exc:
            logger.warning("claude_rate_limit", retry_after_seconds=exc.retry_after)
            raise TransientProviderError(f"Claude API rate limit: {exc}") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                logger.warning("claude_api_error_transient", status=exc.status_code)
                raise TransientProviderError(f"Claude API error: {exc}") from exc
            logger.error("claude_api_error_permanent", status=exc.status_code)
            raise ProviderCapabilityError(f"Claude API error: {exc}") from exc

    async def _analyze_frame_batch(
        self,
        client: anthropic.Anthropic,
        frame_paths: list[str],
        transcript: str,
        metadata: dict[str, Any],
        video_duration: float,
        batch_offset_frame_index: int,
    ) -> dict[str, Any] | None:
        """Analyze a single batch of frames using Claude Vision."""
        # Convert frames to base64 content
        frame_contents = []
        for path in frame_paths:
            try:
                frame_path = Path(path)
                if not frame_path.exists():
                    logger.warning("frame_file_not_found", path=path)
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
                logger.warning("frame_read_error", path=path, error=str(exc))
                continue

        if not frame_contents:
            logger.warning("no_valid_frames_in_batch")
            return None

        # Build analysis prompt
        title = metadata.get("title", "Untitled Video")
        game = metadata.get("game", "Unknown Game")
        frames_per_second = metadata.get("fps", 30)
        frame_interval_seconds = 5.0  # Matches FFMpegProcessor.extract_frames default

        prompt = f"""Analyze this video game footage and provide a detailed breakdown.

Video Information:
- Title: {title}
- Game: {game}
- Duration: ~{video_duration:.0f} seconds ({video_duration/60:.1f} minutes)
- FPS: {frames_per_second}
- Frames shown: Every {frame_interval_seconds} seconds (frame index {batch_offset_frame_index * frame_interval_seconds:.0f}s to {(batch_offset_frame_index + len(frame_contents)) * frame_interval_seconds:.0f}s)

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
  "recommendations": [<string>, ...]
}}"""

        # Call Claude with vision capability
        try:
            message = client.messages.create(
                model=self.model,
                max_tokens=2000,
                messages=[
                    {
                        "role": "user",
                        "content": frame_contents
                        + [
                            {
                                "type": "text",
                                "text": prompt,
                            }
                        ],
                    }
                ],
            )

            # Extract and parse JSON response
            response_text = message.content[0].text
            json_start = response_text.find("{")
            json_end = response_text.rfind("}") + 1

            if json_start == -1 or json_end <= json_start:
                logger.warning("no_json_in_response", response=response_text[:200])
                return None

            result = json.loads(response_text[json_start:json_end])

            # Adjust timestamps based on batch offset
            for scene in result.get("scenes", []):
                scene["start_seconds"] = int(
                    batch_offset_frame_index * frame_interval_seconds
                    + scene.get("start_seconds", 0)
                )
                scene["end_seconds"] = int(
                    batch_offset_frame_index * frame_interval_seconds
                    + scene.get("end_seconds", 5)
                )

            for moment in result.get("key_moments", []):
                moment["timestamp_seconds"] = int(
                    batch_offset_frame_index * frame_interval_seconds
                    + moment.get("timestamp_seconds", 0)
                )

            logger.info("frame_batch_analyzed", scenes=len(result.get("scenes", [])))
            return result

        except json.JSONDecodeError as exc:
            logger.warning("json_parse_error", error=str(exc))
            return None
        except anthropic.APIError as exc:
            logger.error("claude_batch_error", error=str(exc))
            raise


# Import after defining class to avoid circular imports
from src.application.ports.video_understanding_provider import (
    ProviderCapabilityError,
    TransientProviderError,
)
