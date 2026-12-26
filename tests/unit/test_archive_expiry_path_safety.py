from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from src.application.services.storage_cleanup import CleanupPolicy, expire_archive_entries


def _entry(path: Path, *, expired: bool) -> Path:
    path.mkdir(parents=True)
    sentinel = path / "sentinel.mp4"
    sentinel.write_bytes(b"local test data")
    if expired:
        old = time.time() - 3 * 86400
        os.utime(path, (old, old))
    return sentinel


@pytest.mark.parametrize("linked_level", ["archive", "run", "timestamp"])
def test_archive_ttl_refuses_external_symlink(tmp_path: Path, linked_level: str) -> None:
    storage = tmp_path / "storage"
    archive = storage / "archive"
    external = tmp_path / "external"
    sentinel = _entry(external / "2026-01-01", expired=True)
    if linked_level == "archive":
        storage.mkdir()
        archive.symlink_to(tmp_path / "external_archive", target_is_directory=True)
        # The target itself is real, contains a real run and an expired entry.
        external_archive_sentinel = _entry(
            tmp_path / "external_archive" / "run" / "2026-01-01", expired=True
        )
    elif linked_level == "run":
        archive.mkdir(parents=True)
        (archive / "run").symlink_to(external, target_is_directory=True)
    else:
        (archive / "run").mkdir(parents=True)
        (archive / "run" / "2026-01-01").symlink_to(sentinel.parent, target_is_directory=True)

    result = expire_archive_entries(storage, CleanupPolicy(archive_ttl_days=1))

    assert result["deleted_count"] == 0
    assert result["freed_bytes"] == 0
    assert result["errors"]
    assert sentinel.read_bytes() == b"local test data"
    if linked_level == "archive":
        assert external_archive_sentinel.read_bytes() == b"local test data"


def test_archive_ttl_removes_only_expired_confined_entry(tmp_path: Path) -> None:
    storage = tmp_path / "storage"
    run = storage / "archive" / "run"
    expired = _entry(run / "expired", expired=True)
    retained = _entry(run / "retained", expired=False)
    outside = _entry(tmp_path / "outside", expired=True)

    result = expire_archive_entries(storage, CleanupPolicy(archive_ttl_days=1))

    assert result == {"deleted_count": 1, "freed_bytes": len(b"local test data"), "errors": []}
    assert not expired.parent.exists()
    assert retained.read_bytes() == b"local test data"
    assert outside.read_bytes() == b"local test data"
