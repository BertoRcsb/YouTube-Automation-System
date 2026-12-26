"""Real video rendering: apply KEEP segments with ffmpeg (per-segment encode + concat)."""

import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

import structlog

from src.infrastructure.file_locks import lock, unlock
from src.infrastructure.video.binaries import media_binary
from src.infrastructure.video.ffprobe import FFProbeWrapper
from src.infrastructure.video.render_process import RenderError, process_identity, run_ffmpeg

logger = structlog.get_logger(__name__)


def _probe_duration(path: str) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            path,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    try:
        return float(result.stdout.strip())
    except (ValueError, AttributeError):
        return 0.0


def verify_rendered_video(
    path: str,
    expected_min_duration: float = 1.0,
    *,
    expected_width: int | None = None,
    expected_height: int | None = None,
    expected_fps: float | None = None,
) -> dict:
    """Validate a rendered video artifact with FFprobe."""
    out = Path(path)
    if not out.exists():
        raise RenderError(f"rendered file missing: {path}")
    if out.stat().st_size <= 0:
        raise RenderError(f"rendered file is empty: {path}")

    probe = FFProbeWrapper.probe_video(str(out))
    if probe.duration_seconds < expected_min_duration:
        raise RenderError(
            f"rendered duration too short: {probe.duration_seconds:.2f}s < {expected_min_duration:.2f}s"
        )
    if probe.width <= 0 or probe.height <= 0:
        raise RenderError("rendered video has invalid resolution")
    if not probe.has_audio:
        raise RenderError("rendered video has no audio stream")
    if expected_width is not None and probe.width != expected_width:
        raise RenderError(f"rendered width changed: {probe.width} != expected {expected_width}")
    if expected_height is not None and probe.height != expected_height:
        raise RenderError(f"rendered height changed: {probe.height} != expected {expected_height}")
    if expected_fps is not None and abs(probe.fps - expected_fps) > 0.05:
        raise RenderError(f"rendered fps changed: {probe.fps:.3f} != expected {expected_fps:.3f}")

    data = asdict(probe)
    data["size_bytes"] = out.stat().st_size
    data["path"] = str(out)
    return data


def _codec_args() -> list[str]:
    codec = os.getenv("FFMPEG_VIDEO_CODEC", "libx264")
    if codec == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
    crf = os.getenv("FFMPEG_CRF", "18")
    preset = os.getenv("FFMPEG_PRESET", "veryfast")
    return ["-c:v", "libx264", "-crf", crf, "-preset", preset]


def _encode_segment(
    input_file: str, start: float, end: float, out_path: str, codec_args: list[str]
) -> None:
    duration = max(end - start, 0.1)
    timeout = max(900, int(duration * 120))
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-to",
        f"{end:.3f}",
        "-i",
        input_file,
        *codec_args,
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        out_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RenderError(f"segment encode failed: {result.stderr[-800:]}")


@dataclass(frozen=True)
class RenderOptions:
    threads: int = 2
    block_seconds: float = 120
    stall_seconds: float = 120
    timeout_seconds: float = 1800


def atomic_json(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        try:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@contextmanager
def _lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        try:
            lock(f, blocking=False)
        except BlockingIOError as exc:
            raise RenderError(f"render already running: {path}") from exc
        try:
            yield f.fileno()
        finally:
            unlock(f)


def render_status(work_dir: str) -> dict:
    try:
        state = json.loads((Path(work_dir) / "render-state.json").read_text())
    except FileNotFoundError:
        return {"status": "PENDING"}
    if not isinstance(state, dict) or not isinstance(state.get("status"), str):
        raise RenderError("invalid render state")
    if state["status"] == "RUNNING" and (
        not state.get("process_identity")
        or process_identity(state.get("pid", -1)) != state["process_identity"]
    ):
        return {**state, "status": "INTERRUPTED", "error": "render process no longer running"}
    return state


def _streams(path: Path, probe: str) -> dict:
    result = subprocess.run(
        [probe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    media = json.loads(result.stdout)
    if (
        not isinstance(media, dict)
        or not isinstance(media.get("streams"), list)
        or not isinstance(media.get("format"), dict)
    ):
        raise RenderError(f"invalid ffprobe media metadata: {path}")
    return media


def _run(stage, cmd, work, state, options, *, lock_fds=(), io_progress=False):
    state["stage"] = stage
    atomic_json(work / "render-state.json", state)

    def progress(value):
        state["progress"] = value
        atomic_json(work / "render-state.json", state)

    return run_ffmpeg(
        cmd,
        work / "logs" / (stage + ".log"),
        on_progress=progress,
        stall_seconds=options.stall_seconds,
        timeout_seconds=options.timeout_seconds,
        io_progress=io_progress,
        pass_fds=lock_fds,
    )


def render_edit_plan(
    input_file: str,
    output_file: str,
    keep_segments: list[tuple[float, float]],
    work_dir: str,
    *,
    options: RenderOptions | None = None,
) -> str:
    """Render ordered KEEP ranges, reusing only checksum-verified blocks."""
    # The resumable worker depends on POSIX process groups, pipe polling,
    # and inherited flock descriptors. Never run without those safeguards.
    if os.name == "nt":
        raise RenderError("resumable rendering requires Linux/WSL; native Windows is unsupported")
    options = options or RenderOptions()
    work = Path(work_dir).resolve()
    source = Path(input_file).resolve()
    output = Path(output_file).resolve()
    if output == source:
        raise RenderError("source and destination must differ")
    global_lock = Path(os.getenv("RENDER_LOCK_PATH", str(Path.home() / ".youtube-render.lock")))
    with _lock(work / "render.lock") as work_fd, _lock(global_lock) as global_fd:
        lock_fds = (work_fd, global_fd)
        state = {
            "status": "RUNNING",
            "pid": os.getpid(),
            "process_identity": process_identity(os.getpid()),
        }
        atomic_json(work / "render-state.json", state)
        temporary = None
        try:
            ffmpeg, ffprobe = media_binary("ffmpeg"), media_binary("ffprobe")
            for name, executable in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)):
                if not shutil.which(executable):
                    raise RenderError(f"{name} unavailable: {executable}")
            if (
                options.threads < 1
                or not math.isfinite(options.block_seconds)
                or options.block_seconds <= 0
            ):
                raise RenderError("invalid render options")
            if options.stall_seconds <= 0 or options.timeout_seconds <= 0:
                raise RenderError("invalid render timeouts")
            media = _streams(source, ffprobe)
            video = next((s for s in media["streams"] if s["codec_type"] == "video"), None)
            audio = next((s for s in media["streams"] if s["codec_type"] == "audio"), None)
            if not video or not audio:
                raise RenderError("source requires video and audio streams")
            num, den = map(int, video["r_frame_rate"].split("/"))
            fps = num / den
            duration = float(media["format"]["duration"])
            ranges = [(float(a), float(b)) for a, b in keep_segments]
            if not ranges or any(
                not math.isfinite(a)
                or not math.isfinite(b)
                or a < 0
                or b <= a
                or b > duration + 1 / fps
                for a, b in ranges
            ):
                raise RenderError("invalid keep segments")
            frame_ranges = [(round(a * fps), round(b * fps)) for a, b in ranges]
            if any(a >= b for a, b in frame_ranges):
                raise RenderError("keep segment shorter than one frame")
            step = max(1, round(options.block_seconds * fps))
            blocks = [(a2, min(a2 + step, b)) for a, b in frame_ranges for a2 in range(a, b, step)]
            codec_args = _codec_args()
            fingerprint = hashlib.sha256(
                json.dumps(
                    {
                        "version": 1,
                        "source": file_sha256(source),
                        "ranges": ranges,
                        "fps": fps,
                        "codec_args": codec_args,
                        "options": asdict(options),
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            state["fingerprint"] = fingerprint
            cache = work / "blocks" / fingerprint
            cache.mkdir(parents=True, exist_ok=True)
            chain = []
            base = [ffmpeg, "-y", "-v", "error", "-xerror", "-nostdin", "-progress", "pipe:1"]
            for i, (a, b) in enumerate(blocks):
                block = cache / f"block-{i:04d}.mkv"
                sidecar = block.with_suffix(".json")
                frames = b - a
                try:
                    valid = block.is_file() and json.loads(sidecar.read_text()) == {
                        "sha256": file_sha256(block),
                        "frames": frames,
                    }
                except (OSError, ValueError):
                    valid = False
                if not valid:
                    with tempfile.NamedTemporaryFile(
                        dir=cache, suffix=".partial.mkv", prefix=block.stem + "-", delete=False
                    ) as handle:
                        part = Path(handle.name)
                    cmd = [
                        *base,
                        "-ss",
                        f"{a / fps:.9f}",
                        "-i",
                        str(source),
                        "-map",
                        "0:v:0",
                        "-map",
                        "0:a:0",
                        "-t",
                        f"{frames / fps:.9f}",
                        "-frames:v",
                        str(frames),
                        *codec_args,
                        "-threads",
                        str(options.threads),
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "pcm_s16le",
                        str(part),
                    ]
                    try:
                        _run(f"encode-{i:04d}", cmd, work, state, options, lock_fds=lock_fds)
                        _streams(part, ffprobe)
                        os.replace(part, block)
                        atomic_json(sidecar, {"sha256": file_sha256(block), "frames": frames})
                    finally:
                        part.unlink(missing_ok=True)
                chain.append((block, frames / fps))
            concat = cache / "concat.txt"
            # Relative generated block names cannot contain quotes or traversal.
            concat.write_text("".join(f"file {p.name}\nduration {d:.9f}\n" for p, d in chain))
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=output.parent, suffix=output.suffix, prefix=".render-", delete=False
            ) as f:
                temporary = Path(f.name)
            _run(
                "mux",
                [
                    *base,
                    "-f",
                    "concat",
                    "-safe",
                    "1",
                    "-i",
                    str(concat),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-af",
                    "aresample=async=1:first_pts=0",
                    "-movflags",
                    "+faststart",
                    str(temporary),
                ],
                work,
                state,
                options,
                lock_fds=lock_fds,
                io_progress=True,
            )
            result = _streams(temporary, ffprobe)
            rv = next(s for s in result["streams"] if s["codec_type"] == "video")
            ra = next(s for s in result["streams"] if s["codec_type"] == "audio")
            expected_frames = sum(b - a for a, b in blocks)
            expected_seconds = expected_frames / fps
            verified = _run(
                "verify",
                [
                    *base,
                    "-threads",
                    str(options.threads),
                    "-i",
                    str(temporary),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                    "-f",
                    "null",
                    "-",
                ],
                work,
                state,
                options,
                lock_fds=lock_fds,
                io_progress=True,
            )
            decoded = int(verified.get("frame", 0))
            if decoded != expected_frames or (rv["width"], rv["height"]) != (
                video["width"],
                video["height"],
            ):
                raise RenderError(f"unexpected decoded video: {decoded}/{expected_frames} frames")
            if abs(float(result["format"]["duration"]) - expected_seconds) > max(0.05, 2 / fps):
                raise RenderError("unexpected rendered duration")
            starts = [float(s.get("start_time", 0)) for s in (rv, ra)]
            ends = [start + float(s["duration"]) for start, s in zip(starts, (rv, ra), strict=True)]
            if max(starts) - min(starts) > 0.05 or max(ends) - min(ends) > 0.05:
                raise RenderError("audio/video synchronization failed")
            os.replace(temporary, output)
            state["result"] = {
                "path": str(output),
                "duration_seconds": float(result["format"]["duration"]),
                "decoded_frames": decoded,
                "has_audio": True,
                "full_decode_verified": True,
                "width": rv["width"],
                "height": rv["height"],
                "fps": fps,
            }
            state["status"] = "DONE"
        except BaseException as exc:
            state["status"] = (
                "INTERRUPTED" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "FAILED"
            )
            state["error"] = str(exc)
            if not isinstance(exc, (KeyboardInterrupt, SystemExit, RenderError)):
                raise RenderError(str(exc)) from exc
            raise
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            atomic_json(work / "render-state.json", state)
    return output_file
