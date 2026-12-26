"""Fetch the channel's own live VOD for the post-live flow (resumable, quality-checked).

The owner's order allows importing the VOD of the *own* channel. The caller must
prove ownership (``verify_owner``) before anything is downloaded.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol


class DiskUsage(Protocol):
    @property
    def free(self) -> int: ...


MIN_HEIGHT = 1080
MIN_FREE_BYTES = int(float(os.getenv("DAILY_VOD_MIN_FREE_GB", "15")) * 1024**3)
NOT_READY_MARKERS = (
    "live event will begin",
    "premieres in",
    "is processing",
    "this video is private",  # transient while the VOD is being published
    "requested format is not available",  # HD tracks not processed yet
)


class VodUnavailableError(RuntimeError):
    """The VOD could not be obtained (not ready yet, wrong owner, too small...)."""


# Backwards-compatible public exception alias.
VodUnavailable = VodUnavailableError


def _probe(path: Path):
    from src.infrastructure.video.ffprobe import FFProbeWrapper

    return FFProbeWrapper.probe_video(str(path))


def fetch_own_vod(
    live_id: str,
    session_dir: Path,
    *,
    verify_owner: Callable[[str], bool | str],
    downloader=None,
    probe: Callable[[Path], object] = _probe,
    wait_seconds: int = 0,
    poll_seconds: float = 30.0,
    disk_usage: Callable[[Path], DiskUsage] = shutil.disk_usage,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Download ``live_id`` into ``<session>/source/live-<id>.mp4`` and validate it."""
    owner = verify_owner(live_id)
    if not owner:
        raise VodUnavailable("A transmissão não pertence ao canal autorizado.")
    # A boolean is enough for legacy acquisition, but cannot bind a receipt to a channel.
    channel_id = owner if isinstance(owner, str) and owner.strip() else None
    source_dir = session_dir / "source"
    target = source_dir / f"live-{live_id}.mp4"
    if target.is_file():
        info = _validated(target, probe)
        if info:
            return _with_receipt(info, target, live_id, channel_id)
        raise VodUnavailable("O arquivo VOD existente é inválido; preserve-o para revisão manual.")
    source_dir.mkdir(parents=True, exist_ok=True)
    free = disk_usage(source_dir).free
    if free < MIN_FREE_BYTES:
        raise VodUnavailable(
            f"Espaço livre insuficiente para baixar o VOD ({free // 1024**3} GB livres)."
        )
    if downloader is None:
        from src.infrastructure.video.ytdlp_downloader import YtDlpDownloader

        downloader = YtDlpDownloader()
    from src.infrastructure.video.ytdlp_downloader import YtDlpError

    deadline = time.monotonic() + max(wait_seconds, 0)
    while True:
        try:
            downloader.download_vod(live_id, target, min_height=MIN_HEIGHT)
            break
        except YtDlpError as exc:
            transient = any(marker in str(exc).lower() for marker in NOT_READY_MARKERS)
            if not transient or time.monotonic() >= deadline:
                raise VodUnavailable(
                    ("VOD ainda não disponível em HD: " if transient else "Falha no download: ")
                    + str(exc)[-300:]
                ) from exc
            sleep(min(poll_seconds, max(deadline - time.monotonic(), 0.0)))
    info = _validated(target, probe)
    if not info:
        raise VodUnavailable(f"O VOD baixado não atende {MIN_HEIGHT}p com áudio.")
    if channel_id:
        with contextlib.suppress(OSError):
            # A usable VOD is not necessarily authenticated for marker alignment.
            _write_receipt(target, live_id, channel_id)
    return _with_receipt(info, target, live_id, channel_id)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _receipt_path(path: Path) -> Path:
    return path.with_suffix(".receipt.json")


def _write_receipt(path: Path, live_id: str, channel_id: str) -> None:
    receipt = {"schema": 1, "live_id": live_id, "channel_id": channel_id, "sha256": _sha256(path)}
    target = _receipt_path(path)
    # Atomic publication; failed or partial writes must never authorize markers.
    staging = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, prefix=".vod-receipt-", delete=False
        ) as stream:
            staging = Path(stream.name)
            json.dump(receipt, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staging, target)
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)


def read_vod_receipt(path: Path, live_id: str, channel_id: str | None) -> dict | None:
    if not channel_id or path.name != f"live-{live_id}.mp4":
        return None
    try:
        receipt = json.loads(_receipt_path(path).read_text(encoding="utf-8"))
        expected = {
            "schema": 1,
            "live_id": live_id,
            "channel_id": channel_id,
            "sha256": _sha256(path),
        }
        return expected if receipt == expected else None
    except (OSError, ValueError):
        return None


def _with_receipt(info: dict, path: Path, live_id: str, channel_id: str | None) -> dict:
    return {**info, "verified_receipt": read_vod_receipt(path, live_id, channel_id)}


def _validated(path: Path, probe: Callable[[Path], object]) -> dict | None:
    try:
        meta = probe(path)
    except Exception:
        return None
    height = getattr(meta, "height", None)
    width = getattr(meta, "width", None)
    duration = getattr(meta, "duration_seconds", None)
    if (
        type(height) is not int
        or height < MIN_HEIGHT
        or type(width) is not int
        or width < 1920
        or not getattr(meta, "has_audio", False)
        or not isinstance(duration, (int, float))
        or isinstance(duration, bool)
        or not 0 < duration < float("inf")
    ):
        return None
    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "width": width,
        "height": height,
        "duration_seconds": duration,
        "origin": "own_channel_vod",
    }
