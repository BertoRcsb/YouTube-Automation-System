"""Regenerate the tiny synthetic priority-window MP4 without user media or network.

Run from the repository root: python tests/fixtures/generate_priority_window_audio.py
Uses the installed native FFmpeg. Encoder versions can change binary bytes; if
regenerated, review the decoded timeline and update the test's recorded SHA.
"""

import hashlib
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path


def render(ffmpeg: str, args: list[str]) -> None:
    with tempfile.TemporaryFile() as stderr:
        try:
            result = subprocess.run(
                [ffmpeg, "-nostdin", "-y", "-v", "error", *args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr,
                timeout=90,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            stderr.seek(0)
            raise RuntimeError(
                f"FFmpeg fixture exceeded 90s: {stderr.read().decode(errors='replace')}"
            ) from exc
        stderr.seek(0)
        if result.returncode:
            raise RuntimeError(stderr.read().decode(errors="replace"))


def main() -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg required to regenerate the real media fixture")
    output = Path(__file__).resolve().with_name("priority_window_audio.mp4")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        wav_path = root / "fixture.wav"
        video_path = root / "video.mp4"
        audio_path = root / "audio.m4a"
        mux_path = root / "mux.mp4"
        rate = 16000
        silence = bytes(rate * 2)
        tone = b"".join(
            struct.pack("<h", round(16384 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(rate)
        )
        with wave.open(str(wav_path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(silence * 8 + tone + silence * 3)
        # Encode one stream at a time. Simultaneous lavfi/audio encoding
        # has timed out on the native Windows runner, so fixture generation
        # is deliberately separate from the playback/analysis test.
        render(
            ffmpeg,
            [
                "-f",
                "lavfi",
                "-i",
                "color=black:s=160x90:r=10:d=12",
                "-an",
                "-c:v",
                "libx264",
                "-threads:v",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-t",
                "12",
                str(video_path),
            ],
        )
        render(
            ffmpeg,
            [
                "-i",
                str(wav_path),
                "-vn",
                "-c:a",
                "aac",
                "-threads:a",
                "1",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-b:a",
                "64k",
                str(audio_path),
            ],
        )
        render(
            ffmpeg,
            [
                "-i",
                str(video_path),
                "-i",
                str(audio_path),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(mux_path),
            ],
        )
        data = mux_path.read_bytes()
        if not 0 < len(data) < 100_000:
            raise RuntimeError("Unexpected fixture size")
        output.write_bytes(data)
    sys.stdout.write(f"{hashlib.sha256(data).hexdigest()}  {output.name} ({len(data)} bytes)\n")


if __name__ == "__main__":
    main()
