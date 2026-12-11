"""Simple Short cover from the Short's own sharpest frame (spec 002 RF-09, D-04).

The frame comes from the rendered 9:16 Short itself (exactly what viewers see);
the text is the Short's own title, shortened, plus the channel signature. No AI,
no invented content. Shorts never depend on this cover (origins.md).
"""

from __future__ import annotations

import hashlib
import io
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat

from src.application.services.channel_profile import load_channel_profile
from src.application.services.daily_art import _draw_text, _fit_font
from src.infrastructure.video.ffprobe import FFProbeWrapper

COVER_SIZE = (1080, 1920)
SAMPLES = 8
MAX_BYTES = 2_000_000


def _sharpness(image: Image.Image) -> float:
    edges = image.convert("L").resize((270, 480)).filter(ImageFilter.FIND_EDGES)
    return ImageStat.Stat(edges).var[0]


def _frame_at(video: Path, seconds: float) -> Image.Image:
    run = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{seconds:.3f}", "-i", str(video),
         "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True, timeout=60, check=True,
    )
    return Image.open(io.BytesIO(run.stdout)).convert("RGB")


def _short_headline(title: str, limit: int = 26) -> str:
    words = [word for word in title.replace("|", " ").split() if not word.startswith("#")]
    text = ""
    for word in words:
        if len(f"{text} {word}".strip()) > limit:
            break
        text = f"{text} {word}".strip()
    return text.upper()


def make_short_cover(video_path: str | Path, out_path: str | Path, *, title: str) -> dict:
    video = Path(video_path)
    duration = FFProbeWrapper.probe_video(str(video)).duration_seconds
    stamps = [duration * (index + 1) / (SAMPLES + 1) for index in range(SAMPLES)]
    best, best_at, best_score = None, 0.0, -1.0
    for stamp in stamps:
        frame = _frame_at(video, stamp)
        score = _sharpness(frame)
        if score > best_score:
            best, best_at, best_score = frame, stamp, score
    if best is None:
        raise RuntimeError("nenhum quadro extraído do Short")
    canvas = best.resize(COVER_SIZE)
    width, height = COVER_SIZE
    # Dark band behind the headline at the top third, like the Short family prompt.
    shade = Image.new("L", (1, height), 0)
    for y in range(int(height * 0.34)):
        shade.putpixel((0, y), int(190 * (1 - y / (height * 0.34))))
    canvas = Image.composite(Image.new("RGB", COVER_SIZE, (0, 0, 0)), canvas, shade.resize(COVER_SIZE))
    headline = _short_headline(title)
    if headline:
        box = (int(width * 0.06), int(height * 0.07), int(width * 0.94), int(height * 0.16))
        canvas = _draw_text(canvas, headline, box, _fit_font(headline, "Anton-Regular.ttf", box[2] - box[0], box[3] - box[1]))
    box = (int(width * 0.06), int(height * 0.93), int(width * 0.94), int(height * 0.955))
    signature = load_channel_profile().signature_upper
    canvas = _draw_text(canvas, signature, box, _fit_font(signature, "Oswald-Bold.ttf", box[2] - box[0], box[3] - box[1]))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    for quality in (92, 86, 80, 72):
        buffer = io.BytesIO()
        canvas.save(buffer, "JPEG", quality=quality, optimize=True)
        if buffer.tell() <= MAX_BYTES:
            break
    with tempfile.NamedTemporaryFile(dir=out.parent, delete=False, suffix=".partial") as handle:
        handle.write(buffer.getvalue())
    Path(handle.name).replace(out)
    data = out.read_bytes()
    return {
        "path": str(out),
        "sha256": hashlib.sha256(data).hexdigest(),
        "valid": True,
        "source": "short_cover",
        "frame_seconds": round(best_at, 3),
        "headline": headline,
    }
