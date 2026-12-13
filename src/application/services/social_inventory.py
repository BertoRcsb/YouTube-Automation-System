"""Read-only discovery of original local assets matched to public YouTube Shorts."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.application.services.daily_session_store import VIDEO_ID, read_json
from src.application.services.shorts_visual_evidence import sha256_file
from src.infrastructure.youtube.youtube_client import YouTubeApiError


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("O horário precisa incluir fuso.")
    return parsed.astimezone(UTC)


def _locate(storage, value):
    path = Path(value)
    if path.is_absolute() and not path.is_file() and "storage" in path.parts:
        path = storage.joinpath(*path.parts[path.parts.index("storage") + 1 :])
    elif not path.is_absolute():
        parts = path.parts[1:] if path.parts[0] == storage.name else path.parts
        path = storage.joinpath(*parts)
    resolved = path.resolve()
    if (
        resolved.is_relative_to(storage)
        and resolved.is_file()
        and resolved.suffix.lower() == ".mp4"
    ):
        return resolved
    return None


def local_shorts(store):
    storage = store.root.parent
    for state in store.all():
        for row in state["candidates"].values():
            result = row.get("result", {})
            if row.get("kind") == "shorts" and result.get("status") in {
                "VERIFIED",
                "PUBLISHED",
                "SCHEDULED",
            }:
                yield (
                    result.get("video_id"),
                    row.get("video_path"),
                    row.get("video_sha256"),
                    state["session_id"],
                    row["candidate_id"],
                )

    for receipt in sorted((storage / "live_capture").rglob("schedule-verified.json")):
        batch = read_json(receipt)
        if batch.get("status") != "VERIFIED" or batch.get("channel_id") != store.channel_id:
            continue
        paths = [
            receipt.with_name("changeset.json"),
            *receipt.parent.glob("ready_for_review*.json"),
        ]
        for package_path in paths:
            if not package_path.is_file():
                continue
            package = read_json(package_path)
            if package.get("channel_id") != store.channel_id or batch.get("payload_sha256") not in {
                package.get("payload_sha256"),
                sha256_file(package_path),
            }:
                continue
            rows = {
                item["candidate_id"]: item
                for item in package.get("items", package.get("approved_candidates", []))
            }
            for posted in batch.get("items", []):
                if posted.get("status") != "SCHEDULED_VERIFIED":
                    continue
                key = posted["candidate_id"]
                row = rows.get(key, {})
                qc = row.get("render_qc", {})
                yield (
                    posted["video_id"],
                    row.get("media") or qc.get("output_path"),
                    row.get("media_sha256") or qc.get("render_sha256"),
                    package.get("session_id"),
                    key,
                )


async def inventory(store, youtube, analytics=None, *, now=None, sources=None):
    """Public own Shorts whose local bytes match a recorded hash.

    ``sources`` replaces the default session/readback discovery (the spec 010 batch
    passes its own downloaded registry); the owner, privacy and duration checks stay.
    """
    now = now or datetime.now(UTC)
    rows = {}
    found_sources = local_shorts(store) if sources is None else sources
    for video_id, path, digest, session, candidate in found_sources:
        if not VIDEO_ID.fullmatch(video_id or "") or not path or not digest:
            continue
        found = _locate(store.root.parent, path)
        if not found or video_id in rows or sha256_file(found) != digest:
            continue
        try:
            remote = await youtube.get_video_details(video_id)
        except YouTubeApiError as exc:
            if str(exc) == "Video not found":
                continue
            raise
        if remote.get("channel_id") != store.channel_id or remote.get("privacy_status") != "public":
            continue
        duration = remote.get("duration_seconds")
        if not duration or duration > 180 or not remote.get("published_at"):
            continue
        rows[video_id] = {
            "video_id": video_id,
            "asset": str(found),
            "asset_sha256": digest,
            "session_id": session,
            "candidate_id": candidate,
            "title": remote.get("title"),
            "published_at": remote["published_at"],
            "duration": duration,
            "analytics": None,
        }

    recent = sorted(rows.values(), key=lambda row: row["published_at"], reverse=True)
    if sources is None:
        recent = recent[:30]
    if analytics:
        for row in recent:
            start = instant(row["published_at"]).date()
            end = start + timedelta(days=6)
            if now.date() <= end + timedelta(days=2):
                continue
            try:
                metrics = await analytics.get_short_social_metrics(row["video_id"], start, end)
                if metrics:
                    row["analytics"] = {
                        "start": start.isoformat(),
                        "end": end.isoformat(),
                        **metrics,
                    }
                else:
                    row["analytics"] = None
            except Exception:  # Analytics permissions and lag are independent of public status.
                break
    return recent
