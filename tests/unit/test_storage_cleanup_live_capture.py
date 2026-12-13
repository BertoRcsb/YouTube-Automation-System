"""Tests for live capture cleanup planning and publication tracking."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.application.services.storage_cleanup import (
    CleanupPolicy,
    StorageCleanup,
    write_publication_json,
    reconcile_live_capture_publication,
    resume_deferred_cleanups,
    expire_archive_entries,
)

pytestmark = pytest.mark.unit


def test_write_publication_json(tmp_path: Path):
    """Test writing PUBLICATION.json with full fields."""
    capture_dir = tmp_path / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    pub_path = write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=["vid-123", "vid-456"],
        verified_at=datetime.now(UTC).isoformat(),
        processing_status="succeeded",
        privacy_status="public",
        publish_at="2026-11-10T19:00:00Z",
        payload_sha256="abc123",
        source_sha256="def456",
    )

    assert pub_path.exists()
    data = json.loads(pub_path.read_text())
    assert data["status"] == "PUBLISHED_AND_VERIFIED"
    assert data["video_ids"] == ["vid-123", "vid-456"]
    assert data["processing_status"] == "succeeded"
    assert data["privacy_status"] == "public"
    assert data["payload_sha256"] == "abc123"


def test_write_publication_json_minimal_fields(tmp_path: Path):
    """Test writing PUBLICATION.json with minimal fields."""
    capture_dir = tmp_path / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    now_iso = datetime.now(UTC).isoformat()
    pub_path = write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=["vid-123"],
        verified_at=now_iso,
    )

    assert pub_path.exists()
    data = json.loads(pub_path.read_text())
    assert data["status"] == "PUBLISHED_AND_VERIFIED"
    assert "processing_status" not in data


# --- plan_live_capture tests ---


def test_plan_live_capture_no_publication(tmp_path: Path):
    """Without PUBLICATION.json, nothing is eligible."""
    root = tmp_path / "storage"
    capture_dir = root / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    # Create some media
    (capture_dir / "source.mp4").write_bytes(b"media")

    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_live_capture(capture_dir)

    assert items == []


def test_plan_live_capture_verified_proposes_deletion(tmp_path: Path):
    """With PUBLICATION.json status=PUBLISHED_AND_VERIFIED, heavy media is eligible."""
    root = tmp_path / "storage"
    capture_dir = root / "live_capture" / "test-001"
    shorts_pipeline = capture_dir / "shorts_pipeline"
    shorts_pipeline.mkdir(parents=True)

    # Create PUBLICATION.json
    write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=["vid-123"],
        verified_at=datetime.now(UTC).isoformat(),
    )

    # Create heavy media files
    source = shorts_pipeline / "source.mp4"
    source.write_bytes(b"source" * 1000)

    audio = shorts_pipeline / "audio.wav"
    audio.write_bytes(b"audio" * 100)

    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_live_capture(capture_dir)

    assert len(items) > 0
    kinds = {item.kind for item in items}
    assert "live_capture_source" in kinds
    assert "live_capture_audio" in kinds

    # All should be marked for deletion
    for item in items:
        assert item.action == "delete"


def test_plan_live_capture_preserves_manifests(tmp_path: Path):
    """Manifest files are never included in cleanup plan."""
    root = tmp_path / "storage"
    capture_dir = root / "live_capture" / "test-001"
    shorts_pipeline = capture_dir / "shorts_pipeline"
    shorts_pipeline.mkdir(parents=True)

    write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=["vid-123"],
        verified_at=datetime.now(UTC).isoformat(),
    )

    # Create media and manifests
    (shorts_pipeline / "source.mp4").write_bytes(b"media")
    (shorts_pipeline / "private_upload_state.vid-123.json").write_text("{}")
    (shorts_pipeline / "evidence_manifest.json").write_text("{}")
    (shorts_pipeline / "ready_for_review.json").write_text("{}")
    (capture_dir / "PUBLICATION.json").write_text("{}")  # Already there but make sure
    (shorts_pipeline / "markers.json").write_text("{}")

    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_live_capture(capture_dir)

    # Only source.mp4 should be proposed
    paths = {str(item.path) for item in items}
    assert "private_upload_state" not in str(paths)
    assert "evidence_manifest" not in str(paths)
    assert "ready_for_review" not in str(paths)
    assert "PUBLICATION.json" not in str(paths)


def test_plan_live_capture_scheduled_future_not_eligible(tmp_path: Path):
    """Shorts scheduled for future publish_at are not eligible."""
    root = tmp_path / "storage"
    capture_dir = root / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    future_time = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=["vid-123"],
        verified_at=datetime.now(UTC).isoformat(),
        publish_at=future_time,
    )

    (capture_dir / "source.mp4").write_bytes(b"media")

    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_live_capture(capture_dir)

    # Future-scheduled shorts should not be eligible
    assert items == []


def test_plan_live_capture_scheduled_past_eligible(tmp_path: Path):
    """Shorts with past publish_at are eligible for cleanup."""
    root = tmp_path / "storage"
    capture_dir = root / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    past_time = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=["vid-123"],
        verified_at=datetime.now(UTC).isoformat(),
        publish_at=past_time,
    )

    (capture_dir / "source.mp4").write_bytes(b"media")

    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_live_capture(capture_dir)

    assert len(items) > 0


def test_plan_live_capture_renders_included(tmp_path: Path):
    """Render outputs are included in cleanup."""
    root = tmp_path / "storage"
    capture_dir = root / "live_capture" / "test-001"
    shorts_pipeline = capture_dir / "shorts_pipeline"
    shorts_pipeline.mkdir(parents=True)

    write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=["vid-123"],
        verified_at=datetime.now(UTC).isoformat(),
    )

    # Create render files
    (shorts_pipeline / "rendered.mp4").write_bytes(b"render1")
    (shorts_pipeline / "rendered_hq.mp4").write_bytes(b"render2")
    (shorts_pipeline / "incomplete.part").write_bytes(b"partial")

    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_live_capture(capture_dir)

    kinds = {item.kind for item in items}
    assert "live_capture_render" in kinds
    assert "live_capture_partial" in kinds


def test_plan_live_capture_frames_included(tmp_path: Path):
    """Frame files are included in cleanup."""
    root = tmp_path / "storage"
    capture_dir = root / "live_capture" / "test-001"
    shorts_pipeline = capture_dir / "shorts_pipeline"
    frames_dir = shorts_pipeline / "frames"
    frames_dir.mkdir(parents=True)

    write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=["vid-123"],
        verified_at=datetime.now(UTC).isoformat(),
    )

    # Create frame files
    (frames_dir / "frame_001.jpg").write_bytes(b"frame1")
    (frames_dir / "frame_002.jpg").write_bytes(b"frame2")

    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_live_capture(capture_dir)

    kinds = {item.kind for item in items}
    assert "live_capture_frames" in kinds
    assert len([i for i in items if i.kind == "live_capture_frames"]) == 2


# --- Blacklist protection tests ---


def test_blacklist_cookies_never_deleted(tmp_path: Path):
    """cookies.txt must never be deleted, even if a planner includes it."""
    root = tmp_path / "storage"
    root.mkdir()

    cookies = root / "cookies.txt"
    cookies.write_text("secret")

    cleanup = StorageCleanup(root, CleanupPolicy())

    # Manually create a malicious cleanup item
    from src.application.services.storage_cleanup import CleanupItem
    items = [
        CleanupItem(
            path=cookies,
            kind="test",
            size_bytes=6,
            sha256=None,
            action="delete",
        )
    ]

    # Execute should refuse to delete due to blacklist
    report = cleanup.execute(items, dry_run=False)

    # File should still exist
    assert cookies.exists()
    # Report should include the error
    assert any("BLACKLIST_VIOLATION" in err for err in report.errors)
    # Item action should be converted to skip
    assert any(item.action == "skip" and "BLACKLIST_VIOLATION" in item.reason for item in report.items)


def test_blacklist_changesets_never_deleted(tmp_path: Path):
    """changesets/ directory and contents must never be deleted."""
    root = tmp_path / "storage"
    changesets = root / "changesets"
    changesets.mkdir(parents=True)

    changeset_file = changesets / "video_changeset.json"
    changeset_file.write_text("{}")

    cleanup = StorageCleanup(root, CleanupPolicy())

    from src.application.services.storage_cleanup import CleanupItem
    items = [
        CleanupItem(
            path=changeset_file,
            kind="test",
            size_bytes=2,
            sha256=None,
            action="delete",
        )
    ]

    report = cleanup.execute(items, dry_run=False)

    assert changeset_file.exists()
    assert any("BLACKLIST_VIOLATION" in err for err in report.errors)


def test_blacklist_private_upload_state_never_deleted(tmp_path: Path):
    """private_upload_state.*.json must never be deleted."""
    root = tmp_path / "storage"
    root.mkdir()

    upload_state = root / "private_upload_state.vid-123.json"
    upload_state.write_text("{}")

    cleanup = StorageCleanup(root, CleanupPolicy())

    from src.application.services.storage_cleanup import CleanupItem
    items = [
        CleanupItem(
            path=upload_state,
            kind="test",
            size_bytes=2,
            sha256=None,
            action="delete",
        )
    ]

    report = cleanup.execute(items, dry_run=False)

    assert upload_state.exists()
    assert any("BLACKLIST_VIOLATION" in err for err in report.errors)


def test_blacklist_publication_json_never_deleted(tmp_path: Path):
    """PUBLICATION.json must never be deleted."""
    root = tmp_path / "storage"
    root.mkdir()

    pub_file = root / "PUBLICATION.json"
    pub_file.write_text("{}")

    cleanup = StorageCleanup(root, CleanupPolicy())

    from src.application.services.storage_cleanup import CleanupItem
    items = [
        CleanupItem(
            path=pub_file,
            kind="test",
            size_bytes=2,
            sha256=None,
            action="delete",
        )
    ]

    report = cleanup.execute(items, dry_run=False)

    assert pub_file.exists()
    assert any("BLACKLIST_VIOLATION" in err for err in report.errors)


def test_blacklist_markdown_files_never_deleted(tmp_path: Path):
    """All .md files must never be deleted."""
    root = tmp_path / "storage"
    root.mkdir()

    readme = root / "README.md"
    readme.write_text("# Documentation")

    cleanup = StorageCleanup(root, CleanupPolicy())

    from src.application.services.storage_cleanup import CleanupItem
    items = [
        CleanupItem(
            path=readme,
            kind="test",
            size_bytes=14,
            sha256=None,
            action="delete",
        )
    ]

    report = cleanup.execute(items, dry_run=False)

    assert readme.exists()
    assert any("BLACKLIST_VIOLATION" in err for err in report.errors)


# --- Reconciliation tests ---


def test_reconcile_live_capture_scheduled_to_verified(tmp_path: Path):
    """Reconciliation promotes SCHEDULED to PUBLISHED_AND_VERIFIED when processing succeeded."""
    capture_dir = tmp_path / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    upload_state = {
        "status": "SCHEDULED",
        "video_id": "vid-123",
        "processing": {
            "processing_status": "succeeded",
            "upload_status": "processed",
        },
        "scheduled_at_utc": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        "privacy_status": "private",
        "payload_sha256": "abc123",
        "render_sha256": "def456",
    }

    # Before reconciliation, no PUBLICATION.json
    assert not (capture_dir / "PUBLICATION.json").exists()

    # Run reconciliation
    result = reconcile_live_capture_publication(capture_dir, upload_state)

    # Should have been promoted
    assert result is True
    assert (capture_dir / "PUBLICATION.json").exists()

    pub_data = json.loads((capture_dir / "PUBLICATION.json").read_text())
    assert pub_data["status"] == "PUBLISHED_AND_VERIFIED"
    assert pub_data["video_ids"] == ["vid-123"]


def test_reconcile_live_capture_not_scheduled(tmp_path: Path):
    """Reconciliation skips if status != SCHEDULED."""
    capture_dir = tmp_path / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    upload_state = {
        "status": "READY_FOR_PUBLISH",  # Not SCHEDULED
        "video_id": "vid-123",
    }

    result = reconcile_live_capture_publication(capture_dir, upload_state)

    assert result is False
    assert not (capture_dir / "PUBLICATION.json").exists()


def test_reconcile_live_capture_processing_incomplete(tmp_path: Path):
    """Reconciliation skips if processing_status != succeeded."""
    capture_dir = tmp_path / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    upload_state = {
        "status": "SCHEDULED",
        "video_id": "vid-123",
        "processing": {
            "processing_status": "in_progress",
        },
    }

    result = reconcile_live_capture_publication(capture_dir, upload_state)

    assert result is False


def test_reconcile_live_capture_scheduled_future(tmp_path: Path):
    """Reconciliation skips if scheduled_at_utc is in the future."""
    capture_dir = tmp_path / "live_capture" / "test-001"
    capture_dir.mkdir(parents=True)

    future_time = (datetime.now(UTC) + timedelta(days=1)).isoformat()

    upload_state = {
        "status": "SCHEDULED",
        "video_id": "vid-123",
        "processing": {
            "processing_status": "succeeded",
        },
        "scheduled_at_utc": future_time,
    }

    result = reconcile_live_capture_publication(capture_dir, upload_state)

    assert result is False


# --- Archive TTL expiration tests ---


def test_expire_archive_entries_removes_expired(tmp_path: Path):
    """Archived entries older than TTL are removed."""
    root = tmp_path / "storage"
    archive_root = root / "archive" / "run-1"
    archive_root.mkdir(parents=True)

    # Create two timestamp directories with different mtimes
    old_dir = archive_root / "20261001T000000Z"
    new_dir = archive_root / "20261105T000000Z"
    old_dir.mkdir()
    new_dir.mkdir()

    (old_dir / "file.mp4").write_bytes(b"oldmedia" * 100)
    (new_dir / "file.mp4").write_bytes(b"newmedia" * 100)

    # Set old_dir to be 31 days old (exceeds 30-day TTL)
    import time
    old_time = time.time() - (31 * 86400)
    import os
    os.utime(old_dir, (old_time, old_time))

    policy = CleanupPolicy(archive_ttl_days=30)
    stats = expire_archive_entries(root, policy)

    # Old dir should be deleted
    assert not old_dir.exists()
    assert new_dir.exists()
    assert stats["deleted_count"] == 1
    assert stats["freed_bytes"] == 800  # 8 bytes * 100


def test_expire_archive_entries_respects_ttl(tmp_path: Path):
    """Entries within TTL are not removed."""
    root = tmp_path / "storage"
    archive_root = root / "archive" / "run-1"
    archive_root.mkdir(parents=True)

    recent_dir = archive_root / "20261105T000000Z"
    recent_dir.mkdir()
    (recent_dir / "file.mp4").write_bytes(b"recent")

    policy = CleanupPolicy(archive_ttl_days=30)
    stats = expire_archive_entries(root, policy)

    # Recent dir should still exist
    assert recent_dir.exists()
    assert stats["deleted_count"] == 0


def test_expire_archive_zero_ttl_disabled(tmp_path: Path):
    """Zero TTL disables archive expiration."""
    root = tmp_path / "storage"
    archive_root = root / "archive" / "run-1"
    archive_root.mkdir(parents=True)

    old_dir = archive_root / "20261001T000000Z"
    old_dir.mkdir()
    (old_dir / "file.mp4").write_bytes(b"data")

    import time
    import os
    old_time = time.time() - (100 * 86400)  # Very old
    os.utime(old_dir, (old_time, old_time))

    policy = CleanupPolicy(archive_ttl_days=0)  # Disabled
    stats = expire_archive_entries(root, policy)

    # Should not be deleted
    assert old_dir.exists()
    assert stats["deleted_count"] == 0


# --- Resume deferred cleanups tests ---


def test_resume_deferred_cleanups_grace_period_elapsed(tmp_path: Path):
    """Cleanups with elapsed grace period are executed."""
    from src.application.services.storage_cleanup import _RunStateView

    root = tmp_path / "storage"
    runs_root = root / "pipeline_runs" / "run-1"
    runs_root.mkdir(parents=True)

    state_file = runs_root / "state.json"
    state = {
        "run_id": "run-1",
        "steps": {"RENDER": {"status": "DONE"}},
        "outputs": {
            "cleanup": {
                "status": "PENDING",
                "eligible_at": (datetime.now(UTC) - timedelta(hours=3)).isoformat(),
            }
        },
    }
    state_file.write_text(json.dumps(state))

    # Create media to clean
    work_dir = root / "rendered" / "run-1" / "work"
    work_dir.mkdir(parents=True)
    (work_dir / "seg_0000.mp4").write_bytes(b"segdata")

    policy = CleanupPolicy(grace_hours=2.0)

    def now_mock():
        return datetime.now(UTC).timestamp()

    stats = resume_deferred_cleanups(root, policy, now=now_mock)

    assert stats["resumed"] == 1
    # Media should have been deleted (not in dry-run)
    assert not (work_dir / "seg_0000.mp4").exists()


def test_resume_deferred_cleanups_grace_period_pending(tmp_path: Path):
    """Cleanups within grace period are not resumed."""
    root = tmp_path / "storage"
    runs_root = root / "pipeline_runs" / "run-1"
    runs_root.mkdir(parents=True)

    state_file = runs_root / "state.json"
    state = {
        "run_id": "run-1",
        "steps": {},
        "outputs": {
            "cleanup": {
                "status": "PENDING",
                "eligible_at": (datetime.now(UTC) - timedelta(minutes=30)).isoformat(),
            }
        },
    }
    state_file.write_text(json.dumps(state))

    policy = CleanupPolicy(grace_hours=2.0)

    def now_mock():
        return datetime.now(UTC).timestamp()

    stats = resume_deferred_cleanups(root, policy, now=now_mock)

    assert stats["resumed"] == 0
    assert stats["still_pending"] == 1


def test_resume_deferred_cleanups_grace_disabled(tmp_path: Path):
    """With grace_hours <= 0, resume_deferred_cleanups returns early."""
    root = tmp_path / "storage"

    policy = CleanupPolicy(grace_hours=0.0)
    stats = resume_deferred_cleanups(root, policy)

    assert stats["resumed"] == 0
    assert stats["still_pending"] == 0


class TestBlacklistPathNormalization:
    """A blacklist nao pode depender de como o caminho foi escrito.

    Regressao: _is_blacklisted fazia path.relative_to(storage_root) e, quando
    um lado era relativo e o outro absoluto, o ValueError caia num fallback que
    preservava o prefixo "storage/". Nenhum padrao casava, e cookies.txt,
    changesets/ e analytics/ ficavam DESPROTEGIDOS -- exatamente os tres itens
    insubstituiveis (credencial e unico rollback de metadata ja aplicada).
    """

    CRITICOS = (
        "storage/cookies.txt",
        "storage/changesets/abc_changeset.json",
        "storage/analytics/vid_1/metrics.json",
        "storage/live_capture/X/private_upload_state.s1.json",
        "storage/live_capture/X/shorts_pipeline/evidence_manifest.json",
        "storage/live_capture/X/source.info.json",
    )
    MIDIA = (
        "storage/live_capture/X/source.mp4",
        "storage/live_capture/X/shorts_pipeline/rendered_1.mp4",
        "storage/live_capture/X/shorts_pipeline/audio.wav",
        "storage/live_capture/X/source.f140.mp4.part",
    )

    def _cleanup(self, tmp_path):
        root = tmp_path / "storage"
        root.mkdir(parents=True, exist_ok=True)
        return StorageCleanup(storage_root=root, policy=CleanupPolicy())

    @pytest.mark.parametrize("rel", CRITICOS)
    def test_critical_blocked_for_absolute_path(self, tmp_path, rel):
        sc = self._cleanup(tmp_path)
        target = tmp_path / rel
        blocked, _ = sc._is_blacklisted(target)
        assert blocked, f"{rel} tem de ser bloqueado (caminho absoluto)"

    @pytest.mark.parametrize("rel", CRITICOS)
    def test_critical_blocked_for_relative_path(self, tmp_path, rel):
        """Caminho relativo nao pode escapar da blacklist."""
        sc = self._cleanup(tmp_path)
        blocked, _ = sc._is_blacklisted(Path(rel))
        assert blocked, f"{rel} tem de ser bloqueado tambem em forma relativa"

    @pytest.mark.parametrize("rel", MIDIA)
    def test_heavy_media_is_not_blocked(self, tmp_path, rel):
        """Se a blacklist bloquear tudo, a limpeza nunca limpa e o disco enche."""
        sc = self._cleanup(tmp_path)
        blocked, pattern = sc._is_blacklisted(tmp_path / rel)
        assert not blocked, f"{rel} foi bloqueado indevidamente por {pattern}"
