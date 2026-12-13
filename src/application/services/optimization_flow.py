import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient


async def fetch_video_details(video_id: str) -> dict:
    from src.interfaces.cli.main import get_secret_provider

    oauth_client = YouTubeOAuthClient(get_secret_provider())
    credentials = await oauth_client.get_authenticated_service()
    youtube_client = YouTubeClient(credentials)
    return await youtube_client.get_video_details(video_id)


async def build_optimization_proposal(video: dict) -> dict:
    """Build an SEO optimization proposal derived from the video's real metadata.

    Uses MetadataRecoverySeoProvider (real data: current title/description/tags),
    never a hardcoded/branded placeholder unrelated to the actual video content.
    """
    from src.infrastructure.ai.real_seo_provider import MetadataRecoverySeoProvider

    title = video["title"]
    description = video.get("description") or ""
    tags = video.get("tags") or []

    provider = MetadataRecoverySeoProvider()
    seo = await provider.generate_seo(
        title=title,
        transcript="",
        metadata={
            "game": video.get("game", "") or "",
            "description": description,
            "existing_tags": tags,
        },
    )

    title_after = next(
        (candidate for candidate in seo.title_candidates if candidate != title),
        seo.title_candidates[0] if seo.title_candidates else title,
    )

    return {
        "title_before": title,
        "title_after": title_after,
        "description_before": description,
        "description_after": seo.description or description,
        "tags_before": tags,
        "tags_after": seo.tags or tags,
    }


def write_snapshot(video_id: str, video: dict) -> dict:
    snapshot = {
        "video_id": video_id,
        "title": video.get("title"),
        "description": video.get("description"),
        "tags": video.get("tags"),
        "categoryId": video.get("category_id"),
        "privacyStatus": video.get("privacy_status"),
        "publishedAt": video.get("published_at"),
        "defaultLanguage": video.get("default_language"),
        "defaultAudioLanguage": video.get("default_audio_language"),
        "remote_fetched_at": datetime.now(UTC).isoformat(),
        "metadata": {
            "duration": video.get("duration_seconds"),
            "viewCount": video.get("view_count"),
            "likeCount": video.get("like_count"),
            "commentCount": video.get("comment_count"),
            "thumbnails": video.get("thumbnails"),
        },
    }
    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=True).encode("utf-8")
    snapshot["checksum_sha256"] = hashlib.sha256(payload).hexdigest()
    path = changeset_dir() / f"{video_id}_snapshot.json"
    path.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False, sort_keys=True))
    snapshot["path"] = str(path)
    return snapshot


def write_changeset(
    video_id: str,
    video: dict,
    proposal: dict,
    snapshot: dict,
    *,
    kind: str = "metadata",
    thumbnail_path: str | None = None,
    distribution: dict | None = None,
    evidence: dict | None = None,
    privacy_status_after: str | None = None,
) -> dict:
    changeset = {
        "changeset_id": f"{video_id}-{snapshot['checksum_sha256'][:12]}",
        "video_id": video_id,
        "state": "READY_FOR_REVIEW",
        "before": snapshot,
        "after": {
            "title": proposal["title_after"],
            "description": proposal["description_after"],
            "tags": proposal["tags_after"],
        },
        "preserved": {
            "categoryId": video.get("category_id"),
            "privacyStatus": video.get("privacy_status"),
            "publishedAt": video.get("published_at"),
        },
    }
    if kind != "metadata":
        changeset["kind"] = kind
    if thumbnail_path:
        payload = Path(thumbnail_path).read_bytes()
        changeset["after"]["thumbnail_path"] = thumbnail_path
        changeset["after"]["thumbnail_sha256"] = hashlib.sha256(payload).hexdigest()
    if privacy_status_after is not None:
        if privacy_status_after not in {"private", "unlisted", "public"}:
            raise ValueError(f"Invalid privacy status: {privacy_status_after}")
        changeset["after"]["privacyStatus"] = privacy_status_after
    if distribution:
        changeset["distribution"] = distribution
    if evidence:
        changeset["evidence"] = evidence
    evidence_sources = proposal.get("evidence_sources")
    if isinstance(evidence_sources, list) and evidence_sources:
        changeset["evidence_sources"] = evidence_sources
    path = changeset_dir() / f"{video_id}_changeset.json"
    path.write_text(json.dumps(changeset, indent=2, ensure_ascii=False, sort_keys=True))
    changeset["path"] = str(path)
    return changeset


def mark_changeset_state(path: Path, changeset: dict, new_state: str, **extra) -> dict:
    """Mutate changeset's state (and any extra fields) and persist it using the
    same serialization pattern as main.py's private `_write_changeset_file`, so
    changeset files stay interchangeable without importing from main.py.
    """
    changeset["state"] = new_state
    changeset.update(extra)
    path.write_text(json.dumps(changeset, indent=2, ensure_ascii=False, sort_keys=True))
    return changeset


def changeset_dir() -> Path:
    path = Path(os.getenv("STORAGE_PATH", "storage")) / "changesets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_latest_changeset(video_id: str, state: str) -> tuple[Path, dict]:
    candidates: list[tuple[float, Path, dict]] = []
    for path in changeset_dir().glob(f"{video_id}*.json"):
        if path.name.endswith("_snapshot.json"):
            continue
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if data.get("video_id") == video_id and data.get("state") == state:
            candidates.append((path.stat().st_mtime, path, data))

    if not candidates:
        raise FileNotFoundError(f"No {state} changeset found for {video_id}")
    _, path, data = sorted(candidates, key=lambda item: item[0], reverse=True)[0]
    return path, data


def load_exact_changeset(
    video_id: str,
    changeset_id: str,
    *,
    state: str | None = None,
) -> tuple[Path, dict]:
    """Load one explicitly named changeset, never a DB workflow or a newer file.

    This is the safe approval primitive when the owner approved an exact package:
    callers bind both the YouTube video ID and the changeset ID and may also require
    its current workflow state.
    """
    for path in changeset_dir().glob(f"{video_id}*.json"):
        if path.name.endswith("_snapshot.json"):
            continue
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if data.get("video_id") != video_id or data.get("changeset_id") != changeset_id:
            continue
        if state is not None and data.get("state") != state:
            raise ValueError(
                f"Changeset {changeset_id} is {data.get('state')}, expected {state}"
            )
        return path, data
    raise FileNotFoundError(
        f"Changeset {changeset_id} for video {video_id} was not found"
    )


def changeset_approval_manifest_sha256(changeset: dict) -> str:
    """Hash the immutable publication payload bound by human approval.

    Mutable lifecycle fields (state, timestamps, receipt/readback) are deliberately
    excluded. BEFORE, AFTER, preservation fields, thumbnail hash/path and optional
    distribution are all included through the selected payload sections.
    """
    immutable_keys = (
        "changeset_id",
        "video_id",
        "before",
        "after",
        "preserved",
        "kind",
        "distribution",
    )
    manifest = {key: changeset[key] for key in immutable_keys if key in changeset}
    payload = json.dumps(
        manifest,
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def assert_approved_manifest_unchanged(changeset: dict) -> None:
    """Fail closed when an approved exact package changed after approval."""
    approved_hash = changeset.get("approval_manifest_sha256")
    if approved_hash is None:
        # Compatibility with approvals created before exact-manifest binding was
        # introduced. Every new file approval records this field.
        return
    current_hash = changeset_approval_manifest_sha256(changeset)
    if approved_hash != current_hash:
        raise ValueError(
            "Approved changeset manifest changed; return it to READY_FOR_REVIEW "
            "and approve the exact package again"
        )


def compare_before_to_remote(changeset: dict, remote: dict) -> list[str]:
    from src.interfaces.cli.main import _before_value, _normalize_for_comparison

    checks = [
        ("title", "title"),
        ("description", "description"),
        ("tags", "tags"),
        ("category_id", "category_id"),
        ("default_language", "default_language"),
        ("default_audio_language", "default_audio_language"),
        ("privacy_status", "privacy_status"),
        ("published_at", "published_at"),
    ]
    errors = []
    for before_key, remote_key in checks:
        before_value = _normalize_for_comparison(_before_value(changeset, before_key), before_key)
        remote_value = _normalize_for_comparison(remote.get(remote_key), before_key)
        if before_value != remote_value:
            errors.append(
                f"{before_key}: before={before_value!r} remote={remote_value!r}"
            )
    return errors


def verify_after_publish(changeset: dict, before_remote: dict, after_remote: dict) -> list[str]:
    from src.interfaces.cli.main import _normalize_field, _normalize_tags, _normalize_text

    approved = changeset["after"]
    errors = []
    if _normalize_text(after_remote.get("title")) != _normalize_text(approved["title"]):
        errors.append("title did not match approved value")
    if _normalize_text(after_remote.get("description")) != _normalize_text(approved["description"]):
        errors.append("description did not match approved value")
    remote_tags = _normalize_tags(after_remote.get("tags"))
    approved_tags = _normalize_tags(approved["tags"])
    if remote_tags != approved_tags:
        missing = [t for t in approved_tags if t not in remote_tags]
        extra = [t for t in remote_tags if t not in approved_tags]
        errors.append(
            f"tags did not match approved value (remote={len(remote_tags)} "
            f"approved={len(approved_tags)} missing={missing!r} extra={extra!r})"
        )

    approved_privacy = approved.get("privacyStatus")
    if approved_privacy is not None and _normalize_field(
        after_remote.get("privacy_status"), "privacy_status"
    ) != _normalize_field(approved_privacy, "privacy_status"):
        errors.append("privacy_status did not match approved value")

    unchanged_fields = [
        "category_id",
        "published_at",
        "default_language",
        "default_audio_language",
    ]
    if approved_privacy is None:
        unchanged_fields.append("privacy_status")
    for key in unchanged_fields:
        if _normalize_field(after_remote.get(key), key) != _normalize_field(before_remote.get(key), key):
            errors.append(f"{key} changed unexpectedly")
    return errors
