"""Regression test for ERR-WS07-002.

The auditor found that `_run_remote` (the golden-path remote publish entry
point wired to `publish-local` / `resume-run` / the Makefile) went straight
from thumbnail verification to `update_video_privacy(video_id, "public")`
with no processing-wait/poll step at all — unlike `PublishVideoUseCase`,
which correctly stays PRIVATE when YouTube processing fails (FIX 12).

This test drives the REAL `_run_remote` production entrypoint (not a copy)
with a fake YouTube client whose `get_video_status` always reports
`processing_status="failed"`, and asserts the video is never made public.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from src.interfaces.cli.pipeline_commands import (
    PipelineRunStore,
    _manifest_sha256,
    _publication_manifest,
    _run_remote,
)


def _approve_test_store(store: PipelineRunStore, tmp_path) -> None:
    rendered = tmp_path / "final.mp4"
    thumbnail = tmp_path / "thumb.jpg"
    rendered.write_bytes(b"real-video-test-fixture")
    thumbnail.write_bytes(b"real-thumbnail-test-fixture")
    store.put("rendered_file", str(rendered))
    store.put("thumbnail_winner", str(thumbnail))
    # This suite exercises the WAIT_PROCESSING gate; give the run a passing
    # publication score so the (separately tested) SCORE_GATE lets it through.
    store.put("publication_score", 95.0)
    store.put(
        "publication_score_breakdown",
        {"score": 95.0, "threshold": 70, "passes": True, "breakdown": {}, "weakest_components": []},
    )
    manifest = _publication_manifest(store)
    manifest_hash = _manifest_sha256(manifest)
    store.put("publication_manifest", manifest)
    store.put("publication_manifest_sha256", manifest_hash)
    store.state["approval"] = {
        "approved": True,
        "approved_by": "test",
        "manifest_sha256": manifest_hash,
    }
    store.save()


class _FakeYouTubeClient:
    """Minimal fake mirroring the YouTubeClient methods _run_remote calls."""

    def __init__(self, video_id: str, title: str):
        self.video_id = video_id
        self.title = title
        self.privacy_status = "private"
        self.update_video_privacy_calls: list[str] = []

    async def upload_video(self, **kwargs: Any) -> str:
        return self.video_id

    async def get_video_details(self, video_id: str) -> dict[str, Any]:
        return {
            "title": self.title,
            "thumbnails": {"default": {"url": "https://fake/thumb.jpg"}},
            "view_count": 0,
            "like_count": 0,
            "comment_count": 0,
            "privacy_status": self.privacy_status,
        }

    async def get_video_status(self, video_id: str) -> dict[str, Any]:
        return {
            "privacy_status": self.privacy_status,
            "upload_status": "processed",
            # Processing failed -> must never be allowed to go public.
            "processing_status": "failed",
            "failure_reason": "transcode_error",
        }

    async def set_thumbnail(self, video_id: str, image_path: str) -> dict[str, Any]:
        return {}

    async def update_video_metadata(
        self,
        video_id: str,
        title: str,
        description: str,
        tags: list[str],
    ) -> dict[str, Any]:
        self.title = title
        return {
            "video_id": video_id,
            "title": title,
            "description": description,
            "tags": tags,
        }

    async def update_video_privacy(self, video_id: str, privacy_status: str) -> dict[str, Any]:
        self.update_video_privacy_calls.append(privacy_status)
        self.privacy_status = privacy_status
        return {}


@pytest.mark.asyncio
async def test_run_remote_blocks_public_when_processing_failed(tmp_path, monkeypatch):
    """ERR-WS07-002 regression: processing_status=failed must keep the video
    PRIVATE, even though the run requested final_privacy=public."""
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))

    run_id = "err-ws07-002"
    store = PipelineRunStore(run_id)
    store.state.update(
        {
            "input": "irrelevant.mp4",
            "final_privacy": "public",  # operator requested PUBLIC
            "approval": {"approved": False},
        }
    )
    store.put("final_title", "Test Title")
    store.put("final_description", "Test Description")
    store.put("final_tags", ["test"])
    _approve_test_store(store, tmp_path)
    store.mark("READY_FOR_REVIEW", "DONE")
    store.mark("APPROVED", "DONE", approved_by="test")

    fake_client = _FakeYouTubeClient(video_id="yt_fake_123", title="Test Title")

    with (
        patch(
            "src.infrastructure.youtube.youtube_oauth.YouTubeOAuthClient"
        ) as mock_oauth_cls,
        patch("src.infrastructure.youtube.youtube_client.YouTubeClient") as mock_yt_cls,
        patch("src.interfaces.cli.main._has_write_scope", return_value=True),
        patch("src.interfaces.cli.main.get_secret_provider", return_value=object()),
    ):
        mock_oauth_instance = mock_oauth_cls.return_value
        mock_oauth_instance.get_authenticated_service = AsyncMock(return_value=object())
        mock_yt_cls.return_value = fake_client

        result_store = await _run_remote(run_id)

    # The core assertion: update_video_privacy("public") must NEVER be called.
    assert "public" not in fake_client.update_video_privacy_calls
    assert fake_client.privacy_status == "private"

    # The pipeline must record that processing failed and privacy was forced
    # back to private instead of silently publishing.
    assert result_store.step_status("WAIT_PROCESSING") == "FAILED"
    assert result_store.state["final_privacy"] == "private"
    assert result_store.step_status("PUBLISH") == "SKIPPED"

    # VERIFY_PUBLIC should pass because it now expects "private" and the
    # remote video is indeed still private.
    assert result_store.step_status("VERIFY_PUBLIC") == "DONE"


@pytest.mark.asyncio
async def test_run_remote_allows_public_when_processing_succeeded(tmp_path, monkeypatch):
    """Sanity check: when processing succeeds, public IS applied."""
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))

    run_id = "err-ws07-002-ok"
    store = PipelineRunStore(run_id)
    store.state.update(
        {
            "input": "irrelevant.mp4",
            "final_privacy": "public",
            "approval": {"approved": False},
        }
    )
    store.put("final_title", "Test Title")
    store.put("final_description", "Test Description")
    store.put("final_tags", ["test"])
    _approve_test_store(store, tmp_path)
    store.mark("READY_FOR_REVIEW", "DONE")
    store.mark("APPROVED", "DONE", approved_by="test")

    fake_client = _FakeYouTubeClient(video_id="yt_fake_456", title="Test Title")

    async def _succeeding_get_video_status(video_id: str) -> dict[str, Any]:
        return {
            "privacy_status": fake_client.privacy_status,
            "upload_status": "processed",
            "processing_status": "succeeded",
            "failure_reason": None,
        }

    fake_client.get_video_status = _succeeding_get_video_status  # type: ignore[method-assign]

    with (
        patch(
            "src.infrastructure.youtube.youtube_oauth.YouTubeOAuthClient"
        ) as mock_oauth_cls,
        patch("src.infrastructure.youtube.youtube_client.YouTubeClient") as mock_yt_cls,
        patch("src.interfaces.cli.main._has_write_scope", return_value=True),
        patch("src.interfaces.cli.main.get_secret_provider", return_value=object()),
    ):
        mock_oauth_instance = mock_oauth_cls.return_value
        mock_oauth_instance.get_authenticated_service = AsyncMock(return_value=object())
        mock_yt_cls.return_value = fake_client

        result_store = await _run_remote(run_id)

    assert fake_client.update_video_privacy_calls == ["public"]
    assert fake_client.privacy_status == "public"
    assert result_store.step_status("WAIT_PROCESSING") == "DONE"
    assert result_store.step_status("PUBLISH") == "DONE"


@pytest.mark.asyncio
async def test_run_remote_blocks_artifact_mutation_after_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    store = PipelineRunStore("manifest-mutation")
    store.state.update({"final_privacy": "public"})
    store.put("final_title", "Approved title")
    store.put("final_description", "Approved description")
    store.put("final_tags", ["approved"])
    _approve_test_store(store, tmp_path)
    store.mark("READY_FOR_REVIEW", "DONE")
    store.mark("APPROVED", "DONE")

    (tmp_path / "final.mp4").write_bytes(b"mutated-after-human-approval")

    with pytest.raises(Exception, match="manifest changed"):
        await _run_remote("manifest-mutation")
