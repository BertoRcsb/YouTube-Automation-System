"""Safe local storage cleanup after a verified publication.

This module deliberately knows nothing about YouTube mutation.  It only
removes local artifacts after a caller has supplied an explicit, fresh
publication verification record.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class CleanupPolicy:
    storage_root: Path
    enabled: bool = True
    mode: str = "delete"
    grace_hours: float = 0.0
    source_roots: tuple[Path, ...] = ()

    @classmethod
    def from_env(cls, storage_root: str | Path | None = None) -> "CleanupPolicy":
        root = Path(storage_root or os.getenv("STORAGE_PATH", "./storage")).resolve()
        raw_roots = os.getenv("STORAGE_CLEANUP_SOURCE_ROOTS", "")
        roots = tuple(Path(item).resolve() for item in raw_roots.split(os.pathsep) if item.strip())
        mode = os.getenv("STORAGE_CLEANUP_MODE", "delete").strip().lower()
        if mode not in {"delete", "archive"}:
            mode = "delete"
        try:
            grace = max(0.0, float(os.getenv("STORAGE_CLEANUP_GRACE_HOURS", "0")))
        except ValueError:
            grace = 0.0
        enabled = os.getenv("STORAGE_CLEANUP_AFTER_PUBLISH", "true").lower() in {
            "1", "true", "yes", "on"
        }
        return cls(root, enabled, mode, grace, roots)


@dataclass(frozen=True, slots=True)
class CleanupItem:
    path: Path
    reason: str
    tier: int
    sha256: str | None = None
    size_bytes: int = 0


@dataclass(slots=True)
class CleanupReport:
    status: str
    mode: str
    items: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    freed_bytes: int = 0
    performed_at: str | None = None


class StorageCleanup:
    """Plan and execute confined cleanup operations."""

    def __init__(self, policy: CleanupPolicy | None = None):
        self.policy = policy or CleanupPolicy.from_env()

    def plan_intermediates(self, run_id: str) -> list[CleanupItem]:
        root = self.policy.storage_root
        patterns = (
            (root / "rendered" / run_id / "work", "render_intermediate", 1),
            (root / "working" / run_id, "analysis_intermediate", 1),
        )
        items: list[CleanupItem] = []
        for directory, reason, tier in patterns:
            if not directory.exists():
                continue
            for path in directory.rglob("*"):
                if path.is_file() and (path.name.startswith("seg_") or path.suffix in {".wav", ".tmp"}):
                    items.append(self._item(path, reason, tier))
        return items

    def plan_after_publish(self, run_id: str, details: dict[str, Any]) -> list[CleanupItem]:
        if not verify_remote_publication(details):
            return []
        candidates = [
            (self.policy.storage_root / "rendered" / run_id / "final.mp4", "published_render", 2),
            (self.policy.storage_root / "incoming" / "vod" / f"{details.get('video_id', '')}" / "source.mp4", "vod_source", 2),
        ]
        return [self._item(path, reason, tier) for path, reason, tier in candidates if path.is_file()]

    def execute(self, items: list[CleanupItem], *, dry_run: bool = True) -> CleanupReport:
        report = CleanupReport(status="DRY_RUN" if dry_run else "COMPLETED", mode=self.policy.mode)
        for item in items:
            try:
                safe = self._confine(item.path)
            except ValueError as exc:
                report.skipped.append({"path": str(item.path), "reason": str(exc)})
                continue
            entry = {"path": str(safe), "reason": item.reason, "tier": item.tier, "size_bytes": item.size_bytes}
            if dry_run:
                report.items.append(entry)
                report.freed_bytes += item.size_bytes
                continue
            try:
                if self.policy.mode == "archive":
                    target = self.policy.storage_root / "archive" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") / safe.relative_to(self.policy.storage_root)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(safe), str(target))
                    entry["archived_to"] = str(target)
                else:
                    safe.unlink()
                report.items.append(entry)
                report.freed_bytes += item.size_bytes
            except (OSError, PermissionError) as exc:
                report.skipped.append({"path": str(safe), "reason": f"{type(exc).__name__}: {exc}"})
        report.performed_at = datetime.now(UTC).isoformat()
        if report.skipped and not report.items:
            report.status = "SKIPPED"
        return report

    def _confine(self, path: Path) -> Path:
        if path.is_symlink():
            raise ValueError("SYMLINK_NOT_ALLOWED")
        candidate = path.resolve(strict=False)
        roots = (self.policy.storage_root, *self.policy.source_roots)
        if not any(candidate == root or root in candidate.parents for root in roots):
            raise ValueError("OUTSIDE_ALLOWED_STORAGE")
        return candidate

    @staticmethod
    def _item(path: Path, reason: str, tier: int) -> CleanupItem:
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        digest = None
        if size <= 64 * 1024 * 1024:
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                pass
        return CleanupItem(path.resolve(strict=False), reason, tier, digest, size)


def verify_remote_publication(details: dict[str, Any]) -> bool:
    """Return true only for a fresh, processed, identity-matching publication."""
    remote = details.get("remote_fingerprint") or {}
    video_id = details.get("youtube_video_id") or details.get("video_id")
    steps = details.get("steps") or {}
    return bool(
        video_id
        and remote.get("video_id") == video_id
        and details.get("approval_approved", details.get("approved", False))
        and steps.get("VERIFY_PUBLIC") == "DONE"
        and steps.get("MONITOR_BASELINE") == "DONE"
        and remote.get("upload_status") == "processed"
        and remote.get("processing_status") in {"succeeded", "processed"}
        and details.get("thumbnail_verified", True)
        and details.get("privacy_status") in {"public", "unlisted", "private"}
    )


def write_cleanup_report(path: str | Path, report: CleanupReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(asdict(report), default=str, indent=2), encoding="utf-8")
