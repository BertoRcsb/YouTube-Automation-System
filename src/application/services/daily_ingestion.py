"""Select a stable, complete local recording for a daily session."""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from src.infrastructure.video.ffprobe import FFProbeError, FFProbeWrapper

MEDIA_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


def _digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def _stable(path: Path) -> tuple[os.stat_result, str] | None:
    before = path.stat()
    time.sleep(0.25)
    settled = path.stat()
    if _signature(before) != _signature(settled):
        return None
    digest = _digest(path)
    after_hash = path.stat()
    if _signature(settled) != _signature(after_hash):
        return None
    return after_hash, digest


def _signature(stat: os.stat_result) -> tuple[int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def select_recording(
    *,
    sources: Sequence[Path],
    session_dir: Path,
    session_id: str,
    live_id: str | None,
    not_before: datetime | None = None,
) -> dict | None:
    """Choose the best stable recording, hashing and probing without copying it.

    Spec 016: ``DAILY_RECORDINGS_ROOT`` may also be the flat folder OBS records
    into; then only files written after ``not_before`` (the session preparation)
    are this live's recording candidates.
    """
    candidates = [(path, 2) for path in sources]
    root_name = os.getenv("DAILY_RECORDINGS_ROOT")
    if root_name:
        root = Path(root_name).expanduser().resolve()
        for directory in (root / session_id, root / live_id if live_id else None):
            if (
                directory
                and directory.is_dir()
                and not directory.is_symlink()
                and directory.resolve().parent == root
            ):
                candidates.extend(
                    (p, 3) for p in directory.iterdir() if p.is_file() and not p.is_symlink()
                )
        if not_before is not None and root.is_dir():
            floor = not_before.timestamp()
            candidates.extend(
                (p, 3)
                for p in root.iterdir()
                if p.is_file() and not p.is_symlink() and p.stat().st_mtime >= floor
            )
    local = session_dir / "source"
    if local.is_dir() and not local.is_symlink():
        candidates.extend((p, 0) for p in local.iterdir() if p.is_file() and not p.is_symlink())

    ranked = []
    seen: set[Path] = set()
    authorized_root = Path(root_name).expanduser().resolve() if root_name else None
    local_resolved = local.resolve()
    for candidate, priority in candidates:
        try:
            path = candidate.expanduser().resolve(strict=True)
            if (
                path in seen
                or path.suffix.lower() not in MEDIA_SUFFIXES
                or not path.is_file()
                or path.stem.lower().endswith((".partial", ".part", ".tmp"))
            ):
                continue
            seen.add(path)
            stable = _stable(path)
            if stable is None or stable[0].st_size <= 0:
                continue
            stat, digest = stable
            probe = FFProbeWrapper.probe_video(str(path))
            if (
                probe.duration_seconds <= 0
                or probe.width <= 0
                or probe.height <= 0
                or probe.fps <= 0
            ):
                continue
            data = asdict(probe)
            origin = (
                "session_source"
                if path.parent == local_resolved
                else "recordings_root"
                if authorized_root and path.is_relative_to(authorized_root)
                else "provided"
            )
            result = {
                "path": str(path),
                "sha256": digest,
                "size_bytes": stat.st_size,
                "duration_seconds": probe.duration_seconds,
                "width": probe.width,
                "height": probe.height,
                "fps": probe.fps,
                "codec_video": probe.codec_video,
                "codec_audio": probe.codec_audio,
                "has_audio": probe.has_audio,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
                "origin": origin,
                "completeness": "container_duration_available",
                "probe": data,
                "integrity_check": "stable_sha256_and_ffprobe",
                "selection": "source priority, native resolution, audio, duration, FPS and file size",
            }
            # The configured export directory precedes local fallbacks. Compare
            # native quality, audio and coverage within each source tier.
            score = (
                priority,
                int(probe.width >= 3840 and probe.height >= 2160),
                probe.width * probe.height,
                int(probe.has_audio),
                probe.duration_seconds,
                probe.fps,
                stat.st_size,
            )
            ranked.append((score, str(path), result))
        except (FFProbeError, OSError, RuntimeError, ValueError, TypeError):
            continue
    if not ranked:
        return None
    best_score = max(item[0] for item in ranked)
    return min((item for item in ranked if item[0] == best_score), key=lambda item: item[1])[2]
