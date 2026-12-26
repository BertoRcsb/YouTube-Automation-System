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

from src.application.services import natural_text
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
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-ss",
            f"{seconds:.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-",
        ],
        capture_output=True,
        timeout=60,
        check=True,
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


LINE_CHARS = 26
MAX_LINES = 2


def _split_lines(text: str, limit: int = LINE_CHARS) -> list[str] | None:
    """Quebra `text` em até `MAX_LINES` linhas de `limit` caracteres, na fronteira de palavra.

    Uma linha só se o texto cabe inteiro. Com duas, escolhe a quebra que deixa as linhas
    com comprimentos mais parecidos, evitando linha com uma palavra só (órfã) quando há
    outra quebra possível. Devolve None se alguma palavra não cabe numa linha ou se nem
    duas linhas bastam. Nunca corta palavra nem frase.
    """
    words = text.split()
    if not words or any(len(word) > limit for word in words):
        return None
    joined = " ".join(words)
    if len(joined) <= limit:
        return [joined]
    if MAX_LINES < 2:
        return None
    best: tuple[tuple[int, int], list[str]] | None = None
    for cut in range(1, len(words)):
        first = " ".join(words[:cut])
        second = " ".join(words[cut:])
        if len(first) > limit or len(second) > limit:
            continue
        orphans = (cut == 1) + (len(words) - cut == 1)
        key = (orphans, abs(len(first) - len(second)))
        if best is None or key < best[0]:
            best = (key, [first, second])
    return best[1] if best else None


def _bank_line(event: str | None, key: str) -> str:
    """Frase curta do `HUMAN_BANK` que cabe numa linha do letreiro (escolha estável por `key`)."""
    phrases = [phrase for group in natural_text.HUMAN_BANK.values() for phrase in group]
    pool = natural_text.HUMAN_BANK.get(str(event or "").upper()) or tuple(phrases)
    fits = [
        phrase
        for phrase in pool
        if len(phrase) <= LINE_CHARS and not natural_text.check_natural(phrase, "capa")
    ]
    if not fits:
        fits = [
            phrase
            for phrase in phrases
            if len(phrase) <= LINE_CHARS and not natural_text.check_natural(phrase, "capa")
        ]
    start = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % len(fits)
    return fits[start].upper()


def _cover_lines(title: str, *, event: str | None = None) -> list[str]:
    """Linhas do letreiro: o próprio título (até 2 linhas de 26 caracteres) ou frase do banco.

    Título natural (passa em `check_natural(..., "capa")`, até 6 palavras, sem contar o
    nome do jogo depois do `|` nem as hashtags) é usado inteiro, quebrado nas palavras se
    passar de 26 caracteres. Se não couber em 2 linhas, rótulo de evento ou título que não
    passa, cai para uma frase curta do `HUMAN_BANK` do evento. Nunca corta frase no meio.
    """
    body = " ".join(word for word in title.split("|")[0].split() if not word.startswith("#"))
    if not natural_text.check_natural(body, "capa"):
        lines = _split_lines(body.upper())
        if lines:
            return lines
    return [_bank_line(event, title)]


def _cover_headline(title: str, *, event: str | None = None) -> str:
    """Texto do letreiro numa linha só (as linhas de `_cover_lines` separadas por espaço)."""
    return " ".join(_cover_lines(title, event=event))


def make_short_cover(
    video_path: str | Path,
    out_path: str | Path,
    *,
    title: str,
    headline: str | None = None,
    event: str | None = None,
) -> dict:
    """Draw the Short's cover. `headline` (explicit, from the caller) is used as given;
    otherwise the letreiro comes from `_cover_headline(title, event=event)`."""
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
    canvas = Image.composite(
        Image.new("RGB", COVER_SIZE, (0, 0, 0)), canvas, shade.resize(COVER_SIZE)
    )
    lines = [headline] if headline is not None else _cover_lines(title, event=event)
    lines = [line for line in lines if line]
    headline = " ".join(lines)
    left, right = int(width * 0.06), int(width * 0.94)
    if len(lines) == 1:
        box = (left, int(height * 0.07), right, int(height * 0.16))
        canvas = _draw_text(
            canvas,
            lines[0],
            box,
            _fit_font(lines[0], "Anton-Regular.ttf", right - left, box[3] - box[1]),
        )
    elif lines:
        # Two lines share one font, sized for the longest line in half of the band.
        band_top, band_bottom = int(height * 0.05), int(height * 0.20)
        line_h = (band_bottom - band_top) // len(lines)
        font = _fit_font(max(lines, key=len), "Anton-Regular.ttf", right - left, line_h)
        for index, line in enumerate(lines):
            top = band_top + index * line_h
            canvas = _draw_text(canvas, line, (left, top, right, top + line_h), font)
    box = (int(width * 0.06), int(height * 0.93), int(width * 0.94), int(height * 0.955))
    signature = load_channel_profile().signature_upper
    canvas = _draw_text(
        canvas,
        signature,
        box,
        _fit_font(signature, "Oswald-Bold.ttf", box[2] - box[0], box[3] - box[1]),
    )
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
