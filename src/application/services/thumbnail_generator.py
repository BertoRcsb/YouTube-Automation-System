"""Generate 3 real thumbnail candidates from video frames and pick the best via Claude Vision."""

import base64
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)

FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


@dataclass
class ThumbnailCandidate:
    concept_id: str
    image_path: str
    source_timestamp: float
    text_overlay: str | None
    metrics: dict = field(default_factory=dict)


def _extract_frame(video_path: str, timestamp: float, out_path: str) -> bool:
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{timestamp:.2f}",
        "-i", video_path,
        "-frames:v", "1",
        "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
        "-q:v", "2",
        out_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    return result.returncode == 0 and Path(out_path).exists()


def _score_image(path: str) -> dict:
    from PIL import Image, ImageFilter, ImageStat

    img = Image.open(path).convert("L")
    edges = img.filter(ImageFilter.FIND_EDGES)
    sharpness = ImageStat.Stat(edges).var[0]
    contrast = ImageStat.Stat(img).stddev[0]
    brightness = ImageStat.Stat(img).mean[0]
    entropy = img.entropy()
    score = (min(sharpness, 3000.0) / 3000.0) * 0.35 + (min(contrast, 80.0) / 80.0) * 0.35 + (min(entropy, 8.0) / 8.0) * 0.3
    penalty = 0.5 if brightness < 30 or brightness > 225 else 0.0
    return {
        "sharpness": round(sharpness, 1),
        "contrast": round(contrast, 1),
        "brightness": round(brightness, 1),
        "entropy": round(entropy, 2),
        "score": round(max(score - penalty, 0.0), 4),
    }


def _load_font(size: int, preferred_paths: list[str] | None = None):
    from PIL import ImageFont

    for fp in (preferred_paths or []) + FONT_PATHS:
        if fp and Path(fp).exists():
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def _overlay_text(
    img,
    text: str,
    position: str,
    fill: str = "white",
    stroke: str = "black",
    font_paths: list[str] | None = None,
):
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    max_width = 1120
    font_size = 112
    font = _load_font(font_size, font_paths)
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    while text_w > max_width and font_size > 46:
        font_size -= 8
        font = _load_font(font_size, font_paths)
        bbox = draw.textbbox((0, 0), text, font=font)
        text_w = bbox[2] - bbox[0]
    x = 50
    y = 720 - (bbox[3] - bbox[1]) - 70 if position == "bottom" else 40
    draw.text((x, y), text, font=font, fill=fill, stroke_width=8, stroke_fill=stroke)
    return img


def _save_jpeg_under_2mb(img, out_path: str) -> None:
    quality = 90
    while quality >= 60:
        img.save(out_path, "JPEG", quality=quality)
        if Path(out_path).stat().st_size < 2 * 1024 * 1024:
            return
        quality -= 10
    img.save(out_path, "JPEG", quality=55)


def _derive_overlay_text(title: str, game: str | None) -> str:
    clean_title = title.replace(":", " ").replace("|", " ").replace("-", " ")
    if game:
        for token in game.split():
            clean_title = clean_title.replace(token, " ")
            clean_title = clean_title.replace(token.upper(), " ")
    words = [w for w in clean_title.split() if len(w) > 2][:2]
    text = " ".join(words).upper()
    if not text and game:
        text = "COMBATE"
    return text[:18]


def _brief_render_options(brief) -> dict:
    """Translate a ThumbnailBrief (object or dict) into render options.

    Patterns from competitive research (text placement/case/length, palette)
    are mirrored using the USER's identity colors/fonts -- competitor assets
    are never touched. Returns {} when brief is None so behavior is unchanged.
    """
    if brief is None:
        return {}
    data = brief if isinstance(brief, dict) else getattr(brief, "to_dict", lambda: {})()
    text_style = data.get("text_style") or {}
    identity = data.get("identity") or {}
    brand_colors = identity.get("brand_colors") or {}
    palette = data.get("color_palette") or []
    fonts = identity.get("fonts") or {}
    options: dict = {}
    # User identity wins for text colors; researched palette is the fallback.
    fill = brand_colors.get("text_fill") or (palette[0] if palette else None)
    stroke = brand_colors.get("text_stroke") or (palette[1] if len(palette) > 1 else None)
    if fill:
        options["fill"] = fill
    if stroke:
        options["stroke"] = stroke
    font_paths = [p for p in [fonts.get("primary"), fonts.get("fallback")] if p]
    if font_paths:
        options["font_paths"] = font_paths
    placement = str(text_style.get("placement", "")).lower()
    if "top" in placement:
        options["position"] = "top"
    elif "bottom" in placement:
        options["position"] = "bottom"
    try:
        max_words = int(text_style.get("max_words"))
        if max_words > 0:
            options["max_words"] = max_words
    except (TypeError, ValueError):
        pass
    return options


def generate_three(
    video_path: str,
    timestamps: list[float],
    duration: float,
    title: str,
    game: str | None,
    output_dir: str,
    brief=None,
) -> list[ThumbnailCandidate]:
    """Extract frames at the given timestamps, score them, build 3 composed variants.

    ``brief`` (optional ThumbnailBrief or its dict form) mirrors researched
    competitor patterns with the user's own visual identity; when None the
    legacy behavior is fully unchanged.
    """
    from PIL import Image, ImageEnhance, ImageOps

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    candidates_ts = [t for t in timestamps if 1.0 <= t <= max(duration - 1.0, 1.0)][:30]
    if len(candidates_ts) < 15:
        sample_count = 30 if duration >= 90 else max(6, int(duration // 3))
        candidates_ts = [duration * ((i + 1) / (sample_count + 1)) for i in range(sample_count)]

    scored: list[tuple[float, float, str]] = []
    for i, ts in enumerate(candidates_ts):
        frame_path = str(out / f"raw_{i:02d}.jpg")
        if not _extract_frame(video_path, ts, frame_path):
            continue
        metrics = _score_image(frame_path)
        scored.append((metrics["score"], ts, frame_path))

    if not scored:
        raise RuntimeError("no frames could be extracted for thumbnails")

    scored.sort(reverse=True)
    picked: list[tuple[float, float, str]] = []
    for score, ts, path in scored:
        if all(abs(ts - p[1]) >= 20.0 for p in picked):
            picked.append((score, ts, path))
        if len(picked) == 6:
            break
    while len(picked) < 6:
        picked.append(scored[len(picked) % len(scored)])

    render_options = _brief_render_options(brief)
    text = _derive_overlay_text(title, game)
    max_words = render_options.get("max_words")
    if max_words and text:
        text = " ".join(text.split()[:max_words])
    results: list[ThumbnailCandidate] = []
    concepts = [
        ("A", "clean", None),
        ("B", "text_bottom", text),
        ("C", "zoom_text_top", text),
    ]
    for (concept_id, style, overlay), (_score, ts, frame_path) in zip(concepts, picked[:3], strict=True):
        img = Image.open(frame_path).convert("RGB")
        img = ImageOps.autocontrast(img, cutoff=1)
        img = ImageEnhance.Color(img).enhance(1.25)
        if style == "zoom_text_top":
            w, h = img.size
            img = img.crop((int(w * 0.08), int(h * 0.08), int(w * 0.92), int(h * 0.92))).resize((1280, 720))
        if overlay:
            position = render_options.get(
                "position", "top" if style == "zoom_text_top" else "bottom"
            )
            img = _overlay_text(
                img,
                overlay,
                position,
                fill=render_options.get("fill", "white"),
                stroke=render_options.get("stroke", "black"),
                font_paths=render_options.get("font_paths"),
            )
        final_path = str(out / f"thumb_{concept_id}.jpg")
        _save_jpeg_under_2mb(img, final_path)
        results.append(
            ThumbnailCandidate(
                concept_id=concept_id,
                image_path=final_path,
                source_timestamp=ts,
                text_overlay=overlay,
                metrics=_score_image(final_path),
            )
        )
    return results


async def choose_best(candidates: list[ThumbnailCandidate], title: str, secret_provider) -> ThumbnailCandidate:
    """Pick the winner via Claude Vision; fallback to local metric score."""
    try:
        import anthropic

        api_key = await secret_provider.get("anthropic_api_key")
        client = anthropic.Anthropic(api_key=api_key)
        content: list = []
        for c in candidates:
            data = base64.standard_b64encode(Path(c.image_path).read_bytes()).decode()
            content.append({"type": "text", "text": f"Thumbnail {c.concept_id}:"})
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": data},
            })
        content.append({
            "type": "text",
            "text": (
                f'Video title: "{title}". You are judging YouTube gaming thumbnails. '
                "Criteria: mobile readability at small size, clear single subject, emotion/action, "
                "high contrast, text (if any) readable and not redundant with the title. "
                'Answer ONLY with JSON: {"winner": "A"|"B"|"C", "reasons": ["...", "..."]}'
            ),
        })
        message = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=300,
            messages=[{"role": "user", "content": content}],
        )
        text = "".join(block.text for block in message.content if hasattr(block, "text"))
        start = text.find("{")
        end = text.rfind("}")
        verdict = json.loads(text[start : end + 1])
        winner_id = str(verdict.get("winner", "")).strip().upper()
        for c in candidates:
            if c.concept_id == winner_id:
                c.metrics["ai_reasons"] = verdict.get("reasons", [])
                logger.info("thumbnail_winner_ai", winner=winner_id)
                return c
    except Exception as e:
        logger.warning("thumbnail_ai_selection_failed_fallback_metrics", error=str(e))
    best = max(candidates, key=lambda c: c.metrics.get("score", 0.0))
    logger.info("thumbnail_winner_metrics", winner=best.concept_id)
    return best
