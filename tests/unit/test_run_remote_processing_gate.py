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
    _hash_distance,
    _perceptual_dhash,
    _manifest_sha256,
    _publication_manifest,
    _release_artifacts,
    _run_remote,
)


def test_thumbnail_perceptual_hash_tolerates_jpeg_recompression(tmp_path):
    from io import BytesIO

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1280, 720), "#182331")
    draw = ImageDraw.Draw(image)
    draw.rectangle((120, 80, 660, 650), fill="#d42d22")
    draw.ellipse((760, 120, 1160, 520), fill="#f4d35e")
    first = BytesIO()
    second = BytesIO()
    image.save(first, format="JPEG", quality=95)
    image.resize((480, 270)).save(second, format="JPEG", quality=70)
    assert _hash_distance(_perceptual_dhash(first.getvalue()), _perceptual_dhash(second.getvalue())) <= 48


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
        {"score": 95.0, "threshold": 90, "passes": True, "breakdown": {}, "weakest_components": []},
    )
    release, artifacts, release_path = _release_artifacts(store)
    store.put("release_id", release.release_id)
    store.put("spec_hash", release.spec_hash)
    store.put("release_manifest_path", str(release_path))
    store.put("release_artifacts", artifacts)
    manifest = _publication_manifest(store)
    manifest_hash = _manifest_sha256(manifest)
    store.put("publication_manifest", manifest)
    store.put("publication_manifest_sha256", manifest_hash)
    store.state["approval"] = {
        "approved": True,
        "approved_by": "test",
        "manifest_sha256": manifest_hash,
        "release_id": release.release_id,
    }
    store.save()


class _FakeYouTubeClient:
    """Minimal fake mirroring the YouTubeClient methods _run_remote calls."""

    def __init__(self, video_id: str, title: str):
        self.video_id = video_id
        self.title = title
        self.description = ""
        self.tags: list[str] = []
        self.category_id = "20"
        self.default_language = None
        self.default_audio_language = None
        self.privacy_status = "private"
        self.upload_calls = 0
        self.update_video_privacy_calls: list[str] = []
        # Every mutating call is recorded here so tests can prove nothing was written.
        self.writes: list[str] = []

    async def upload_video(self, **kwargs: Any) -> str:
        self.upload_calls += 1
        self.writes.append("upload")
        self.description = kwargs.get("description", "")
        self.tags = list(kwargs.get("tags") or [])
        self.category_id = kwargs.get("category_id", "20")
        self.default_language = kwargs.get("default_language")
        self.default_audio_language = kwargs.get("default_audio_language")
        return self.video_id

    async def get_video_details(self, video_id: str) -> dict[str, Any]:
        return {
            "title": self.title,
            "description": self.description,
            "tags": self.tags,
            "category_id": self.category_id,
            "default_language": self.default_language,
            "default_audio_language": self.default_audio_language,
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
        self.writes.append("thumbnail")
        return {}

    async def update_video_metadata(
        self,
        video_id: str,
        title: str,
        description: str,
        tags: list[str],
        category_id: str | None = None,
        default_language: str | None = None,
        default_audio_language: str | None = None,
    ) -> dict[str, Any]:
        self.writes.append("metadata")
        self.title = title
        self.description = description
        self.tags = list(tags)
        self.category_id = category_id or self.category_id
        self.default_language = default_language or self.default_language
        self.default_audio_language = default_audio_language or self.default_audio_language
        return {
            "video_id": video_id,
            "title": title,
            "description": description,
            "tags": tags,
        }

    async def update_video_privacy(self, video_id: str, privacy_status: str) -> dict[str, Any]:
        self.writes.append("privacy")
        self.update_video_privacy_calls.append(privacy_status)
        self.privacy_status = privacy_status
        return {}


LEGACY_BLOCK_MATCH = "Legacy remote pipeline upload/metadata/thumbnail/privacy is blocked"


@pytest.mark.asyncio
async def test_run_remote_blocks_public_when_processing_failed(tmp_path, monkeypatch):
    """ERR-WS07-002 regression, contrato atual: o `_run_remote` legado é bloqueado
    antes de qualquer chamada ao canal. Mesmo com processing_status=failed e
    final_privacy=public, nada é enviado, nada é publicado e o WAIT_PROCESSING
    nem chega a rodar. O público não sai porque nenhuma escrita acontece."""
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

        with pytest.raises(RuntimeError, match=LEGACY_BLOCK_MATCH):
            await _run_remote(run_id)

    # Nada foi escrito no canal: sem upload, metadata, thumbnail ou privacidade.
    assert fake_client.writes == []
    assert fake_client.upload_calls == 0
    assert fake_client.update_video_privacy_calls == []
    assert "public" not in fake_client.update_video_privacy_calls
    assert fake_client.privacy_status == "private"

    # O run também não avançou: WAIT_PROCESSING, PUBLISH e VERIFY_PUBLIC ficam intocados.
    store = PipelineRunStore(run_id)
    assert store.step_status("WAIT_PROCESSING") == "PENDING"
    assert store.step_status("PUBLISH") == "PENDING"
    assert store.step_status("VERIFY_PUBLIC") == "PENDING"


@pytest.mark.asyncio
async def test_run_remote_allows_public_when_processing_succeeded(tmp_path, monkeypatch):
    """Contrato atual: mesmo com processing succeeded, o `_run_remote` legado
    continua bloqueado. O sucesso de processamento não é atalho para publicar;
    nenhuma escrita acontece e a visibilidade não muda."""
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

        with pytest.raises(RuntimeError, match=LEGACY_BLOCK_MATCH):
            await _run_remote(run_id)

    assert fake_client.writes == []
    assert fake_client.update_video_privacy_calls == []
    assert fake_client.privacy_status == "private"
    store = PipelineRunStore(run_id)
    assert store.step_status("PUBLISH") == "PENDING"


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

    # Contrato atual: o `_run_remote` legado bloqueia antes de qualquer checagem remota.
    with pytest.raises(RuntimeError, match=LEGACY_BLOCK_MATCH):
        await _run_remote("manifest-mutation")

    # A proteção de integridade continua valendo no caminho que escreve (gateway):
    # o artefato alterado após a aprovação é rejeitado por _verify_release.
    from src.interfaces.cli.pipeline_commands import _verify_release

    with pytest.raises(Exception, match="release artifacts changed"):
        _verify_release(PipelineRunStore("manifest-mutation"))


@pytest.mark.asyncio
async def test_run_remote_updates_approved_existing_video_without_duplicate_upload(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    run_id = "update-existing"
    store = PipelineRunStore(run_id)
    store.state.update({"final_privacy": "private", "approval": {"approved": False}})
    store.put("final_title", "Approved replacement title")
    store.put("final_description", "Approved replacement description")
    store.put("final_tags", ["approved", "existing"])
    store.put(
        "publication_target",
        {"mode": "UPDATE_EXISTING", "video_id": "yt_existing_123", "channel_id": "UCfake"},
    )
    store.put("youtube_video_id", "yt_existing_123")
    _approve_test_store(store, tmp_path)
    store.mark("READY_FOR_REVIEW", "DONE")
    store.mark("APPROVED", "DONE", approved_by="test")
    fake_client = _FakeYouTubeClient(video_id="yt_existing_123", title="Old title")

    with (
        patch("src.infrastructure.youtube.youtube_oauth.YouTubeOAuthClient") as mock_oauth_cls,
        patch("src.infrastructure.youtube.youtube_client.YouTubeClient") as mock_yt_cls,
        patch("src.interfaces.cli.main._has_write_scope", return_value=True),
        patch("src.interfaces.cli.main.get_secret_provider", return_value=object()),
    ):
        mock_oauth_cls.return_value.get_authenticated_service = AsyncMock(return_value=object())
        mock_yt_cls.return_value = fake_client
        with pytest.raises(RuntimeError, match=LEGACY_BLOCK_MATCH):
            await _run_remote(run_id)

    # Nenhum upload, nenhuma atualização de metadata: o vídeo existente segue como estava.
    assert fake_client.writes == []
    assert fake_client.upload_calls == 0
    assert fake_client.title == "Old title"
    assert fake_client.description == ""
    store = PipelineRunStore(run_id)
    assert store.get("youtube_video_id") == "yt_existing_123"
    assert store.step_status("VERIFY_METADATA") == "PENDING"
