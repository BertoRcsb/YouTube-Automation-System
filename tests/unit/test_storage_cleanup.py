from pathlib import Path

from src.application.services.storage_cleanup import (
    CleanupPolicy,
    StorageCleanup,
    verify_remote_publication,
)


def _details(**overrides):
    details = {
        "youtube_video_id": "abc",
        "remote_fingerprint": {
            "video_id": "abc",
            "upload_status": "processed",
            "processing_status": "succeeded",
        },
        "approval_approved": True,
        "steps": {"VERIFY_PUBLIC": "DONE", "MONITOR_BASELINE": "DONE"},
        "thumbnail_verified": True,
        "privacy_status": "public",
    }
    details.update(overrides)
    return details


def test_verify_remote_publication_requires_all_guards():
    assert verify_remote_publication(_details())
    assert not verify_remote_publication(_details(approval_approved=False))
    assert not verify_remote_publication(_details(remote_fingerprint={"video_id": "other"}))


def test_cleanup_dry_run_is_confined_and_reports_size(tmp_path: Path):
    root = tmp_path / "storage"
    source = root / "rendered" / "run-1" / "final.mp4"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"video")
    cleanup = StorageCleanup(CleanupPolicy(root))

    item = cleanup._item(source, "published_render", 2)
    report = cleanup.execute([item], dry_run=True)

    assert report.status == "DRY_RUN"
    assert report.freed_bytes == 5
    assert source.exists()


def test_cleanup_rejects_paths_outside_storage(tmp_path: Path):
    root = tmp_path / "storage"
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"x")
    cleanup = StorageCleanup(CleanupPolicy(root))

    report = cleanup.execute([cleanup._item(outside, "bad", 2)], dry_run=False)

    assert report.status == "SKIPPED"
    assert outside.exists()
    assert report.skipped[0]["reason"] == "OUTSIDE_ALLOWED_STORAGE"
