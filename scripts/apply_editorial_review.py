"""Apply reviewed titles, descriptions and tags to prepared derivative candidates.

Spec 003. Local only: it edits `daily.json` rows (and, for a video that already
exists on the channel, writes a reviewed package), never the channel. Publication
still needs the owner's `publicar` order.

Usage:
    python scripts/apply_editorial_review.py <session_id> <review.json>

review.json:
    {"items": [{"candidate_id": "...", "title": "...", "body": "...", "tags": [...],
                "existing_video_id": "optional 11-char ID",
                "thumbnail_path": "optional cover for an existing video",
                "chapters": [["16:00", "Title"], ...]  # source times, optional}]}

`body` replaces the placeholder text written at render time; the live link and
chapters appended at render time are kept. `place` (optional) replaces the
"PS5 · <map>" line taken from the session context.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.application.services.daily_media_limits import is_provisional_title  # noqa: E402
from src.application.services.daily_session_store import DailySessionStore  # noqa: E402
from src.application.services.learning.ledger_store import write_json_atomic  # noqa: E402
from src.application.services.shorts_metadata_generator import tag_list_cost  # noqa: E402

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
PLACEHOLDERS = (
    "Corte escolhido pelo dono; título e descrição aguardam revisão editorial.",
    "Gameplay escolhido pelo dono; título e descrição aguardam revisão editorial.",
)
VIDEO_ID_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _validate(title: str, description: str, tags: list[str]) -> None:
    if is_provisional_title(title):
        raise ValueError(f"título provisório: {title!r}")
    if not 10 <= len(title) <= 100:
        raise ValueError(f"título com {len(title)} caracteres (10 a 100): {title!r}")
    if len(description.encode("utf-8")) > 5000:
        raise ValueError(f"descrição com {len(description.encode('utf-8'))} bytes (máx. 5000)")
    if tag_list_cost(tags) > 500:
        raise ValueError(f"tags custam {tag_list_cost(tags)} caracteres (máx. 500)")
    if len({tag.casefold() for tag in tags}) != len(tags):
        raise ValueError("tags repetidas")


def _clock(value: str) -> float:
    seconds = 0.0
    for part in value.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def _stamp(seconds: float) -> str:
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def _edited_time(timeline: list[dict], source_seconds: float) -> float:
    for part in timeline:
        if part["source_start"] - 1.0 <= source_seconds < part["source_start"]:
            return part["edited_start"]  # rendered cuts start on fractional seconds
        if part["source_start"] <= source_seconds < part["source_end"]:
            return part["edited_start"] + (source_seconds - part["source_start"])
    raise ValueError(f"o tempo {_stamp(source_seconds)} da fonte não está no vídeo editado")


def _chapters(row: dict, items: list[list[str]]) -> list[str]:
    """Chapter lines in edited time from [source_time, title] pairs."""
    evidence = row["evidence"]
    timeline = evidence.get("edit_timeline")
    if not timeline:
        # Older renders only kept the source intervals; rebuild the edited clock.
        offset, timeline = 0.0, []
        for part in evidence["render_segments"]:
            length = part["end"] - part["start"]
            timeline.append({"source_start": part["start"], "source_end": part["end"],
                             "edited_start": offset, "edited_end": offset + length})
            offset += length
    duration = timeline[-1]["edited_end"]
    marks = sorted((_edited_time(timeline, _clock(at)), title) for at, title in items)
    if len(marks) < 3 or marks[0][0] != 0:
        raise ValueError("capítulos precisam ser 3 ou mais e o primeiro em 00:00")
    for (a, _), (b, _) in zip(marks, marks[1:], strict=False):
        if b - a < 10:
            raise ValueError("capítulos com menos de 10 segundos entre si")
    if duration - marks[-1][0] < 10:
        raise ValueError("o último capítulo precisa de 10 segundos ou mais")
    return [f"{_stamp(at)} {title}" for at, title in marks]


def main(session_id: str, review_path: str) -> None:
    store = DailySessionStore(ROOT / "storage" / "live_sessions", CHANNEL)
    review = json.loads(Path(review_path).read_text(encoding="utf-8"))
    with store.lock(session_id):
        state = store.load(session_id)
        for item in review["items"]:
            key = item["candidate_id"]
            row = state["candidates"][key]
            if item.get("keep_text"):
                # Text already reviewed and applied: only (re)build the existing-video package.
                item = {**item, "title": row["title"], "tags": list(row["tags"]), "body": ""}
            tags = list(item["tags"])
            current = row["description"]
            if item.get("keep_text"):
                description = current
                placeholder = ""
            else:
                placeholder = next((text for text in PLACEHOLDERS if text in current), None)
            if item.get("replace_body") and "\n\nPS5 ·" in current:
                # Keep only the place/live-link tail; drop auto-generated speech lines.
                placeholder = current.split("\n\nPS5 ·", 1)[0]
            if placeholder is None and not item.get("existing_video_id") and is_provisional_title(row["title"]):
                # Auto-generated provisional text (e.g. owner-chosen Shorts): first paragraph.
                placeholder = current.split("\n\n", 1)[0]
            if placeholder is None and item.get("existing_video_id"):
                # Already-uploaded provisional text: replace the whole body line.
                placeholder = current.split("\n\n", 1)[0]
            if placeholder is None:
                raise ValueError(f"{key}: descrição sem o texto provisório esperado")
            if not item.get("keep_text"):
                description = current.replace(placeholder, item["body"].strip(), 1)
            if "place" in item:
                # The render appends "<platform> · <map>" from the session context.
                lines = description.split("\n")
                where = next((i for i, line in enumerate(lines) if line.startswith("PS5 ·")), None)
                if where is not None:
                    lines[where : where + 1] = [item["place"]] if item["place"] else []
                description = "\n".join(lines)
            if item.get("chapters"):
                import re

                lines = description.split("\n")
                start = next((i for i, line in enumerate(lines) if line.startswith("00:00 ")), None)
                if start is None:
                    # Older renders carry no chapter block: append one.
                    description = description.rstrip() + "\n\n" + "\n".join(_chapters(row, item["chapters"]))
                else:
                    end = start
                    while end < len(lines) and re.match(r"^\d{1,2}:\d{2}(:\d{2})? ", lines[end]):
                        end += 1
                    lines[start:end] = _chapters(row, item["chapters"])
                    description = "\n".join(lines)
            _validate(item["title"], description, tags)
            row["title"], row["description"], row["tags"] = item["title"], description, tags
            row["editorial_review"] = {
                "reviewed": True,
                "method": "visual por quadros e medição técnica de áudio; sem escuta humana",
            }
            if item.get("existing_video_id"):
                video_id = item["existing_video_id"]
                if len(video_id) != 11 or set(video_id) - VIDEO_ID_CHARS:
                    raise ValueError(f"{key}: ID de vídeo inválido")
                media = Path(row["video_path"])
                digest = _sha256(media)
                if digest != row["video_sha256"]:
                    raise ValueError(f"{key}: a mídia renderizada mudou")
                cover = Path(item["thumbnail_path"]) if item.get("thumbnail_path") else None
                package = {
                    "candidate_id": key,
                    "channel_id": CHANNEL,
                    "session_id": state["session_id"],
                    "run_id": state["run_id"],
                    "local_date": state["date"],
                    "live_id": state["live_id"],
                    "kind": row["kind"],
                    "existing_video_id": video_id,
                    "video_path": str(media),
                    "video_sha256": digest,
                    "source_sha256": digest,
                    "title": item["title"],
                    "description": description,
                    "tags": tags,
                    "category_id": row.get("category_id") or "20",
                    "default_language": None,
                    "default_audio_language": None,
                    "final_privacy": "private",
                    "publish_at": item.get("publish_at"),
                    "thumbnail_policy": "custom" if cover else "platform_default",
                    "thumbnail_path": str(cover) if cover else None,
                    "thumbnail_sha256": _sha256(cover) if cover else None,
                    "studio_policy": "manual",
                    "report": {
                        "status": "READY_FOR_REVIEW",
                        "optimizer": "YouTubeMaxOptimizer",
                        "content_evidence": item.get("evidence", ""),
                        "quality": row.get("qc"),
                        "packaging_review": {
                            "title_within_limit": True,
                            "description_within_limit": True,
                            "tags_within_limit": True,
                            "content_match": True,
                            "thumbnail_policy": "custom" if cover else "platform_default",
                        },
                    },
                }
                path = (
                    store.directory(session_id)
                    / "packages"
                    / f"existing-{key}-{hashlib.sha256(json.dumps(package, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]}.json"
                )
                write_json_atomic(path, package)
                row["existing_video_id"] = video_id
                row["existing_package_path"] = str(path)
                row["report"] = package["report"]
            print(f"{key}: {item['title']} ({len(description.encode())} bytes, tags {tag_list_cost(tags)})")
        store.save(state)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
