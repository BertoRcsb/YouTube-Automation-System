"""Safe local storage cleanup after a verified publication.

This module deliberately knows nothing about mutating YouTube resources. The
only methods ever called on a `yt` client parameter are the two read-only
lookups `get_video_details` / `get_video_status`. Cleanup of local disk
artifacts is planned separately from execution so callers can dry-run,
inspect, and audit every decision before anything is deleted or archived.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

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
    def from_env(cls, env: dict[str, str] | None = None) -> CleanupPolicy:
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
    state. Makes no network calls. Collects ALL failing reasons.

    Note: The store.state dict may use either "state" (preferred, from changesets)
    or "status" (legacy) to track publication status. This function accepts both,
    preferring "state" when available.
    """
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
        # Accept both "state" (preferred, from changesets) and "status" (legacy).
        current_state = store.state.get("state") or store.state.get("status")
        if current_state not in {"VERIFIED", "VERIFIED_PARTIAL_DISTRIBUTION"}:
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


def write_publication_json(
    capture_dir: Path,
    status: str,
    video_ids: list[str],
    verified_at: str,
    processing_status: str | None = None,
    privacy_status: str | None = None,
    publish_at: str | None = None,
    payload_sha256: str | None = None,
    source_sha256: str | None = None,
) -> Path:
    """Writes PUBLICATION.json to a capture directory to mark a publication as verified.

    This file serves as the source of truth for whether a capture directory's contents
    can be safely deleted. Only directories with PUBLICATION.json containing
    status="PUBLISHED_AND_VERIFIED" are eligible for cleanup.

    Args:
        capture_dir: Path to the capture directory (e.g., storage/live_capture/<ID>)
        status: Publication status (typically "PUBLISHED_AND_VERIFIED")
        video_ids: List of YouTube video IDs that were published
        verified_at: ISO timestamp when verification was completed
        processing_status: Optional processing status from YouTube (e.g., "succeeded")
        privacy_status: Optional privacy status (e.g., "public", "private")
        publish_at: Optional scheduled publish time for shorts
        payload_sha256: Optional SHA256 of the publication payload
        source_sha256: Optional SHA256 of the source media

    Returns:
        Path to the written PUBLICATION.json file
    """
    capture_dir = Path(capture_dir)
    publication_data = {
        "status": status,
        "video_ids": video_ids,
        "verified_at": verified_at,
    }
    if processing_status is not None:
        publication_data["processing_status"] = processing_status
    if privacy_status is not None:
        publication_data["privacy_status"] = privacy_status
    if publish_at is not None:
        publication_data["publish_at"] = publish_at
    if payload_sha256 is not None:
        publication_data["payload_sha256"] = payload_sha256
    if source_sha256 is not None:
        publication_data["source_sha256"] = source_sha256

    publication_path = capture_dir / "PUBLICATION.json"
    capture_dir.mkdir(parents=True, exist_ok=True)
    publication_path.write_text(
        json.dumps(publication_data, indent=2, ensure_ascii=False, default=str)
    )
    logger.info("publication_json_written", path=str(publication_path), status=status)
    return publication_path


class StorageCleanup:
    def __init__(self, storage_root: Path, policy: CleanupPolicy, *, now: Any = time.time):
        self.storage_root = Path(storage_root).resolve()
        self.policy = policy
        self._now = now

    # Blacklist: paths that must never be deleted under any circumstances
    # Patterns are matched against paths relative to storage_root
    _BLACKLIST_PATTERNS = {
        "cookies.txt",
        "changesets/*",
        "changesets/**/*",
        "analytics/*",
        "analytics/**/*",
        "**/private_upload_state.*.json",
        "**/evidence_manifest.json",
        "**/ready_for_review.json",
        "**/publication_receipt.json",
        "**/PUBLICATION.json",
        "**/*.info.json",
    }

    def _is_blacklisted(self, path: Path) -> tuple[bool, str]:
        """Check if a path matches any blacklist pattern.

        Blacklist patterns protect critical files that must never be deleted,
        even if a planner mistakenly includes them. This is the last line of
        defense against accidental deletion of credentials or metadata.

        Returns:
            (is_blacklisted, matching_pattern)
        """
        from fnmatch import fnmatch

        # Resolve ambos os lados antes de comparar. Se o chamador passar um
        # caminho relativo e storage_root for absoluto (ou vice-versa),
        # relative_to levanta ValueError e o fallback antigo mantinha o prefixo
        # "storage/", que nenhum padrao casa -- desarmando silenciosamente a
        # ultima linha de defesa justamente para cookies.txt e changesets/.
        try:
            abs_path = path if path.is_absolute() else (Path.cwd() / path)
            abs_root = (
                self.storage_root
                if self.storage_root.is_absolute()
                else (Path.cwd() / self.storage_root)
            )
            rel_path = abs_path.resolve().relative_to(abs_root.resolve())
        except (ValueError, OSError):
            # Ainda fora da raiz: compara pelo caminho cru, mas sem o prefixo
            # da raiz, para os padroes relativos continuarem valendo.
            raw = str(path).replace("\\", "/")
            root_name = self.storage_root.name
            rel_path = Path(raw.split(f"{root_name}/", 1)[-1]) if f"{root_name}/" in raw else path

        path_str = str(rel_path).replace("\\", "/")
        path_parts = path_str.split("/")

        for pattern in self._BLACKLIST_PATTERNS:
            # Handle patterns with **/
            if pattern.startswith("**/"):
                basename_pattern = pattern[3:]
                # Check if any part of the path matches
                if fnmatch(path_str, pattern) or any(
                    fnmatch(p, basename_pattern) for p in path_parts
                ):
                    return True, pattern
            else:
                if fnmatch(path_str, pattern):
                    return True, pattern

        # Also check markdown files, which are documentation and should never be deleted
        if path.suffix == ".md":
            return True, "MARKDOWN_FILE"

        return False, ""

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

    def plan_live_capture(self, capture_dir: Path) -> list[CleanupItem]:
        """Plan cleanup for a live capture directory based on publication status.

        This planner works from the capture directory alone, without needing access
        to pipeline run state. Eligibility is determined solely by the presence and
        content of PUBLICATION.json in the capture directory.

        Rules:
        - Only proposes deletion if PUBLICATION.json exists with status="PUBLISHED_AND_VERIFIED"
        - For scheduled shorts, checks if publish_at has passed (if not passed, ineligible)
        - Proposes deletion of heavy media: source.mp4, renders, *.part, frames, audio.wav
        - PRESERVES: PUBLICATION.json, private_upload_state.*.json, evidence_manifest.json,
          ready_for_review.json, publication_receipt.json, *.info.json, markers*.json, *.md
        - Computes SHA256 before deletion and writes tombstone

        Args:
            capture_dir: Path to storage/live_capture/<capture_id>

        Returns:
            List of CleanupItem objects (may be empty if not eligible)
        """
        items: list[CleanupItem] = []
        capture_dir = Path(capture_dir).resolve()
        action: Literal["delete", "archive"] = (
            "archive" if self.policy.mode == "archive" else "delete"
        )

        # Check if PUBLICATION.json exists
        publication_file = capture_dir / "PUBLICATION.json"
        if not publication_file.exists():
            logger.info("plan_live_capture_no_publication", capture_dir=str(capture_dir))
            return items

        try:
            publication = json.loads(publication_file.read_text())
        except (OSError, json.JSONDecodeError):
            logger.warning("plan_live_capture_publication_invalid", path=str(publication_file))
            return items

        # Only proceed if status is PUBLISHED_AND_VERIFIED
        if publication.get("status") != "PUBLISHED_AND_VERIFIED":
            logger.info(
                "plan_live_capture_not_verified",
                capture_dir=str(capture_dir),
                status=publication.get("status"),
            )
            return items

        # For scheduled shorts, check if publish_at has passed
        publish_at = publication.get("publish_at")
        if publish_at:
            try:
                # Parse ISO format datetime string
                # Handle both with and without timezone info
                if "+" in publish_at or publish_at.endswith("Z"):
                    # Has timezone info - use fromisoformat (works with Z but not with +00:00)
                    publish_at_clean = publish_at.replace("Z", "+00:00")
                    publish_dt = datetime.fromisoformat(publish_at_clean)
                else:
                    publish_dt = datetime.fromisoformat(publish_at)
                now_dt = datetime.now(UTC)
                if publish_dt > now_dt:
                    logger.info(
                        "plan_live_capture_scheduled_future",
                        capture_dir=str(capture_dir),
                        publish_at=publish_at,
                    )
                    return items
            except (ValueError, TypeError):
                logger.warning("plan_live_capture_publish_at_invalid", publish_at=publish_at)
                return items

        # Capture directory is eligible. Propose deletion of heavy media.

        # Look for source.mp4 in shorts_pipeline or root
        for candidate in [
            capture_dir / "shorts_pipeline" / "source.mp4",
            capture_dir / "source.mp4",
        ]:
            if candidate.exists():
                ok, reason = self._confine(candidate)
                if ok:
                    size = candidate.stat().st_size
                    items.append(
                        CleanupItem(
                            path=candidate,
                            kind="live_capture_source",
                            size_bytes=size,
                            sha256=_sha256_file(candidate),
                            action=action,
                        )
                    )

        # Look for render outputs
        shorts_pipeline = capture_dir / "shorts_pipeline"
        if shorts_pipeline.exists():
            # Delete *.mp4 render outputs
            for rendered in shorts_pipeline.glob("rendered*.mp4"):
                ok, reason = self._confine(rendered)
                if ok:
                    size = rendered.stat().st_size
                    items.append(
                        CleanupItem(
                            path=rendered,
                            kind="live_capture_render",
                            size_bytes=size,
                            sha256=_sha256_file(rendered),
                            action=action,
                        )
                    )

            # Delete partial renders
            for partial in shorts_pipeline.glob("*.part"):
                ok, reason = self._confine(partial)
                if ok:
                    size = partial.stat().st_size
                    items.append(
                        CleanupItem(
                            path=partial,
                            kind="live_capture_partial",
                            size_bytes=size,
                            sha256=_sha256_file(partial),
                            action=action,
                        )
                    )

            # Delete frames
            frames_dir = shorts_pipeline / "frames"
            if frames_dir.exists():
                for frame in sorted(frames_dir.glob("*.jpg")):
                    ok, reason = self._confine(frame)
                    if ok:
                        items.append(self._plain_item(frame, "live_capture_frames", action))

            # Delete audio.wav
            audio_wav = shorts_pipeline / "audio.wav"
            if audio_wav.exists():
                ok, reason = self._confine(audio_wav)
                if ok:
                    items.append(self._plain_item(audio_wav, "live_capture_audio", action))

        return items

    def plan_intermediates(self, store: Any) -> list[CleanupItem]:
        items: list[CleanupItem] = []
        run_id = store.run_id
        action: Literal["delete", "archive"] = (
            "archive" if self.policy.mode == "archive" else "delete"
        )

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

    def _plain_item(
        self, path: Path, kind: str, action: Literal["delete", "archive"]
    ) -> CleanupItem:
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        return CleanupItem(path=path, kind=kind, size_bytes=size, sha256=None, action=action)

    def plan_after_publish(self, store: Any) -> list[CleanupItem]:
        items: list[CleanupItem] = []
        action: Literal["delete", "archive"] = (
            "archive" if self.policy.mode == "archive" else "delete"
        )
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
                            path=path,
                            kind="rendered_final",
                            size_bytes=size,
                            sha256=_sha256_file(path),
                            action=action,
                        )
                    )
                else:
                    items.append(
                        CleanupItem(
                            path=path,
                            kind="rendered_final",
                            size_bytes=0,
                            sha256=None,
                            action="skip",
                            reason=reason,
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
                            path=path,
                            kind="original_input",
                            size_bytes=size,
                            sha256=_sha256_file(path),
                            action=action,
                        )
                    )
                else:
                    items.append(
                        CleanupItem(
                            path=path,
                            kind="original_input",
                            size_bytes=path.stat().st_size,
                            sha256=None,
                            action="skip",
                            reason="SOURCE_OUTSIDE_ALLOWED_ROOTS",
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
        threshold_days = (
            older_than_days if older_than_days is not None else self.policy.abandoned_days
        )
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

            action: Literal["delete", "archive"] = (
                "archive" if self.policy.mode == "archive" else "delete"
            )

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
                                path=path,
                                kind="abandoned_run_media",
                                size_bytes=0,
                                sha256=None,
                                action="skip",
                                reason="OUTSIDE_STORAGE",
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
                                path=path,
                                kind="abandoned_run_media",
                                size_bytes=0,
                                sha256=None,
                                action="skip",
                                reason="OUTSIDE_STORAGE",
                            )
                        )

            result[run_id] = items

        return result

    def plan_tmp_shorts(self) -> list[CleanupItem]:
        items: list[CleanupItem] = []
        action: Literal["delete", "archive"] = (
            "archive" if self.policy.mode == "archive" else "delete"
        )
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

    def execute(
        self, items: list[CleanupItem], *, dry_run: bool, store: Any | None = None
    ) -> CleanupReport:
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

            # CRITICAL: Apply blacklist protection even if a planner mistakenly
            # included a blacklisted path. This is the final safety check.
            is_blacklisted, pattern = self._is_blacklisted(item.path)
            if is_blacklisted:
                err_msg = f"BLACKLIST_VIOLATION: {item.path} (matches pattern: {pattern})"
                report.errors.append(err_msg)
                logger.error("blacklist_violation_blocked", path=str(item.path), pattern=pattern)
                # Convert to skip to prevent deletion
                skip_item = CleanupItem(
                    path=item.path,
                    kind=item.kind,
                    size_bytes=0,
                    sha256=None,
                    action="skip",
                    reason=f"BLACKLIST_VIOLATION: {pattern}",
                )
                report.items.append(skip_item)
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
            if any(err for err in report.errors if str(item.path) in err):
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


def reconcile_live_capture_publication(
    capture_dir: Path, upload_state: dict[str, Any], *, now: Any = time.time
) -> bool:
    """Reconcile a live capture's publication state by re-reading remote status.

    If the upload state shows processing_status="succeeded" and other conditions
    match (privacy, publish time), promotes SCHEDULED to PUBLISHED_AND_VERIFIED
    and writes PUBLICATION.json.

    This function only reads remote state (from locally cached upload_state dict),
    never makes YouTube API calls.

    Args:
        capture_dir: Path to storage/live_capture/<capture_id>
        upload_state: The private_upload_state.*.json content as a dict
        now: Time function for testing (defaults to time.time)

    Returns:
        True if promotion occurred (PUBLICATION.json was written), False otherwise
    """
    current_status = upload_state.get("status", "")
    if current_status != "SCHEDULED":
        logger.info(
            "reconcile_live_capture_not_scheduled",
            capture_dir=str(capture_dir),
            current_status=current_status,
        )
        return False

    processing = upload_state.get("processing", {})
    if processing.get("processing_status") != "succeeded":
        logger.info(
            "reconcile_live_capture_processing_incomplete",
            capture_dir=str(capture_dir),
            processing_status=processing.get("processing_status"),
        )
        return False

    # Check if publish_at (if present) has passed
    scheduled_at_utc = upload_state.get("scheduled_at_utc")
    if scheduled_at_utc:
        try:
            # Parse ISO format datetime string
            if "+" in scheduled_at_utc or scheduled_at_utc.endswith("Z"):
                scheduled_at_clean = scheduled_at_utc.replace("Z", "+00:00")
                publish_dt = datetime.fromisoformat(scheduled_at_clean)
            else:
                publish_dt = datetime.fromisoformat(scheduled_at_utc)
            now_dt = datetime.now(UTC)
            if publish_dt > now_dt:
                logger.info(
                    "reconcile_live_capture_scheduled_future",
                    capture_dir=str(capture_dir),
                    scheduled_at=scheduled_at_utc,
                )
                return False
        except (ValueError, TypeError):
            logger.warning(
                "reconcile_live_capture_scheduled_at_invalid", scheduled_at=scheduled_at_utc
            )
            return False

    # Extract video_id from the upload state
    video_id = upload_state.get("video_id")
    if not video_id:
        logger.warning("reconcile_live_capture_no_video_id", capture_dir=str(capture_dir))
        return False

    # Promotion: write PUBLICATION.json
    write_publication_json(
        capture_dir,
        status="PUBLISHED_AND_VERIFIED",
        video_ids=[video_id],
        verified_at=datetime.now(UTC).isoformat(),
        processing_status=processing.get("processing_status"),
        privacy_status=upload_state.get("privacy_status"),
        publish_at=upload_state.get("scheduled_at_utc"),
        payload_sha256=upload_state.get("payload_sha256"),
        source_sha256=upload_state.get("render_sha256"),
    )
    logger.info("reconcile_live_capture_promoted", capture_dir=str(capture_dir), video_id=video_id)
    return True


class _DeferredCleanupStats(TypedDict):
    resumed: int
    still_pending: int
    errors: list[str]


class _ArchiveExpiryStats(TypedDict):
    deleted_count: int
    freed_bytes: int
    errors: list[str]


def resume_deferred_cleanups(
    storage_root: Path, policy: CleanupPolicy, *, now: Any = time.time
) -> dict[str, Any]:
    """Resume cleanup operations deferred by grace_hours > 0.

    Scans storage/pipeline_runs/*/state.json for cleanup entries with status="PENDING"
    and eligible_at timestamp. If grace period has elapsed, performs the cleanup.

    Args:
        storage_root: Path to storage root
        policy: CleanupPolicy (must have grace_hours config)
        now: Time function for testing

    Returns:
        Dict with stats: {"resumed": count, "still_pending": count, "errors": [...]}
    """
    result: _DeferredCleanupStats = {
        "resumed": 0,
        "still_pending": 0,
        "errors": [],
    }

    if not policy.grace_hours or policy.grace_hours <= 0:
        return dict(result)

    runs_root = storage_root / "pipeline_runs"
    if not runs_root.exists():
        return dict(result)

    grace_seconds = policy.grace_hours * 3600
    current_time = now()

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

        cleanup = state.get("outputs", {}).get("cleanup", {})
        if not cleanup or cleanup.get("status") != "PENDING":
            continue

        eligible_at_str = cleanup.get("eligible_at")
        if not eligible_at_str:
            continue

        try:
            # Parse ISO format datetime string
            if "+" in eligible_at_str or eligible_at_str.endswith("Z"):
                eligible_at_clean = eligible_at_str.replace("Z", "+00:00")
                eligible_dt = datetime.fromisoformat(eligible_at_clean)
            else:
                eligible_dt = datetime.fromisoformat(eligible_at_str)
            # Convert to timestamp for comparison
            eligible_ts = eligible_dt.timestamp()
            if current_time < eligible_ts + grace_seconds:
                result["still_pending"] += 1
                continue
        except (ValueError, TypeError, AttributeError):
            logger.warning("resume_deferred_cleanups_invalid_eligible_at", run_id=run_dir.name)
            continue

        # Grace period has elapsed. Re-run the cleanup with force flag.
        view = _RunStateView(state, run_dir.name, run_dir, state_path)
        try:
            cleanup_svc = StorageCleanup(storage_root, policy, now=now)
            items = cleanup_svc.plan_intermediates(view) + cleanup_svc.plan_after_publish(view)
            if items:
                cleanup_svc.execute(items, dry_run=False, store=view)
                result["resumed"] += 1
                logger.info("resume_deferred_cleanups_executed", run_id=run_dir.name)
        except Exception as exc:
            result["errors"].append(f"Failed to resume cleanup for {run_dir.name}: {exc}")
            logger.error("resume_deferred_cleanups_failed", run_id=run_dir.name, error=str(exc))

    return dict(result)


def expire_archive_entries(
    storage_root: Path, policy: CleanupPolicy, *, now: Any = time.time
) -> dict[str, Any]:
    """Expire archived files that exceed the TTL configured in policy.archive_ttl_days.

    Scans storage/archive/*/YYYY-MMDDTHHMMSZ/* for directories older than the TTL
    and deletes them.

    Args:
        storage_root: Path to storage root
        policy: CleanupPolicy (must have archive_ttl_days config)
        now: Time function for testing

    Returns:
        Dict with stats: {"deleted_count": count, "freed_bytes": int, "errors": [...]}
    """
    result: _ArchiveExpiryStats = {
        "deleted_count": 0,
        "freed_bytes": 0,
        "errors": [],
    }

    if policy.archive_ttl_days <= 0:
        return dict(result)

    def reject(path: Path) -> None:
        result["errors"].append(f"Refused unsafe archive path: {path}")
        logger.warning("archive_path_refused", path=str(path))

    def direct_directory(path: Path, parent: Path) -> bool:
        # Check both the lexical path and its real target. Never descend through
        # a symlink, including symlinks pointing elsewhere inside the archive.
        try:
            return (
                not path.is_symlink()
                and path.is_dir()
                and path.resolve(strict=True).parent == parent
            )
        except (OSError, RuntimeError):
            return False

    archive_root = storage_root / "archive"
    if storage_root.is_symlink() or archive_root.is_symlink():
        reject(archive_root)
        return dict(result)
    if not archive_root.exists():
        return dict(result)
    resolved_storage = storage_root.resolve()
    if not direct_directory(archive_root, resolved_storage):
        reject(archive_root)
        return dict(result)
    archive_root = archive_root.resolve()

    ttl_seconds = policy.archive_ttl_days * 86400
    current_time = now()

    for run_dir in sorted(archive_root.iterdir()):
        if run_dir.is_symlink() or (
            run_dir.is_dir() and not direct_directory(run_dir, archive_root)
        ):
            reject(run_dir)
            continue
        if not run_dir.is_dir():
            continue

        for timestamp_dir in sorted(run_dir.iterdir()):
            if timestamp_dir.is_symlink() or (
                timestamp_dir.is_dir() and not direct_directory(timestamp_dir, run_dir)
            ):
                reject(timestamp_dir)
                continue
            if not timestamp_dir.is_dir():
                continue

            try:
                mtime = timestamp_dir.stat().st_mtime
            except OSError:
                continue

            if current_time < mtime + ttl_seconds:
                continue

            # TTL has expired, delete this timestamp directory
            try:
                # Recheck confinement before inspecting and again before removing.
                if (
                    not direct_directory(archive_root, resolved_storage)
                    or not direct_directory(run_dir, archive_root)
                    or not direct_directory(timestamp_dir, run_dir)
                ):
                    reject(timestamp_dir)
                    continue
                freed_bytes = 0
                for file_path in timestamp_dir.rglob("*"):
                    if not file_path.is_symlink() and file_path.is_file():
                        with contextlib.suppress(OSError):
                            freed_bytes += file_path.stat().st_size
                if (
                    not direct_directory(archive_root, resolved_storage)
                    or not direct_directory(run_dir, archive_root)
                    or not direct_directory(timestamp_dir, run_dir)
                ):
                    reject(timestamp_dir)
                    continue
                shutil.rmtree(timestamp_dir)
                result["freed_bytes"] += freed_bytes
                result["deleted_count"] += 1
                logger.info("archive_entry_expired", path=str(timestamp_dir))
            except OSError as exc:
                result["errors"].append(f"Failed to delete {timestamp_dir}: {exc}")
                logger.error(
                    "archive_entry_deletion_failed", path=str(timestamp_dir), error=str(exc)
                )

    return dict(result)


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

        cleanup = StorageCleanup(
            storage_root=Path(os.getenv("STORAGE_PATH", "./storage")), policy=policy
        )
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


def cleanup_after_render(
    store: Any, work_dir: Path, *, policy: CleanupPolicy | None = None
) -> CleanupReport | None:
    policy = policy or CleanupPolicy.from_env()
    if not policy.eager_intermediates:
        return None
    try:
        cleanup = StorageCleanup(
            storage_root=Path(os.getenv("STORAGE_PATH", "./storage")), policy=policy
        )
        items = [item for item in cleanup.plan_intermediates(store) if item.kind == "render_work"]
        return cleanup.execute(items, dry_run=False, store=None)
    except Exception as exc:  # noqa: BLE001
        logger.error("cleanup_after_render_failed", error=str(exc))
        return None


def cleanup_after_analyze(
    store: Any, working_dir: Path, *, policy: CleanupPolicy | None = None
) -> CleanupReport | None:
    policy = policy or CleanupPolicy.from_env()
    if not policy.eager_intermediates:
        return None
    try:
        cleanup = StorageCleanup(
            storage_root=Path(os.getenv("STORAGE_PATH", "./storage")), policy=policy
        )
        items = [
            item
            for item in cleanup.plan_intermediates(store)
            if item.kind in {"audio_wav", "proxy_video"}
        ]
        return cleanup.execute(items, dry_run=False, store=None)
    except Exception as exc:  # noqa: BLE001
        logger.error("cleanup_after_analyze_failed", error=str(exc))
        return None
