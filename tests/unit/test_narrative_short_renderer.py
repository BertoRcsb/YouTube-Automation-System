import array
import shutil
import subprocess

import pytest

from src.application.services.narrative_short_renderer import (
    NarrativeRenderError,
    render_narrative_short,
)
from src.infrastructure.video.ffprobe import FFProbeWrapper

pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg binaries unavailable"
)


def _ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", *args])


def _fixture(path, *, black_bars=False, with_audio=True, size="1080x1920"):
    color = f"color=red:s={size}:r=10:d=6"
    vf = (
        "drawbox=x=0:y=0:w=iw:h=ih:color=green:t=fill:enable='between(t,2,3.999)',"
        "drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,4)'"
    )
    if black_bars:
        vf += ",drawbox=x=0:y=0:w=iw:h=400:color=black:t=fill,drawbox=x=0:y=1520:w=iw:h=400:color=black:t=fill"
    audio = (
        [
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2[a];sine=frequency=660:duration=2[b];sine=frequency=880:duration=2[c];[a][b][c]concat=n=3:v=0:a=1",
        ]
        if with_audio
        else []
    )
    # Blue at full frame is below cropdetect's luma threshold; use cyan instead.
    vf = vf.replace("color=blue", "color=cyan")
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        color,
        *audio,
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-threads",
        "2",
        "-preset",
        "ultrafast",
        *([] if not with_audio else ["-c:a", "aac"]),
        str(path),
    )


def _pixel(path, t):
    return _ffmpeg(
        "-ss",
        str(t),
        "-i",
        str(path),
        "-frames:v",
        "1",
        "-vf",
        "scale=1:1",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    )


def test_actual_native_montage_preserves_order_and_audio(tmp_path):
    source, draft = tmp_path / "source.mp4", tmp_path / "draft.mp4"
    _fixture(source, size="1920x2160")
    segments = [{"start": 0, "end": 2}, {"start": 4, "end": 6}]
    result = render_narrative_short(
        source, draft, segments, FFProbeWrapper.probe_video(str(source))
    )
    probe = FFProbeWrapper.probe_video(str(draft))
    assert (probe.width, probe.height, probe.has_audio) == (1080, 1920, True)
    assert probe.duration_seconds == pytest.approx(4, abs=0.15)
    assert result["decoded_full"] and result["upscaled"] is False
    assert result["audio"] == "original_only" and result["published"] is False
    assert result["source_crop"] == {"x": 420, "y": 120, "width": 1080, "height": 1920}

    # Distinct isolated tones prove original audio clips were joined in edit order.
    def frequency(stamp):
        samples = array.array(
            "h",
            _ffmpeg(
                "-ss",
                str(stamp),
                "-i",
                str(draft),
                "-t",
                "0.5",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "-",
            ),
        )
        return 2 * sum(a <= 0 < b for a, b in zip(samples, samples[1:], strict=False))

    assert frequency(0.5) == pytest.approx(440, abs=10)
    assert frequency(2.5) == pytest.approx(880, abs=10)
    r, g, b = _pixel(draft, 0.7)
    assert r > 180 and g < 70 and b < 70
    r, g, b = _pixel(draft, 2.7)
    assert r < 70 and g > 180 and b > 180
    with pytest.raises(NarrativeRenderError, match="overwrite"):
        render_narrative_short(source, draft, segments, FFProbeWrapper.probe_video(str(source)))


@pytest.mark.parametrize("variant", ["bars", "no_audio", "720p", "disordered"])
def test_unsupported_drafts_remain_local_plan_only(tmp_path, variant):
    source, draft = tmp_path / "source.mp4", tmp_path / "draft.mp4"
    _fixture(
        source,
        black_bars=variant == "bars",
        with_audio=variant != "no_audio",
        size="1280x720" if variant == "720p" else "1080x1920",
    )
    segments = [{"start": 0, "end": 2}, {"start": 4, "end": 6}]
    if variant == "disordered":
        segments.reverse()
    with pytest.raises(NarrativeRenderError):
        render_narrative_short(source, draft, segments, FFProbeWrapper.probe_video(str(source)))
    assert not draft.exists()
