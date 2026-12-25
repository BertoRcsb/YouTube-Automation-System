"""Bounded FFmpeg execution with progress, durable logs and child cleanup."""

from __future__ import annotations

import os
import select
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path


class RenderError(RuntimeError):
    """A render could not be completed or verified."""


class RenderStalledError(RenderError):
    """A subprocess stopped making progress; its current block may be retried."""


def process_identity(pid: int) -> str | None:
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return None if fields[0] == "Z" else fields[19]
    except (OSError, IndexError):
        return None


def _io_bytes(pid: int) -> int:
    try:
        rows = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/io").read_text().splitlines())
        return int(rows["rchar"]) + int(rows["wchar"])
    except (OSError, KeyError, ValueError):
        return 0


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    except ProcessLookupError:
        process.wait()


def run_ffmpeg(
    command: list[str],
    log_path: Path,
    *,
    on_progress: Callable[[dict], None],
    stall_seconds: float = 120,
    timeout_seconds: float = 1800,
    io_progress: bool = False,
    pass_fds: tuple[int, ...] = (),
) -> dict:
    """Drain stdout without blocking on lines; stderr goes directly to disk.

    Repeated heartbeats with unchanged media time do NOT reset the stall timer.
    Muxing/verification also use IO activity because faststart can stop frames.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = last_advance = last_report = time.monotonic()
    high_time = high_frame = high_io = 0
    progress: dict = {}
    pending = b""
    with log_path.open("ab", buffering=0) as error_log:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=error_log,
            start_new_session=True,
            pass_fds=pass_fds,
        )
        try:
            assert process.stdout is not None
            eof = False
            while not eof or process.poll() is None:
                if not eof and select.select([process.stdout], [], [], 0.25)[0]:
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk:
                        eof = True
                    pending += chunk
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        key, sep, value = line.decode("utf-8", "replace").strip().partition("=")
                        if sep:
                            progress[key] = value
                elif eof:
                    time.sleep(0.1)
                now = time.monotonic()
                media_time = (
                    int(progress.get("out_time_us", "0"))
                    if progress.get("out_time_us", "0").lstrip("-").isdigit()
                    else 0
                )
                frame = (
                    int(progress.get("frame", "0")) if progress.get("frame", "0").isdigit() else 0
                )
                # Subtract stdout/log bytes: repeated status lines are not useful IO.
                io_count = _io_bytes(process.pid) if io_progress else 0
                if media_time > high_time or frame > high_frame or io_count - high_io > 65536:
                    last_advance = now
                    high_time, high_frame = max(high_time, media_time), max(high_frame, frame)
                    high_io = max(high_io, io_count)
                if now - last_report >= 5:
                    on_progress(
                        {**progress, "child_pid": process.pid, "elapsed_seconds": now - started}
                    )
                    last_report = now
                if process.poll() is None and now - last_advance > stall_seconds:
                    raise RenderStalledError(f"No progress for {stall_seconds:g}s; log: {log_path}")
                if process.poll() is None and now - started > timeout_seconds:
                    raise RenderStalledError(
                        f"Render stage exceeded {timeout_seconds:g}s; log: {log_path}"
                    )
            code = process.wait()
            on_progress(
                {**progress, "child_pid": None, "elapsed_seconds": time.monotonic() - started}
            )
            if code:
                with log_path.open("rb") as handle:
                    handle.seek(max(0, log_path.stat().st_size - 2000))
                    tail = handle.read().decode("utf-8", "replace")
                error_type = RenderStalledError if code == -signal.SIGKILL else RenderError
                raise error_type(f"FFmpeg exited {code}; log: {log_path}\n{tail}")
            return progress
        finally:
            _stop(process)
            if process.stdout:
                process.stdout.close()
