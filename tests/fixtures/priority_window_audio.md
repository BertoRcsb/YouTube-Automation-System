# Synthetic priority-window audio fixture

`priority_window_audio.mp4` is generated test data (no external/user media), 15,417 bytes.
Its black 160x90 H.264 video runs at 10 fps for exactly 12 seconds; AAC audio is mono,
16 kHz, silence for [0,8) and [9,12) seconds, and an isolated 440 Hz test tone for
[8,9). The PCM source is deterministic: 192,000 signed 16-bit little-endian samples;
the tone amplitude is 16,384.

SHA-256: `4dd46aef367e7c32d439e90f65c3ff93ac97528fe7c3bfa50b899af4557bd652`.

Reproduce from the repository root using installed FFmpeg and Python:

```sh
python tests/fixtures/generate_priority_window_audio.py
ffprobe -v error -show_entries format=duration:stream=codec_type,codec_name,sample_rate,channels,width,height -of json tests/fixtures/priority_window_audio.mp4
pytest -vv tests/unit/test_priority_window_analysis.py
```

The checked-in media was generated on Linux with FFmpeg 7.0.2-static. The
generator encodes H.264 video and AAC audio in separate invocations, then uses
FFmpeg stream copy to mux the MP4. Re-encoding with another FFmpeg version can
change the exact bytes; review both the metadata and decoded timeline, then update
the recorded hash here and in the test intentionally if regenerated.

The regression test copies the authentic fixture into its temporary workspace and
verifies its hash, stream metadata and duration, then runs actual FFmpeg
seeking/extraction, sample analysis and cache behavior. It retains the existing
synthetic transcription boundary; this is not a test of a real Whisper model.
Fixture generation is not required at test time because simultaneous FFmpeg
audio/video encoding timed out in the native Windows runner even after shim
resolution and timeout handling were corrected. This does not claim that the
underlying Windows encoder hang has been resolved; the independently generated
video-only fixture in the same test module remains dynamic.
