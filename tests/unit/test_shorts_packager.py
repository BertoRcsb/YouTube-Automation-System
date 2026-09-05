"""Tests for ShortsPackager: caption building and clip packaging with manifests."""

import json
import pytest
from pathlib import Path

from src.application.services.knowledge_base import KnowledgeBase
from src.application.services.shorts_packager import ShortsPackager, build_caption


class TestBuildCaption:
    """Test build_caption function."""

    def test_caption_hook_truncation(self):
        """Hook is truncated to caption_visible_chars with '...' suffix."""
        content_identity = {"game": "Arma Reforger", "subject": "Long mission description " * 5}
        platform_spec = {"caption_visible_chars": 20, "hashtags_min": 2, "hashtags_max": 3}
        hashtag_seeds = ["arma", "milsim"]

        caption = build_caption(content_identity, platform_spec, hashtag_seeds)
        lines = caption.split("\n")

        # Line 1 is hook
        hook_line = lines[0]
        assert len(hook_line) <= 20
        assert hook_line.endswith("...")
        assert hook_line == lines[0]

    def test_caption_hashtag_count_respects_max(self):
        """Hashtags respect hashtags_max limit."""
        content_identity = {"game": "Battlefield", "subject": "Squad gameplay"}
        platform_spec = {"caption_visible_chars": 100, "hashtags_min": 2, "hashtags_max": 3}
        hashtag_seeds = ["bf", "fps", "gaming", "esports", "competitive"]

        caption = build_caption(content_identity, platform_spec, hashtag_seeds)
        lines = caption.split("\n")

        # Last line contains hashtags
        hashtags_line = lines[-1]
        hashtag_list = hashtags_line.split()

        # Should have at most 3 hashtags (including game hashtag if added)
        assert len(hashtag_list) <= 3
        assert all(tag.startswith("#") for tag in hashtag_list)

    def test_caption_game_hashtag_included(self):
        """Game name is included as a hashtag."""
        content_identity = {"game": "Arma Reforger", "subject": "Combat"}
        platform_spec = {"caption_visible_chars": 100, "hashtags_min": 2, "hashtags_max": 5}
        hashtag_seeds = ["milsim"]

        caption = build_caption(content_identity, platform_spec, hashtag_seeds)
        hashtags_line = caption.split("\n")[-1]

        # Game hashtag should be present (normalized: lowercase, no spaces)
        assert "#armareforger" in hashtags_line.lower()

    def test_caption_removes_duplicate_hashtags(self):
        """Duplicate hashtags are removed."""
        content_identity = {"game": "Arma", "subject": "Gameplay"}
        platform_spec = {"caption_visible_chars": 100, "hashtags_min": 1, "hashtags_max": 10}
        hashtag_seeds = ["arma", "gaming", "arma"]  # Duplicate

        caption = build_caption(content_identity, platform_spec, hashtag_seeds)
        hashtags_line = caption.split("\n")[-1]
        hashtag_list = hashtags_line.split()

        # Count occurrences of #arma
        arma_count = sum(1 for tag in hashtag_list if tag.lower() == "#arma")
        assert arma_count == 1

    def test_caption_fallback_to_game_when_subject_empty(self):
        """Hook falls back to game when subject is empty."""
        content_identity = {"game": "Battlefield", "subject": ""}
        platform_spec = {"caption_visible_chars": 100, "hashtags_min": 2, "hashtags_max": 3}
        hashtag_seeds = ["bf"]

        caption = build_caption(content_identity, platform_spec, hashtag_seeds)
        hook_line = caption.split("\n")[0]

        assert hook_line == "Battlefield"

    def test_caption_fallback_to_gameplay_when_no_game_subject(self):
        """Hook falls back to 'Gameplay' when both game and subject are empty."""
        content_identity = {"game": "", "subject": ""}
        platform_spec = {"caption_visible_chars": 100, "hashtags_min": 1, "hashtags_max": 3}
        hashtag_seeds = ["gaming"]

        caption = build_caption(content_identity, platform_spec, hashtag_seeds)
        hook_line = caption.split("\n")[0]

        assert hook_line == "Gameplay"

    def test_caption_blank_line_between_hook_and_hashtags(self):
        """Caption has blank line between hook and hashtags."""
        content_identity = {"game": "Arma", "subject": "Combat"}
        platform_spec = {"caption_visible_chars": 100, "hashtags_min": 1, "hashtags_max": 3}
        hashtag_seeds = ["arma"]

        caption = build_caption(content_identity, platform_spec, hashtag_seeds)
        lines = caption.split("\n")

        # Line 0: hook, Line 1: blank, Line 2+: hashtags
        assert len(lines) >= 3
        assert lines[1] == ""


class TestShortsPackager:
    """Test ShortsPackager class."""

    def test_package_creates_directory_structure(self, tmp_path):
        """Package creates {storage}/shorts/{video_id}/{platform}/ directory."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        clips = [
            {
                "start": 0.0,
                "end": 15.0,
                "signal_type": "engagement",
                "confidence": 0.9,
                "source": "value_signal",
            }
        ]
        content_identity = {"game": "Arma", "subject": "Gameplay"}

        packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        expected_dir = tmp_path / "shorts" / "test_video" / "tiktok"
        assert expected_dir.exists()

    def test_package_creates_caption_files_with_correct_naming(self, tmp_path):
        """Caption files are named clip_00.caption.txt, clip_01.caption.txt, etc."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        clips = [
            {
                "start": 0.0,
                "end": 15.0,
                "signal_type": "engagement",
                "confidence": 0.9,
                "source": "value_signal",
            },
            {
                "start": 20.0,
                "end": 35.0,
                "signal_type": "action",
                "confidence": 0.85,
                "source": "value_signal",
            },
        ]
        content_identity = {"game": "Arma", "subject": "Combat"}

        packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        base_dir = tmp_path / "shorts" / "test_video" / "tiktok"
        assert (base_dir / "clip_00.caption.txt").exists()
        assert (base_dir / "clip_01.caption.txt").exists()

    def test_package_creates_manifest_json(self, tmp_path):
        """Package creates manifest.json with correct structure."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        clips = [
            {
                "start": 0.0,
                "end": 15.0,
                "signal_type": "engagement",
                "confidence": 0.9,
                "source": "value_signal",
            }
        ]
        content_identity = {"game": "Arma", "subject": "Gameplay"}

        manifest = packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        # Check return value
        assert manifest["video_id"] == "test_video"
        assert manifest["run_id"] == "test_run"
        assert manifest["platform"] == "tiktok"
        assert len(manifest["clips"]) == 1

        # Check file exists
        manifest_file = tmp_path / "shorts" / "test_video" / "tiktok" / "manifest.json"
        assert manifest_file.exists()

        # Check file contents
        file_content = json.loads(manifest_file.read_text(encoding="utf-8"))
        assert file_content == manifest

    def test_manifest_clip_fields(self, tmp_path):
        """Manifest clips have all required fields."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        clips = [
            {
                "start": 5.5,
                "end": 20.5,
                "signal_type": "engagement",
                "confidence": 0.92,
                "source": "value_signal",
            }
        ]
        content_identity = {"game": "Arma", "subject": "Combat"}

        manifest = packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        clip = manifest["clips"][0]
        assert clip["index"] == 0
        assert clip["start"] == 5.5
        assert clip["end"] == 20.5
        assert clip["signal_type"] == "engagement"
        assert clip["confidence"] == 0.92
        assert clip["source"] == "value_signal"
        assert "caption_path" in clip
        assert "dry_run" in clip
        assert "checksum" in clip

    def test_manifest_dry_run_true_when_no_render_result(self, tmp_path):
        """dry_run is True when render_result is not present."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        clips = [
            {
                "start": 0.0,
                "end": 15.0,
                "signal_type": "engagement",
                "confidence": 0.9,
                "source": "value_signal",
            }
        ]
        content_identity = {"game": "Arma", "subject": "Gameplay"}

        manifest = packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        clip = manifest["clips"][0]
        assert clip["dry_run"] is True
        assert clip["checksum"] is None

    def test_manifest_dry_run_false_with_render_result(self, tmp_path):
        """dry_run reflects render_result.dry_run when present."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        render_result = {
            "dry_run": False,
            "checksum": "abc123def456",
        }
        clips = [
            {
                "start": 0.0,
                "end": 15.0,
                "signal_type": "engagement",
                "confidence": 0.9,
                "source": "value_signal",
                "render_result": render_result,
            }
        ]
        content_identity = {"game": "Arma", "subject": "Gameplay"}

        manifest = packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        clip = manifest["clips"][0]
        assert clip["dry_run"] is False
        assert clip["checksum"] == "abc123def456"

    def test_manifest_multiple_clips_indexed_correctly(self, tmp_path):
        """Multiple clips are indexed 0, 1, 2... in manifest."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        clips = [
            {
                "start": 0.0,
                "end": 15.0,
                "signal_type": "engagement",
                "confidence": 0.9,
                "source": "value_signal",
            },
            {
                "start": 20.0,
                "end": 35.0,
                "signal_type": "action",
                "confidence": 0.85,
                "source": "value_signal",
            },
            {
                "start": 40.0,
                "end": 55.0,
                "signal_type": "engagement",
                "confidence": 0.88,
                "source": "key_moment",
            },
        ]
        content_identity = {"game": "Arma", "subject": "Gameplay"}

        manifest = packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        assert len(manifest["clips"]) == 3
        for i, clip in enumerate(manifest["clips"]):
            assert clip["index"] == i

    def test_caption_file_content_includes_hashtags(self, tmp_path):
        """Caption file contains hook and hashtags from platform spec."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        clips = [
            {
                "start": 0.0,
                "end": 15.0,
                "signal_type": "engagement",
                "confidence": 0.9,
                "source": "value_signal",
            }
        ]
        content_identity = {"game": "Arma Reforger", "subject": "Combat mission"}

        packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        caption_file = tmp_path / "shorts" / "test_video" / "tiktok" / "clip_00.caption.txt"
        content = caption_file.read_text(encoding="utf-8")

        # Content should include hook
        assert "Combat mission" in content
        # Content should include hashtags (at least one)
        assert "#" in content

    def test_package_platform_specific_specs_used(self, tmp_path):
        """Package uses platform-specific hashtags_max from knowledge base."""
        packager = ShortsPackager(knowledge_base=KnowledgeBase.load())
        clips = [
            {
                "start": 0.0,
                "end": 15.0,
                "signal_type": "engagement",
                "confidence": 0.9,
                "source": "value_signal",
            }
        ]
        content_identity = {"game": "Arma", "subject": "Gameplay"}

        # TikTok has hashtags_max: 5, Reels has hashtags_max: 8
        manifest_tiktok = packager.package(
            video_id="test_video",
            run_id="test_run",
            platform="tiktok",
            clips=clips,
            content_identity=content_identity,
            storage_path=str(tmp_path),
        )

        caption_file_tiktok = (
            tmp_path / "shorts" / "test_video" / "tiktok" / "clip_00.caption.txt"
        )
        caption_content = caption_file_tiktok.read_text(encoding="utf-8")

        # Hashtags should respect tiktok's max (5)
        hashtags_line = caption_content.split("\n")[-1]
        hashtag_list = hashtags_line.split()
        assert len(hashtag_list) <= 5
