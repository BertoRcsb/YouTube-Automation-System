"""Package generated shorts clips with platform-specific captions and metadata manifests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.application.services.knowledge_base import KnowledgeBase


def build_caption(
    content_identity: dict,
    platform_spec: dict,
    hashtag_seeds: list[str],
) -> str:
    """Build a platform-specific caption for a short.

    Args:
        content_identity: Dict with keys like "game", "subject", "content_type"
        platform_spec: Dict with keys like "caption_visible_chars", "hashtags_min", "hashtags_max"
        hashtag_seeds: List of hashtag seed strings (without #)

    Returns:
        Caption string formatted as:
        Line 1: Hook (truncated to caption_visible_chars with ... if needed)
        Line 2: Blank
        Line 3+: Hashtags (respecting min/max from platform_spec)
    """
    caption_visible_chars = platform_spec.get("caption_visible_chars", 100)
    hashtags_min = platform_spec.get("hashtags_min", 3)
    hashtags_max = platform_spec.get("hashtags_max", 5)

    # Line 1: Hook
    hook = content_identity.get("subject") or content_identity.get("game") or "Gameplay"
    if len(hook) > caption_visible_chars:
        hook = hook[: caption_visible_chars - 3] + "..."
    line1 = hook

    # Prepare hashtags
    game = content_identity.get("game", "")
    game_hashtag = game.lower().replace(" ", "") if game else ""

    # Combine seeds and game hashtag, removing duplicates
    all_hashtags = list(dict.fromkeys(hashtag_seeds + ([game_hashtag] if game_hashtag else [])))

    # Filter to within min/max range (cut if exceeding max, no padding if below min)
    hashtags_to_use = all_hashtags[: hashtags_max] if len(all_hashtags) > hashtags_max else all_hashtags
    hashtags_str = " ".join(f"#{tag}" for tag in hashtags_to_use)

    # Line 2 blank, Line 3+: hashtags
    return f"{line1}\n\n{hashtags_str}"


class ShortsPackager:
    """Package shorts clips with platform-specific captions and manifest."""

    def __init__(self, knowledge_base: KnowledgeBase | None = None) -> None:
        """Initialize the packager.

        Args:
            knowledge_base: KnowledgeBase instance (loads from config if None)
        """
        self.knowledge_base = knowledge_base or KnowledgeBase.load()

    def package(
        self,
        video_id: str,
        run_id: str,
        platform: str,
        clips: list[dict],
        content_identity: dict,
        storage_path: str = "./storage",
    ) -> dict:
        """Package clips for a platform with captions and manifest.

        Args:
            video_id: Video identifier
            run_id: Pipeline run identifier
            platform: Platform name (e.g., "tiktok", "reels")
            clips: List of clip dicts with keys:
                - start: float
                - end: float
                - signal_type: str or None
                - confidence: float
                - source: str
                - render_result: dict (optional, if already rendered)
            content_identity: Dict with "game", "subject", "content_type" etc.
            storage_path: Base storage path

        Returns:
            Manifest dict with structure:
            {
                "video_id": str,
                "run_id": str,
                "platform": str,
                "clips": [
                    {
                        "index": int,
                        "start": float,
                        "end": float,
                        "signal_type": str or None,
                        "confidence": float,
                        "source": str,
                        "caption_path": str,
                        "dry_run": bool,
                        "checksum": str or None
                    },
                    ...
                ]
            }
        """
        platform_spec = self.knowledge_base.platform_spec(platform)
        hashtag_seeds = self.knowledge_base.niche_hints(content_identity.get("game", "")).get(
            "hashtag_seeds", []
        )

        # Create storage directory
        storage_dir = Path(storage_path) / "shorts" / video_id / platform
        storage_dir.mkdir(parents=True, exist_ok=True)

        # Process each clip
        manifest_clips = []
        for i, clip in enumerate(clips):
            clip_index = f"{i:02d}"
            caption_path = storage_dir / f"clip_{clip_index}.caption.txt"

            # Build and write caption
            caption = build_caption(content_identity, platform_spec, hashtag_seeds)
            caption_path.write_text(caption, encoding="utf-8")

            # Determine render_result and dry_run status
            render_result = clip.get("render_result")
            dry_run = render_result is None or render_result.get("dry_run", True)
            checksum = None
            if render_result:
                checksum = render_result.get("checksum")

            # Add to manifest
            manifest_clips.append(
                {
                    "index": i,
                    "start": clip["start"],
                    "end": clip["end"],
                    "signal_type": clip.get("signal_type"),
                    "confidence": clip["confidence"],
                    "source": clip["source"],
                    "caption_path": str(caption_path),
                    "dry_run": dry_run,
                    "checksum": checksum,
                }
            )

        # Build and write manifest
        manifest = {
            "video_id": video_id,
            "run_id": run_id,
            "platform": platform,
            "clips": manifest_clips,
        }

        manifest_path = storage_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

        return manifest
