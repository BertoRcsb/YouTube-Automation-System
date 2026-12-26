"""Real short renders and deliberate failures for the delivery contract."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from src.infrastructure.video import render
from src.infrastructure.video.binaries import media_binary
from src.infrastructure.video.render_process import RenderStalledError, run_ffmpeg


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source.mp4"
    graph = (
        "color=c=red:s=160x90:r=60:d=1[r];"
        "color=c=green:s=160x90:r=60:d=1[g];"
        "color=c=blue:s=160x90:r=60:d=1[b];"
        "[r][g][b]concat=n=3:v=1:a=0[out0];"
        "sine=frequency=440:sample_rate=44100:duration=3[out1]"
    )
    subprocess.run(
        [
            media_binary("ffmpeg"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            graph,
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-threads",
            "1",
            "-r",
            "60",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    # A real environment variable directs the renderer to an isolated disk lock.
    previous = os.environ.get("RENDER_LOCK_PATH")
    os.environ["RENDER_LOCK_PATH"] = str(tmp_path / "global.lock")
    try:
        yield path
    finally:
        if previous is None:
            os.environ.pop("RENDER_LOCK_PATH", None)
        else:
            os.environ["RENDER_LOCK_PATH"] = previous


def do_render(source, tmp_path, **kwargs):
    return render.render_edit_plan(
        str(source),
        str(tmp_path / "final.mp4"),
        [(2, 3), (0, 1), (2, 2.5)],
        str(tmp_path / "work"),
        options=render.RenderOptions(threads=1, block_seconds=1),
        **kwargs,
    )


def _assert_native_render_refusal(source, tmp_path):
    """Native render requests must leave original delivery and cache untouched."""
    original = source.read_bytes()
    destination = tmp_path / "final.mp4"
    destination.write_bytes(original)
    work = tmp_path / "work"
    work.mkdir()
    cache = work / "existing-cache.bin"
    cache.write_bytes(b"verified previous cache")
    with pytest.raises(
        render.RenderError,
        match="resumable rendering requires Linux/WSL; native Windows is unsupported",
    ):
        do_render(source, tmp_path)
    assert source.read_bytes() == original
    assert destination.read_bytes() == original
    assert cache.read_bytes() == b"verified previous cache"
    assert set(work.iterdir()) == {cache}
    assert render.render_status(str(work))["status"] == "PENDING"
    assert not (tmp_path / "global.lock").exists()


def _native_source_fixture(tmp_path):
    path = tmp_path / "source.mp4"
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "priority_window_audio.mp4"
    path.write_bytes(fixture.read_bytes())
    return path


def test_order_short_range_audio_and_real_delivery(source, tmp_path):
    if os.name == "nt":
        _assert_native_render_refusal(source, tmp_path)
        return
    output = do_render(source, tmp_path)
    state = render.render_status(str(tmp_path / "work"))
    assert state["status"] == "DONE"
    assert state["result"]["duration_seconds"] == pytest.approx(2.5, abs=0.03)
    assert state["result"]["decoded_frames"] == 150
    assert state["result"]["has_audio"]
    assert state["result"]["full_decode_verified"]
    # Verify the actual scene order: late blue opening, earlier red, repeated blue.
    for position, dominant in [(0.1, 2), (1.1, 0), (2.1, 2)]:
        raw = subprocess.run(
            [
                media_binary("ffmpeg"),
                "-v",
                "error",
                "-ss",
                str(position),
                "-i",
                output,
                "-frames:v",
                "1",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ],
            capture_output=True,
            check=True,
            timeout=15,
        ).stdout
        assert raw[dominant] > 180
        assert sum(raw[i] for i in range(3) if i != dominant) < 40
    streams = json.loads(
        subprocess.run(
            [media_binary("ffprobe"), "-v", "error", "-show_streams", "-of", "json", output],
            capture_output=True,
            check=True,
            text=True,
        ).stdout
    )["streams"]
    starts = [float(s["start_time"]) for s in streams]
    ends = [float(s["start_time"]) + float(s["duration"]) for s in streams]
    assert max(starts) - min(starts) < 0.025
    assert max(ends) - min(ends) < 0.025


def test_interruption_preserves_destination_and_resumes_blocks(source, tmp_path):
    if os.name == "nt":
        _assert_native_render_refusal(source, tmp_path)
        return
    destination = tmp_path / "final.mp4"
    previous_delivery = source.read_bytes()
    destination.write_bytes(previous_delivery)
    work = tmp_path / "work"
    # Many ordered blocks keep the real FFmpeg worker active long enough to
    # interrupt it after the first checksum-verified block has been committed.
    segments = [(2, 3), (0, 1), (2, 2.5)] * 4
    script = """
import json
import sys
from src.infrastructure.video import render

render.render_edit_plan(
    sys.argv[1], sys.argv[2], [tuple(item) for item in json.loads(sys.argv[4])],
    sys.argv[3], options=render.RenderOptions(threads=1, block_seconds=1),
)
"""
    worker = subprocess.Popen(
        [
            sys.executable,
            "-c",
            script,
            str(source),
            str(destination),
            str(work),
            json.dumps(segments),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 45
        first = None
        while worker.poll() is None and time.monotonic() < deadline:
            first = next((work / "blocks").glob("*/block-0000.json"), None)
            if first is not None:
                break
            time.sleep(0.01)
        assert first is not None and worker.poll() is None, "worker did not commit its first block"
        worker.send_signal(signal.SIGINT)
        assert worker.wait(timeout=15) != 0
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait(timeout=5)
    assert destination.read_bytes() == previous_delivery
    assert render.render_status(str(work))["status"] == "INTERRUPTED"
    block = first.with_suffix(".mkv")
    modified = block.stat().st_mtime_ns
    digest = render.file_sha256(block)
    assert json.loads(first.read_text())["sha256"] == digest

    render.render_edit_plan(
        str(source),
        str(destination),
        segments,
        str(work),
        options=render.RenderOptions(threads=1, block_seconds=1),
    )
    assert block.stat().st_mtime_ns == modified
    assert render.file_sha256(block) == digest
    assert render.render_status(str(work))["status"] == "DONE"


def test_corrupt_block_is_not_reused(source, tmp_path):
    if os.name == "nt":
        _assert_native_render_refusal(source, tmp_path)
        return
    do_render(source, tmp_path)
    first = next((tmp_path / "work" / "blocks").glob("*/block-0000.mkv"))
    first.write_bytes(b"damaged")
    do_render(source, tmp_path)
    assert first.stat().st_size > 100
    saved = json.loads(first.with_suffix(".json").read_text())
    assert saved["sha256"] == render.file_sha256(first)


def test_cache_identity_includes_order(source, tmp_path):
    if os.name == "nt":
        _assert_native_render_refusal(source, tmp_path)
        return
    do_render(source, tmp_path)
    previous = render.render_status(str(tmp_path / "work"))["fingerprint"]
    render.render_edit_plan(
        str(source),
        str(tmp_path / "final.mp4"),
        [(0, 1), (2, 3), (2, 2.5)],
        str(tmp_path / "work"),
        options=render.RenderOptions(threads=1, block_seconds=1),
    )
    assert render.render_status(str(tmp_path / "work"))["fingerprint"] != previous


def test_missing_binary_is_immediate_clear_failure(source, tmp_path):
    original = source.read_bytes()
    script = """
import sys
from src.infrastructure.video import render

try:
    render.render_edit_plan(sys.argv[1], sys.argv[2], [(0, 1)], sys.argv[3])
except render.RenderError as exc:
    print(exc)
    sys.exit(1)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            str(source),
            str(tmp_path / "final.mp4"),
            str(tmp_path / "work"),
        ],
        env={**os.environ, "FFMPEG_BINARY": str(tmp_path / "missing" / "ffmpeg")},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 1
    if os.name == "nt":
        assert result.stdout.strip() == (
            "resumable rendering requires Linux/WSL; native Windows is unsupported"
        )
        assert source.read_bytes() == original
        assert render.render_status(str(tmp_path / "work"))["status"] == "PENDING"
        assert not (tmp_path / "work").exists()
        assert not (tmp_path / "final.mp4").exists()
        return
    assert "ffmpeg unavailable" in result.stdout
    assert render.render_status(str(tmp_path / "work"))["status"] == "FAILED"
    assert not (tmp_path / "final.mp4").exists()


def test_repeated_heartbeat_does_not_hide_stall(tmp_path):
    # POSIX pipe polling and process-group signals are only valid on the
    # supported worker platform. Native Windows exercises public refusal.
    if os.name == "nt":
        _assert_native_render_refusal(_native_source_fixture(tmp_path), tmp_path)
        return
    script = "import time\nwhile True:\n print('out_time_us=0\\nframe=0\\nprogress=continue',flush=True)\n time.sleep(.02)"
    started = time.monotonic()
    with pytest.raises(RenderStalledError, match="No progress"):
        run_ffmpeg(
            [sys.executable, "-u", "-c", script],
            tmp_path / "hung.log",
            on_progress=lambda _: None,
            stall_seconds=0.3,
            timeout_seconds=3,
        )
    assert time.monotonic() - started < 3


def test_dead_pid_is_reported_as_interrupted(tmp_path):
    state_path = tmp_path / "render-state.json"
    state = {
        "status": "RUNNING",
        "pid": 999999999,
        "process_identity": "dead",
    }
    if os.name == "nt":
        # Read a real persisted state from a copied Linux/WSL workspace.
        # Native Windows does not run the worker that writes this state.
        state_path.write_text(json.dumps(state), encoding="utf-8")
    else:
        render.atomic_json(state_path, state)
    assert render.render_status(str(tmp_path))["status"] == "INTERRUPTED"


def test_same_work_directory_cannot_run_twice(source, tmp_path):
    if os.name == "nt":
        _assert_native_render_refusal(source, tmp_path)
        return
    work = tmp_path / "work"
    work.mkdir()
    with (
        render._lock(work / "render.lock"),
        pytest.raises(render.RenderError, match="already running"),
    ):
        do_render(source, tmp_path)


def test_background_cli_reaches_verified_done(source, tmp_path):
    from click.testing import CliRunner

    from src.interfaces.cli.media_commands import media_group

    job = tmp_path / "job.json"
    destination = tmp_path / "background.mp4"
    work = tmp_path / "bg-work"
    data = {
        "source": str(source),
        "output": str(destination),
        "work_dir": str(work),
        "segments": [[2, 3], [0, 0.5]],
        "options": {"threads": 1},
    }
    if os.name == "nt":
        original = source.read_bytes()
        destination.write_bytes(original)
        work.mkdir()
        cache = work / "existing-cache.bin"
        cache.write_bytes(b"verified previous cache")
        job.write_text(json.dumps(data), encoding="utf-8")
        job_before = job.read_bytes()
        result = CliRunner().invoke(media_group, ["render-plan", str(job), "--background"])
        assert result.exit_code == 1, result.output
        assert (
            "resumable rendering requires Linux/WSL; native Windows is unsupported" in result.output
        )
        assert source.read_bytes() == original
        assert destination.read_bytes() == original
        assert cache.read_bytes() == b"verified previous cache"
        assert job.read_bytes() == job_before
        assert set(work.iterdir()) == {cache}
        assert render.render_status(str(work))["status"] == "PENDING"
        return
    render.atomic_json(job, data)
    result = CliRunner().invoke(media_group, ["render-plan", str(job), "--background"])
    assert result.exit_code == 0, result.output
    started = time.monotonic()
    while time.monotonic() - started < 45:
        state = render.render_status(str(tmp_path / "bg-work"))
        if state["status"] in {"DONE", "FAILED", "INTERRUPTED"}:
            break
        time.sleep(0.1)
    assert state["status"] == "DONE", state
    assert state["result"]["decoded_frames"] == 90


def test_orphan_child_keeps_lock_until_exit(tmp_path):
    """An abruptly killed worker cannot overlap a still-writing child."""
    # The POSIX inherited descriptor/kill semantics cannot be emulated
    # on native Windows; verify that the public renderer refuses instead.
    if os.name == "nt":
        _assert_native_render_refusal(_native_source_fixture(tmp_path), tmp_path)
        return
    lock = tmp_path / "orphan.lock"
    ready = tmp_path / "child.ready"
    stop = tmp_path / "child.stop"
    child = (
        "import sys,time; from pathlib import Path; "
        "Path(sys.argv[1]).touch(); deadline=time.monotonic()+10; "
        "exec('while not Path(sys.argv[2]).exists() and time.monotonic()<deadline:"
        "\\n time.sleep(.02)')"
    )
    worker_code = """
import sys
from pathlib import Path
from src.infrastructure.video.render import _lock
from src.infrastructure.video.render_process import run_ffmpeg
with _lock(Path(sys.argv[1])) as fd:
    run_ffmpeg([sys.executable, '-c', sys.argv[2], sys.argv[3], sys.argv[4]],
               Path(sys.argv[1] + '.log'), on_progress=lambda _: None,
               pass_fds=(fd,), timeout_seconds=15)
"""
    worker = subprocess.Popen(
        [sys.executable, "-c", worker_code, str(lock), child, str(ready), str(stop)]
    )
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists()
        worker.kill()
        worker.wait(timeout=5)
        with pytest.raises(render.RenderError, match="already running"), render._lock(lock):
            pass
        stop.touch()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                with render._lock(lock):
                    return
            except render.RenderError:
                time.sleep(0.02)
        pytest.fail("orphan process did not release its inherited lock")
    finally:
        stop.touch()
        if worker.poll() is None:
            worker.kill()
            worker.wait(timeout=5)
