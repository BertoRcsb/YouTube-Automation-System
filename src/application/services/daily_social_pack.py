"""Local Instagram/TikTok package for each Short (spec 002 RF-10, D-03).

Files only: the owner uploads them in the apps. No network call, no social API.
Each Short is re-encoded explicitly (never a silent copy) keeping the source FPS,
then validated with ffprobe; captions come from the Short's own title and tags.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from src.application.services.channel_profile import load_channel_profile

CAPTION_LIMIT = 2200


def _probe(path: Path) -> dict:
    raw = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        timeout=60,
    )
    data = json.loads(raw)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    num, den = (int(x) for x in video["r_frame_rate"].split("/"))
    return {
        "width": int(video["width"]),
        "height": int(video["height"]),
        "fps": round(num / den, 3) if den else 0.0,
        "fps_raw": video["r_frame_rate"],
        "video_codec": video["codec_name"],
        "audio_codec": audio["codec_name"] if audio else None,
        "duration_seconds": float(data["format"]["duration"]),
    }


def _hashtags(tags: list[str], limit: int = 5) -> list[str]:
    out = []
    for tag in tags:
        slug = re.sub(r"[^\w]", "", str(tag).casefold())
        if slug and f"#{slug}" not in out and not slug.isdigit():
            out.append(f"#{slug}")
        if len(out) >= limit:
            break
    return out


def captions(title: str, tags: list[str]) -> dict:
    clean = " ".join(re.sub(r"#\w+", "", title).split())
    tags_line = " ".join(_hashtags(tags))
    body = f"{clean}\n\nMais no YouTube: {load_channel_profile().signature}\n\n{tags_line}".strip()
    return {
        "instagram": body[:CAPTION_LIMIT],
        "tiktok": f"{clean} {tags_line}".strip()[:CAPTION_LIMIT],
    }


def build_social_pack(row: dict, out_dir: Path) -> dict:
    source = Path(row["video_path"])
    before = _probe(source)
    if before["width"] * 16 != before["height"] * 9:
        raise ValueError("o Short precisa ser 9:16 para as redes")
    out_dir.mkdir(parents=True, exist_ok=True)
    key = str(row["candidate_id"])
    target = out_dir / f"{key}.mp4"
    partial = out_dir / f".{key}.partial.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "17",
            "-profile:v",
            "high",
            "-r",
            before["fps_raw"],
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(partial),
        ],
        check=True,
        timeout=1800,
    )
    after = _probe(partial)
    if (
        (after["width"], after["height"]) != (before["width"], before["height"])
        or after["video_codec"] != "h264"
        or after["audio_codec"] != "aac"
        or abs(after["fps"] - before["fps"]) > 0.05
    ):
        partial.unlink(missing_ok=True)
        raise RuntimeError("o MP4 das redes não passou no ffprobe (9:16, h264/aac, FPS da fonte)")
    partial.replace(target)
    texts = captions(str(row.get("title") or ""), list(row.get("tags") or []))
    manifest = {
        "candidate_id": key,
        "mp4": str(target),
        "mp4_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "probe": after,
        "instagram_caption": texts["instagram"],
        "tiktok_caption": texts["tiktok"],
        "upload": "manual nos aplicativos (spec 002 D-03)",
    }
    (out_dir / f"{key}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest
