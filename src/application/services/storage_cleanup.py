"""Safe local storage cleanup after a verified publication.

This module deliberately knows nothing about mutating YouTube resources. The
only methods ever called on a `yt` client parameter are the two read-only
lookups `get_video_details` / `get_video_status`. Cleanup of local disk
artifacts is planned separately from execution so callers can dry-run,
inspect, and audit every decision before anything is deleted or archived.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import structlog

logger = structlog.get_logger(__name__)

_TRUE_VALUES = {"1", "true", "yes", "on"}


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in _TRUE_VALUES


@dataclass(slots=True)
class CleanupPolicy:
    after_publish: bool = True
    grace_hours: float = 0.0
    mode: Literal["delete", "archive"] = "delete"
    eager_intermediates: bool = True
    source_roots: tuple[Path, ...] = ()
    abandoned_days: int = 14
    archive_ttl_days: int = 30

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "CleanupPolicy":
        source = env if env is not None else os.environ
        after_publish = _parse_bool(source.get("STORAGE_CLEANUP_AFTER_PUBLISH"), True)
        try:
            grace_hours = float(source.get("STORAGE_CLEANUP_GRACE_HOURS", "0") or "0")
        except ValueError:
            grace_hours = 0.0
        mode_raw = (source.get("STORAGE_CLEANUP_MODE") or "delete").strip().lower()
        mode: Literal["delete", "archive"] = "archive" if mode_raw == "archive" else "delete"
        eager_intermediates = _parse_bool(source.get("STORAGE_CLEANUP_INTERMEDIATES_EAGER"), True)
        raw_roots = source.get("STORAGE_CLEANUP_SOURCE_ROOTS", "") or ""
        source_roots = tuple(Path(item) for item in raw_roots.split(":") if item.strip())
        try:
            abandoned_days = int(source.get("STORAGE_CLEANUP_ABANDONED_DAYS", "14") or "14")
        except ValueError:
            abandoned_days = 14
        try:
            archive_ttl_days = int(source.get("STORAGE_ARCHIVE_TTL_DAYS", "30") or "30")
        except ValueError:
            archive_ttl_days = 30
        return cls(
            after_publish=after_publish,
            grace_hours=grace_hours,
            mode=mode,
            eager_intermediates=eager_intermediates,
            source_roots=source_roots,
            abandoned_days=abandoned_days,
            archive_ttl_days=archive_ttl_days,
        )


@dataclass(slots=True)
class CleanupItem:
    path: Path
    kind: str
    size_bytes: int
    sha256: str | None
    action: Literal["delete", "archive", "skip"]
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "kind": self.kind,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "action": self.action,
            "reason": self.reason,
        }


@dataclass(slots=True)
class CleanupReport:
    run_id: str | None
    performed_at: str
    mode: str
    dry_run: bool
    items: list[CleanupItem] = field(default_factory=list)
    freed_bytes: int = 0
    errors: list[str] = field(default_factory=list)
    verification: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "performed_at": self.performed_at,
            "mode": self.mode,
            "dry_run": self.dry_run,
            "items": [item.to_dict() for item in self.items],
            "freed_bytes": self.freed_bytes,
            "errors": list(self.errors),
            "verification": dict(self.verification),
        }


def _sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


class _RunStateView:
    """Lightweight stand-in that exposes the slice of PipelineRunStore's
    public interface this module needs, built from a raw loaded state dict.
    Used for abandoned-run sweeps and for CLI inspection of a run's state
    without importing the hot pipeline_commands.py module."""

    __slots__ = ("state", "run_id", "dir", "path")

    def __init__(self, state: dict[str, Any], run_id: str, directory: Path, path: Path):
        self.state = state
        self.run_id = run_id
        self.dir = directory
        self.path = path

    def get(self, key: str, default: Any = None) -> Any:
        return self.state.get("outputs", {}).get(key, default)

    def put(self, key: str, value: Any) -> None:
        self.state.setdefault("outputs", {})[key] = value
        self.save()

    def done(self, step: str) -> bool:
        status = str(self.state.get("steps", {}).get(step, {}).get("status", "PENDING"))
        return status in {"DONE", "SKIPPED"}

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.state, indent=2, ensure_ascii=False, default=str))
        except OSError:
            logger.warning("run_state_view_save_failed", path=str(self.path))


def load_run_state(storage_root: Path, run_id: str) -> _RunStateView | None:
    """Loads storage/pipeline_runs/<run_id>/state.json into a lightweight,
    duck-typed stand-in for PipelineRunStore, without importing the hot
    pipeline_commands.py module. Returns None if the run's state.json does
    not exist or can't be parsed."""
    run_dir = Path(storage_root) / "pipeline_runs" / run_id
    state_path = run_dir / "state.json"
    if not state_path.exists():
        return None
    try:
        state = json.loads(state_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return _RunStateView(state, run_id, run_dir, state_path)


def verify_remote_publication(
    store: Any, details: dict, status: dict, *, max_dhash_distance: int = 48
) -> tuple[bool, list[str]]:
    """Pure logic over an already-fetched remote snapshot plus local store
    state. Makes no network calls. Collects ALL failing reasons."""
    reasons: list[str] = []

    fingerprint = store.get("remote_fingerprint")
    if not fingerprint:
        reasons.append("NO_REMOTE_FINGERPRINT")
    elif fingerprint.get("video_id") != store.get("youtube_video_id"):
        reasons.append("FINGERPRINT_VIDEO_ID_MISMATCH")

    kind = store.state.get("kind")
    if kind in {"vod", "live"}:
        # These state names mirror the changeset state machine defined in
        # src/application/services/optimization_flow.py (not imported here
        # to avoid a cross-module dependency on a hot file).
        if store.state.get("status") not in {"VERIFIED", "VERIFIED_PARTIAL_DISTRIBUTION"}:
            reasons.append("REMOTE_STEPS_INCOMPLETE")
    else:
        approved = bool((store.state.get("approval") or {}).get("approved"))
        if not (store.done("VERIFY_PUBLIC") and store.done("MONITOR_BASELINE") and approved):
            reasons.append("REMOTE_STEPS_INCOMPLETE")

    if status.get("processing_status") != "succeeded" or status.get("upload_status") != "processed":
        reasons.append("PROCESSING_NOT_SUCCEEDED")

    try:
        remote_duration = float(details.get("duration_seconds", 0))
    except (TypeError, ValueError):
        remote_duration = 0.0
    try:
        local_duration = float((store.get("render_probe") or {}).get("duration_seconds", 0))
    except (TypeError, ValueError):
        local_duration = 0.0
    if abs(remote_duration - local_duration) > 2.0:
        reasons.append("DURATION_MISMATCH")

    if not store.done("VERIFY_THUMBNAIL"):
        reasons.append("THUMBNAIL_NOT_VERIFIED")

    if status.get("privacy_status") not in {"public", "unlisted", "private"}:
        reasons.append("INVALID_PRIVACY_STATUS")

    return (not reasons, reasons)


class StorageCleanup:
    def __init__(self, storage_root: Path, policy: CleanupPolicy, *, now: Any = time.time):
        self.storage_root = Path(storage_root).resolve()
        self.policy = policy
        self._now = now

    def _confine(self, path: Path) -> tuple[bool, str]:
        if path.is_symlink():
            return False, "SYMLINK_REFUSED"
        resolved = path.resolve()
        if resolved.is_relative_to(self.storage_root):
            return True, ""
        for root in self.policy.source_roots:
            try:
                root_resolved = root.resolve()
            except OSError:
                continue
            if resolved.is_relative_to(root_resolved):
                return True, ""
        if self.policy.source_roots:
            return False, "SOURCE_OUTSIDE_ALLOWED_ROOTS"
        return False, "OUTSIDE_STORAGE_ROOT"

    def _archive(self, path: Path, run_id: str) -> Path:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        dest_dir = self.storage_root / "archive" / run_id / stamp
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / path.name
        counter = 1
        while dest.exists():
            dest = dest_dir / f"{path.stem}.{counter}{path.suffix}"
            counter += 1
        shutil.move(str(path), str(dest))
        return dest

    def plan_intermediates(self, store: Any) -> list[CleanupItem]:
        items: list[CleanupItem] = []
        run_id = store.run_id
        action: Literal["delete", "archive"] = "archive" if self.policy.mode == "archive" else "delete"

        if store.done("RENDER"):
            work_dir = self.storage_root / "rendered" / run_id / "work"
            if work_dir.exists():
                for seg in sorted(work_dir.glob("seg_*.mp4")):
                    items.append(self._plain_item(seg, "render_work", action))
                concat_list = work_dir / "concat_list.txt"
                if concat_list.exists():
                    items.append(self._plain_item(concat_list, "render_work", action))

        audio_wav = self.storage_root / "working" / run_id / "audio.wav"
        if audio_wav.exists():
            items.append(self._plain_item(audio_wav, "audio_wav", action))

        proxy_video = self.storage_root / "working" / run_id / "proxy_video.mp4"
        if proxy_video.exists():
            items.append(self._plain_item(proxy_video, "proxy_video", action))

        proxy_partial = self.storage_root / "working" / run_id / "proxy_video.partial.mp4"
        if proxy_partial.exists():
            items.append(self._plain_item(proxy_partial, "proxy_video", action))

        if store.done("THUMBNAILS"):
            thumb_dir = self.storage_root / "thumbnails_generated" / run_id
            if thumb_dir.exists():
                for raw in sorted(thumb_dir.glob("raw_*.jpg")):
                    items.append(self._plain_item(raw, "raw_thumbnails", action))

        confined: list[CleanupItem] = []
        for item in items:
            ok, reason = self._confine(item.path)
            if not ok:
                logger.warning("intermediate_not_confined", path=str(item.path), reason=reason)
                continue
            confined.append(item)
        return confined

    def _plain_item(self, path: Path, kind: str, action: Literal["delete", "archive"]) -> CleanupItem:
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        return CleanupItem(path=path, kind=kind, size_bytes=size, sha256=None, action=action)

    def plan_after_publish(self, store: Any) -> list[CleanupItem]:
        items: list[CleanupItem] = []
        action: Literal["delete", "archive"] = "archive" if self.policy.mode == "archive" else "delete"
        run_id = store.run_id

        rendered_file = store.get("rendered_file")
        if rendered_file:
            path = Path(rendered_file)
            if path.exists():
                ok, reason = self._confine(path)
                if ok:
                    size = path.stat().st_size
                    items.append(
                        CleanupItem(
                            path=path, kind="rendered_final", size_bytes=size,
                            sha256=_sha256_file(path), action=action,
                        )
                    )
                else:
                    items.append(
                        CleanupItem(
                            path=path, kind="rendered_final", size_bytes=0,
                            sha256=None, action="skip", reason=reason,
                        )
                    )

        original_input = store.state.get("input")
        if original_input:
            path = Path(original_input)
            if path.exists():
                ok, reason = self._confine(path)
                if ok:
                    size = path.stat().st_size
                    items.append(
                        CleanupItem(
                            path=path, kind="original_input", size_bytes=size,
                            sha256=_sha256_file(path), action=action,
                        )
                    )
                else:
                    items.append(
                        CleanupItem(
                            path=path, kind="original_input", size_bytes=path.stat().st_size,
                            sha256=None, action="skip", reason="SOURCE_OUTSIDE_ALLOWED_ROOTS",
                        )
                    )

            incoming_root = self.storage_root / "incoming"
            if incoming_root.exists():
                for manifest_path in incoming_root.glob("*/ingest.json"):
                    try:
                        manifest = json.loads(manifest_path.read_text())
                    except (OSError, json.JSONDecodeError):
                        continue
                    if manifest.get("source_path") == str(original_input) or manifest.get(
                        "asset_path"
                    ) == str(original_input):
                        asset_path_raw = manifest.get("asset_path")
                        if asset_path_raw:
                            asset_path = Path(asset_path_raw)
                            if asset_path.exists():
                                ok, reason = self._confine(asset_path)
                                if ok:
                                    items.append(
                                        self._plain_item(asset_path, "incoming_source", action)
                                    )
                        break

        frames_dir = self.storage_root / "working" / run_id / "frames"
        if frames_dir.exists():
            for frame in sorted(frames_dir.glob("*.jpg")):
                items.append(self._plain_item(frame, "frames", action))

        video_id = store.get("youtube_video_id")
        if video_id:
            vod_source = self.storage_root / "incoming" / "vod" / str(video_id) / "source.mp4"
            if vod_source.exists():
                ok, reason = self._confine(vod_source)
                if ok:
                    items.append(self._plain_item(vod_source, "incoming_source", action))

        return items

    def plan_abandoned(self, *, older_than_days: int | None = None) -> dict[str, list[CleanupItem]]:
        threshold_days = older_than_days if older_than_days is not None else self.policy.abandoned_days
        cutoff = self._now() - threshold_days * 86400
        result: dict[str, list[CleanupItem]] = {}

        runs_root = self.storage_root / "pipeline_runs"
        if not runs_root.exists():
            return result

        for run_dir in sorted(runs_root.iterdir()):
            if not run_dir.is_dir():
                continue
            state_path = run_dir / "state.json"
            if not state_path.exists():
                continue
            try:
                state = json.loads(state_path.read_text())
            except (OSError, json.JSONDecodeError):
                continue

            steps = state.get("steps", {})
            any_done = any(
                str(entry.get("status")) in {"DONE", "SKIPPED"} for entry in steps.values()
            )
            approved = bool((state.get("approval") or {}).get("approved"))
            has_fingerprint = "remote_fingerprint" in state.get("outputs", {})
            if any_done or approved or has_fingerprint:
                continue

            try:
                mtime = state_path.stat().st_mtime
            except OSError:
                continue
            if mtime >= cutoff:
                continue

            run_id = state.get("run_id") or run_dir.name
            view = _RunStateView(state, run_id, run_dir, state_path)
            items = list(self.plan_intermediates(view))

            action: Literal["delete", "archive"] = "archive" if self.policy.mode == "archive" else "delete"

            input_path = state.get("input")
            if input_path:
                path = Path(input_path)
                if path.exists():
                    ok, reason = self._confine(path)
                    if ok:
                        items.append(self._plain_item(path, "abandoned_run_media", action))
                    else:
                        items.append(
                            CleanupItem(
                                path=path, kind="abandoned_run_media", size_bytes=0,
                                sha256=None, action="skip", reason="OUTSIDE_STORAGE",
                            )
                        )

            rendered_file = state.get("outputs", {}).get("rendered_file")
            if rendered_file:
                path = Path(rendered_file)
                if path.exists():
                    ok, reason = self._confine(path)
                    if ok:
                        items.append(self._plain_item(path, "abandoned_run_media", action))
                    else:
                        items.append(
                            CleanupItem(
                                path=path, kind="abandoned_run_media", size_bytes=0,
                                sha256=None, action="skip", reason="OUTSIDE_STORAGE",
                            )
                        )

            result[run_id] = items

        return result

    def plan_tmp_shorts(self) -> list[CleanupItem]:
        items: list[CleanupItem] = []
        action: Literal["delete", "archive"] = "archive" if self.policy.mode == "archive" else "delete"
        shorts_root = self.storage_root / "shorts"
        if not shorts_root.exists():
            return items
        for path in sorted(shorts_root.rglob("*.partial.mp4")):
            ok, reason = self._confine(path)
            if not ok:
                logger.warning("tmp_short_not_confined", path=str(path), reason=reason)
                continue
            items.append(self._plain_item(path, "tmp_short", action))
        return items

    def execute(self, items: list[CleanupItem], *, dry_run: bool, store: Any | None = None) -> CleanupReport:
        run_id = getattr(store, "run_id", None)
        report = CleanupReport(
            run_id=run_id,
            performed_at=datetime.now(UTC).isoformat(),
            mode=self.policy.mode,
            dry_run=dry_run,
        )

        work_dirs_touched: set[Path] = set()

        for item in items:
            if item.action == "skip":
                report.items.append(item)
                continue

            if dry_run:
                report.items.append(item)
                report.freed_bytes += item.size_bytes
                continue

            try:
                if item.action == "delete":
                    if item.path.is_dir():
                        shutil.rmtree(item.path)
                    elif item.path.exists():
                        item.path.unlink()
                    if item.kind == "render_work":
                        work_dirs_touched.add(item.path.parent)
                elif item.action == "archive":
                    self._archive(item.path, run_id or "unknown")
                report.items.append(item)
                report.freed_bytes += item.size_bytes
            except (PermissionError, OSError) as exc:
                try:
                    uid = item.path.stat().st_uid
                    msg = (
                        f"PERMISSION_DENIED: {item.path} (owner uid {uid}; "
                        "run inside the api container or chown)"
                    )
                except OSError:
                    msg = f"PERMISSION_DENIED: {item.path} ({type(exc).__name__}: {exc})"
                report.errors.append(msg)
                report.items.append(item)

        for work_dir in work_dirs_touched:
            try:
                if work_dir.exists() and work_dir.is_dir() and not any(work_dir.iterdir()):
                    work_dir.rmdir()
            except OSError:
                pass

        if store is not None and not dry_run:
            self._tombstone(store, report)

        return report

    def _tombstone(self, store: Any, report: CleanupReport) -> None:
        report_dict = report.to_dict()
        tombstone: dict[str, Any] = {
            "performed_at": report.performed_at,
            "mode": report.mode,
            "dry_run": False,
            "freed_bytes": report.freed_bytes,
            "items": report_dict["items"],
        }

        now_iso = datetime.now(UTC).isoformat()
        for item in report.items:
            if item.action != "delete":
                continue
            if any(
                err for err in report.errors if str(item.path) in err
            ):
                continue
            if item.kind == "rendered_final":
                tombstone["rendered_file_deleted_at"] = now_iso
                tombstone["rendered_sha256"] = item.sha256
                tombstone["rendered_size_bytes"] = item.size_bytes
            elif item.kind == "original_input":
                tombstone["source_deleted_at"] = now_iso
                tombstone["source_sha256"] = item.sha256

        try:
            store.put("cleanup", tombstone)
        except AttributeError:
            store.state.setdefault("outputs", {})["cleanup"] = tombstone
            save = getattr(store, "save", None)
            if callable(save):
                save()

        run_dir = getattr(store, "dir", None)
        if isinstance(run_dir, Path) and run_dir.exists():
            try:
                (run_dir / "CLEANUP.json").write_text(json.dumps(report_dict, indent=2))
            except OSError:
                logger.warning("cleanup_report_write_failed", run_dir=str(run_dir))


async def maybe_cleanup_after_publish(
    store: Any, yt: Any, *, policy: CleanupPolicy | None = None
) -> CleanupReport | None:
    policy = policy or CleanupPolicy.from_env()
    if not policy.after_publish:
        return None

    try:
        video_id = store.get("youtube_video_id")
        details = await yt.get_video_details(video_id)
        status = await yt.get_video_status(video_id)
        eligible, reasons = verify_remote_publication(store, details, status)

        if not eligible:
            return CleanupReport(
                run_id=getattr(store, "run_id", None),
                performed_at=datetime.now(UTC).isoformat(),
                mode=policy.mode,
                dry_run=True,
                items=[],
                verification={"eligible": False, "reasons": reasons},
            )

        if policy.grace_hours > 0:
            store.put(
                "cleanup",
                {"status": "PENDING", "eligible_at": datetime.now(UTC).isoformat()},
            )
            return CleanupReport(
                run_id=getattr(store, "run_id", None),
                performed_at=datetime.now(UTC).isoformat(),
                mode=policy.mode,
                dry_run=True,
                items=[],
                verification={
                    "eligible": True,
                    "reasons": [],
                    "deferred_grace_hours": policy.grace_hours,
                },
            )

        cleanup = StorageCleanup(storage_root=Path(os.getenv("STORAGE_PATH", "./storage")), policy=policy)
        items = cleanup.plan_intermediates(store) + cleanup.plan_after_publish(store)
        report = cleanup.execute(items, dry_run=False, store=store)
        report.verification = {"eligible": True, "reasons": []}
        return report
    except Exception as exc:  # noqa: BLE001 - this must never propagate
        logger.error("maybe_cleanup_after_publish_failed", error=str(exc))
        return CleanupReport(
            run_id=getattr(store, "run_id", None),
            performed_at=datetime.now(UTC).isoformat(),
            mode=(policy.mode if policy else "delete"),
            dry_run=True,
            items=[],
            errors=[str(exc)],
            verification={"eligible": False, "reasons": ["EXCEPTION"]},
        )


def cleanup_after_render(store: Any, work_dir: Path, *, policy: CleanupPolicy | None = None) -> CleanupReport | None:
    policy = policy or CleanupPolicy.from_env()
    if not policy.eager_intermediates:
        return None
    try:
        cleanup = StorageCleanup(storage_root=Path(os.getenv("STORAGE_PATH", "./storage")), policy=policy)
        items = [item for item in cleanup.plan_intermediates(store) if item.kind == "render_work"]
        return cleanup.execute(items, dry_run=False, store=None)
    except Exception as exc:  # noqa: BLE001
        logger.error("cleanup_after_render_failed", error=str(exc))
        return None


def cleanup_after_analyze(store: Any, working_dir: Path, *, policy: CleanupPolicy | None = None) -> CleanupReport | None:
    policy = policy or CleanupPolicy.from_env()
    if not policy.eager_intermediates:
        return None
    try:
        cleanup = StorageCleanup(storage_root=Path(os.getenv("STORAGE_PATH", "./storage")), policy=policy)
        items = [
            item for item in cleanup.plan_intermediates(store)
            if item.kind in {"audio_wav", "proxy_video"}
        ]
        return cleanup.execute(items, dry_run=False, store=None)
    except Exception as exc:  # noqa: BLE001
        logger.error("cleanup_after_analyze_failed", error=str(exc))
        return None
