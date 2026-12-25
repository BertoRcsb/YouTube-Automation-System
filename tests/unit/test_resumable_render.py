"""Real short renders and deliberate failures for the delivery contract."""

import json
import subprocess
import sys
import time

import pytest

from src.infrastructure.video import render
from src.infrastructure.video.binaries import media_binary
from src.infrastructure.video.render_process import RenderStalledError, run_ffmpeg


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER_LOCK_PATH", str(tmp_path / "global.lock"))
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
    return path


def do_render(source, tmp_path, **kwargs):
    return render.render_edit_plan(
        str(source),
        str(tmp_path / "final.mp4"),
        [(2, 3), (0, 1), (2, 2.5)],
        str(tmp_path / "work"),
        options=render.RenderOptions(threads=1, block_seconds=1),
        **kwargs,
    )


def test_order_short_range_audio_and_real_delivery(source, tmp_path):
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


def test_interruption_preserves_destination_and_resumes_blocks(source, tmp_path, monkeypatch):
    real_runner = render.run_ffmpeg
    calls = 0

    def interrupt(command, log, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise KeyboardInterrupt("deliberate interruption")
        return real_runner(command, log, **kwargs)

    destination = tmp_path / "final.mp4"
    destination.write_bytes(b"previous delivery must survive failure")
    monkeypatch.setattr(render, "run_ffmpeg", interrupt)
    with pytest.raises(KeyboardInterrupt):
        do_render(source, tmp_path)
    assert destination.read_bytes() == b"previous delivery must survive failure"
    assert render.render_status(str(tmp_path / "work"))["status"] == "INTERRUPTED"
    first = next((tmp_path / "work" / "blocks").glob("*/block-0000.mkv"))
    modified = first.stat().st_mtime_ns
    monkeypatch.setattr(render, "run_ffmpeg", real_runner)
    do_render(source, tmp_path)
    assert first.stat().st_mtime_ns == modified
    assert render.render_status(str(tmp_path / "work"))["status"] == "DONE"


def test_corrupt_block_is_not_reused(source, tmp_path):
    do_render(source, tmp_path)
    first = next((tmp_path / "work" / "blocks").glob("*/block-0000.mkv"))
    first.write_bytes(b"damaged")
    do_render(source, tmp_path)
    assert first.stat().st_size > 100
    saved = json.loads(first.with_suffix(".json").read_text())
    assert saved["sha256"] == render.file_sha256(first)


def test_cache_identity_includes_order(source, tmp_path):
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


def test_missing_binary_is_immediate_clear_failure(source, tmp_path, monkeypatch):
    monkeypatch.setenv("FFMPEG_BINARY", "/does-not-exist/ffmpeg")
    with pytest.raises(render.RenderError, match="ffmpeg unavailable"):
        do_render(source, tmp_path)
    assert render.render_status(str(tmp_path / "work"))["status"] == "FAILED"
    assert not (tmp_path / "final.mp4").exists()


def test_repeated_heartbeat_does_not_hide_stall(tmp_path):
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
    render.atomic_json(
        tmp_path / "render-state.json",
        {
            "status": "RUNNING",
            "pid": 999999999,
            "process_identity": "dead",
        },
    )
    assert render.render_status(str(tmp_path))["status"] == "INTERRUPTED"


def test_same_work_directory_cannot_run_twice(source, tmp_path):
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
    render.atomic_json(job, {"source": str(source), "output": str(tmp_path / "background.mp4"),
        "work_dir": str(tmp_path / "bg-work"), "segments": [[2, 3], [0, 0.5]],
        "options": {"threads": 1}})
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
    worker = subprocess.Popen([sys.executable, "-c", worker_code, str(lock),
                               child, str(ready), str(stop)])
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        assert ready.exists()
        worker.kill()
        worker.wait(timeout=5)
        with pytest.raises(render.RenderError, match="already running"):
            with render._lock(lock):
                pass
        stop.touch()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                with render._lock(lock):
                    return
            except render.RenderError:
                time.sleep(.02)
        pytest.fail("orphan process did not release its inherited lock")
    finally:
        stop.touch()
        if worker.poll() is None:
            worker.kill()
            worker.wait(timeout=5)
