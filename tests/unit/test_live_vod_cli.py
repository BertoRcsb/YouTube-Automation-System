from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from click.testing import CliRunner

from src.interfaces.cli import live_commands, vod_commands

pytestmark = pytest.mark.unit


def _fake_video(video_id="v1"):
    return {
        "video_id": video_id,
        "title": "Live de Arma Reforger #12",
        "description": "desc original",
        "tags": ["arma"],
        "category_id": "20",
        "privacy_status": "public",
        "published_at": "2024-01-01T00:00:00Z",
        "thumbnails": {},
    }


def _fake_client():
    client = Mock()
    client.get_video_details = AsyncMock(return_value=_fake_video())
    client.list_live_broadcasts = AsyncMock(
        return_value=[
            {
                "broadcast_id": "v1",
                "title": "Live de Arma Reforger #12",
                "life_cycle_status": "live",
                "privacy_status": "public",
                "scheduled_start": "2024-01-01T00:00:00Z",
                "actual_start": "2024-01-01T00:05:00Z",
            }
        ]
    )
    client.update_video_metadata = AsyncMock()
    client.set_thumbnail = AsyncMock()
    client.add_to_playlist = AsyncMock()
    client.insert_comment = AsyncMock()
    client.insert_caption = AsyncMock()
    return client


def _write_live_research(path: Path) -> Path:
    payload = {
        "channel_id": "channel-1",
        "game": "Arma Reforger",
        "own_metrics": [{"name": "avg_views", "value": 1000}],
        "brazilian_references": [
            {
                "channel_id": f"br-channel-{index}",
                "video_id": f"br-video-{index}",
                "title": f"Arma Reforger BR {index}",
                "url": f"https://youtube.com/watch?v=br-video-{index}",
                "observed_at": "2026-11-12T20:00:00+00:00",
            }
            for index in range(10)
        ],
        "international_references": [
            {
                "channel_id": f"intl-channel-{index}",
                "video_id": f"intl-video-{index}",
                "title": f"Arma Reforger International {index}",
                "url": f"https://youtube.com/watch?v=intl-video-{index}",
                "observed_at": "2026-11-12T20:00:00+00:00",
            }
            for index in range(10)
        ],
        "provenance": [{"source": "youtube_data", "observed_at": "2026-11-12T20:00:00+00:00"}],
        "vidiq_used": False,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@dataclass
class _FakeStudioResult:
    selected_path: str = "/tmp/fake_thumb.jpg"
    selected_concept: str = "A"
    evaluation_payload: dict = field(default_factory=dict)
    pair_audit: dict = field(default_factory=dict)
    receipt_path: str = ""
    report_path: str = ""
    generation_mode: str = "CORE_FRAME_ONLY"
    costs: dict = field(default_factory=dict)
    candidates: list = field(default_factory=list)


def test_live_detect_prints_table_and_exits_0(monkeypatch):
    client = _fake_client()
    monkeypatch.setattr(
        live_commands, "_build_youtube_client_async", AsyncMock(return_value=client)
    )

    runner = CliRunner()
    result = runner.invoke(live_commands.live_detect_cmd, [])

    assert result.exit_code == 0, result.output
    assert "v1" in result.output
    assert "Live de Arma Reforger" in result.output


def test_live_prepare_active_writes_live_changeset(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    client = _fake_client()
    monkeypatch.setattr(
        live_commands, "_build_youtube_client_async", AsyncMock(return_value=client)
    )
    monkeypatch.setattr(live_commands, "_maybe_build_live_thumbnail", AsyncMock(return_value=None))
    monkeypatch.setattr(live_commands, "_score_title_optionally", AsyncMock(return_value=None))
    research_path = _write_live_research(tmp_path / "research.json")
    client.get_video_details = AsyncMock(return_value={**_fake_video(), "channel_id": "channel-1"})

    runner = CliRunner()
    result = runner.invoke(
        live_commands.live_prepare_cmd,
        [
            "--active",
            "--game",
            "arma reforger",
            "--hook",
            "Operação noturna",
            "--no-thumbnail",
            "--research",
            str(research_path),
        ],
    )

    assert result.exit_code == 0, result.output

    changeset_path = tmp_path / "storage" / "changesets" / "v1_changeset.json"
    assert changeset_path.exists()
    data = json.loads(changeset_path.read_text())
    assert data["kind"] == "live"
    assert data["state"] == "READY_FOR_REVIEW"
    assert data["evidence"]["brazilian_reference_count"] == 10
    assert data["evidence"]["international_reference_count"] == 10
    assert data["report"]["status"] == "READY_FOR_REVIEW"
    assert data["report"]["remote_write"] == "NOT_EXECUTED"
    assert data["report"]["identity_template"] == "NO_MATCHED_TEMPLATE"

    client.update_video_metadata.assert_not_called()
    client.set_thumbnail.assert_not_called()
    client.add_to_playlist.assert_not_called()
    client.insert_comment.assert_not_called()
    client.insert_caption.assert_not_called()


def test_live_learning_context_reads_persisted_ledgers(monkeypatch, tmp_path):
    from src.application.services.learning.ledger_store import record_observation

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    record_observation(
        "seo_packaging",
        "arma:live:title_ctr",
        value=0.04,
        source="youtube_analytics",
        evidence_id="prior-live-1",
        dimensions={"channel_id": "channel-1", "game": "Arma Reforger", "format": "live"},
    )

    context = live_commands._live_learning_context(game="Arma Reforger", channel_id="channel-1")

    assert context["seo_packaging"][0]["evidence_id"] == "prior-live-1"
    assert context["seo_packaging"][0]["value"] == 0.04


def test_live_prepare_accepts_reviewed_thumbnail_path(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    client = _fake_client()
    client.get_video_details = AsyncMock(return_value={**_fake_video(), "channel_id": "channel-1"})
    monkeypatch.setattr(
        live_commands, "_build_youtube_client_async", AsyncMock(return_value=client)
    )
    monkeypatch.setattr(live_commands, "_maybe_build_live_thumbnail", AsyncMock())
    monkeypatch.setattr(live_commands, "_score_title_optionally", AsyncMock(return_value=None))
    research_path = _write_live_research(tmp_path / "research.json")
    thumbnail_path = tmp_path / "reviewed.png"
    thumbnail_path.write_bytes(b"reviewed-thumbnail")

    result = CliRunner().invoke(
        live_commands.live_prepare_cmd,
        [
            "--active",
            "--game",
            "arma reforger",
            "--thumbnail-path",
            str(thumbnail_path),
            "--privacy",
            "public",
            "--research",
            str(research_path),
        ],
    )

    assert result.exit_code == 0, result.output
    data = json.loads((tmp_path / "storage/changesets/v1_changeset.json").read_text())
    assert data["after"]["thumbnail_path"] == str(thumbnail_path)
    assert data["after"]["thumbnail_sha256"]
    assert data["after"]["privacyStatus"] == "public"
    live_commands._maybe_build_live_thumbnail.assert_not_awaited()


def test_live_prepare_without_research_fails_closed(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    client = _fake_client()
    monkeypatch.setattr(
        live_commands, "_build_youtube_client_async", AsyncMock(return_value=client)
    )

    result = CliRunner().invoke(
        live_commands.live_prepare_cmd,
        ["--active", "--game", "arma reforger", "--no-thumbnail"],
    )

    assert result.exit_code != 0
    assert "--research" in result.output
    assert not (tmp_path / "storage" / "changesets" / "v1_changeset.json").exists()


def test_live_prepare_with_insufficient_research_fails_closed(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    client = _fake_client()
    client.get_video_details = AsyncMock(return_value={**_fake_video(), "channel_id": "channel-1"})
    monkeypatch.setattr(
        live_commands, "_build_youtube_client_async", AsyncMock(return_value=client)
    )
    research_path = _write_live_research(tmp_path / "research.json")
    payload = json.loads(research_path.read_text(encoding="utf-8"))
    payload["brazilian_references"] = payload["brazilian_references"][:2]
    research_path.write_text(json.dumps(payload), encoding="utf-8")

    result = CliRunner().invoke(
        live_commands.live_prepare_cmd,
        [
            "--active",
            "--game",
            "arma reforger",
            "--no-thumbnail",
            "--research",
            str(research_path),
        ],
    )

    assert result.exit_code != 0
    assert "LIVE_RESEARCH_INSUFFICIENT" in result.output
    assert "fewer than 10 Brazilian references" in result.output
    assert not (tmp_path / "storage" / "changesets" / "v1_changeset.json").exists()


def test_live_apply_without_yes_is_dry_run(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    result = runner.invoke(live_commands.live_apply_cmd, ["--broadcast-id", "v1"])

    assert result.exit_code == 0, result.output
    assert "approve v1" in result.output
    assert "publish v1" in result.output
    assert not (tmp_path / "storage").exists()


def test_vod_fetch_writes_manifest(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    def _fake_download(self, video_id, out_dir, *, max_height=1080):
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / "source.mp4"
        target.write_bytes(b"fake")
        return target

    from src.infrastructure.video.ytdlp_downloader import YtDlpDownloader

    monkeypatch.setattr(YtDlpDownloader, "download", _fake_download)

    runner = CliRunner()
    result = runner.invoke(vod_commands.vod_fetch_cmd, ["v1"])

    assert result.exit_code == 0, result.output
    manifest_path = tmp_path / "storage" / "incoming" / "vod" / "v1" / "manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text())
    assert manifest["video_id"] == "v1"
    assert "source.mp4" in manifest["path"]


def test_vod_prepare_missing_source_exits_1(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    result = runner.invoke(vod_commands.vod_prepare_cmd, ["v1"])
    assert result.exit_code == 1
    assert "vod fetch" in result.output


def test_vod_prepare_produces_vod_changeset(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    source_dir = tmp_path / "storage" / "incoming" / "vod" / "v1"
    source_dir.mkdir(parents=True)
    from src.infrastructure.video.synthetic_video_generator import generate_test_video

    try:
        generate_test_video(
            str(source_dir / "source.mp4"), duration_seconds=1.0, width=320, height=240
        )
    except Exception:
        (source_dir / "source.mp4").write_bytes(b"fake-video-bytes")

    client = _fake_client()
    monkeypatch.setattr(vod_commands, "_build_youtube_client_async", AsyncMock(return_value=client))

    async def _fake_proposal(video):
        return {
            "title_before": video["title"],
            "title_after": video["title"] + " (atualizado)",
            "description_before": video.get("description", ""),
            "description_after": "nova descricao",
            "tags_before": video.get("tags", []),
            "tags_after": ["novo"],
        }

    from src.application.services import optimization_flow

    monkeypatch.setattr(optimization_flow, "build_optimization_proposal", _fake_proposal)
    monkeypatch.setattr(vod_commands, "_maybe_build_vod_thumbnail", AsyncMock(return_value=None))

    runner = CliRunner()
    result = runner.invoke(vod_commands.vod_prepare_cmd, ["v1", "--no-thumbnail"])

    assert result.exit_code == 0, result.output
    changeset_path = tmp_path / "storage" / "changesets" / "v1_changeset.json"
    assert changeset_path.exists()
    data = json.loads(changeset_path.read_text())
    assert data["kind"] == "vod"

    client.update_video_metadata.assert_not_called()
    client.set_thumbnail.assert_not_called()


def test_live_prepare_with_session_id_transitions_to_ready_for_review(monkeypatch, tmp_path):
    """Test that live prepare --session-id transitions session to READY_FOR_REVIEW."""
    monkeypatch.chdir(tmp_path)
    client = _fake_client()
    monkeypatch.setattr(
        live_commands, "_build_youtube_client_async", AsyncMock(return_value=client)
    )
    monkeypatch.setattr(live_commands, "_maybe_build_live_thumbnail", AsyncMock(return_value=None))
    monkeypatch.setattr(live_commands, "_score_title_optionally", AsyncMock(return_value=None))
    research_path = _write_live_research(tmp_path / "research.json")
    client.get_video_details = AsyncMock(return_value={**_fake_video(), "channel_id": "channel-1"})

    # Create a session first
    from src.application.services.live_session import LiveSessionStore, SessionState

    store = LiveSessionStore()
    store.root = tmp_path / "storage" / "live_sessions"
    manifest = store.create(session_id="test-session", channel_id="channel-1", game="Arma Reforger")
    # Transition to PREPARED (default) -> READY_FOR_REVIEW is allowed
    assert manifest.state == SessionState.PREPARED

    runner = CliRunner()
    result = runner.invoke(
        live_commands.live_prepare_cmd,
        [
            "--active",
            "--game",
            "arma reforger",
            "--hook",
            "Test",
            "--no-thumbnail",
            "--research",
            str(research_path),
            "--session-id",
            "test-session",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "READY_FOR_REVIEW" in result.output

    # Verify session was transitioned
    updated = store.load("test-session")
    assert updated.state == SessionState.READY_FOR_REVIEW
    assert len(updated.events) > 0


def test_live_prepare_without_session_id_works_as_before(monkeypatch, tmp_path):
    """Test that live prepare still works without --session-id (backward compatibility)."""
    monkeypatch.chdir(tmp_path)
    client = _fake_client()
    monkeypatch.setattr(
        live_commands, "_build_youtube_client_async", AsyncMock(return_value=client)
    )
    monkeypatch.setattr(live_commands, "_maybe_build_live_thumbnail", AsyncMock(return_value=None))
    monkeypatch.setattr(live_commands, "_score_title_optionally", AsyncMock(return_value=None))
    research_path = _write_live_research(tmp_path / "research.json")
    client.get_video_details = AsyncMock(return_value={**_fake_video(), "channel_id": "channel-1"})

    runner = CliRunner()
    result = runner.invoke(
        live_commands.live_prepare_cmd,
        [
            "--active",
            "--game",
            "arma reforger",
            "--no-thumbnail",
            "--research",
            str(research_path),
        ],
    )

    assert result.exit_code == 0, result.output
    changeset_path = tmp_path / "storage" / "changesets" / "v1_changeset.json"
    assert changeset_path.exists()
