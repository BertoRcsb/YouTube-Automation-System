"""Apply the vidIQ-researched metadata to the new GT7 upload and schedule its
publish for today 18h BRT (21:00 UTC) -- the real best-performing time slot
for this channel's GT7 content (see package.json schedule_evidence).

Owner's explicit order (2026-11-16): "Pode fazer tudo com o vidiq e publicar
e alterar as informações" authorizes this remote write for this one video.

Steps (idempotent, with snapshot + changeset audit trail + readback):
1. snapshot + changeset (local, READY_FOR_REVIEW) for audit trail.
2. videos.update(snippet): title/description/tags + categoryId=20 preserved
   + defaultLanguage/defaultAudioLanguage fixed to pt-BR (known gotcha: the
   console upload left both wrong/empty).
3. videos.update(status): privacyStatus unlisted -> private (schedule_video
   requires private).
4. schedule_video: publishAt = 2026-11-16T21:00:00Z.
5. Readback verification of every field actually changed.
"""
import asyncio
import json
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)

from src.application.services.optimization_flow import fetch_video_details, write_changeset, write_snapshot
from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

VIDEO_ID = "tx9uzeeTlDs"
D = Path("storage/working/live_optimizations/2026-11-16_gt7")
PKG = json.loads((D / "package.json").read_text())

TITLE = PKG["title"]
DESCRIPTION = PKG["description"]
TAGS = PKG["tags"]
PUBLISH_AT = PKG["publish_at_utc"]


def tag_cost(tags: list[str]) -> int:
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + len(tags) - 1


async def main() -> None:
    assert len(TITLE) <= 100, f"title too long: {len(TITLE)}"
    assert len(DESCRIPTION) <= 5000, f"description too long: {len(DESCRIPTION)}"
    assert "<!--" not in DESCRIPTION and "-->" not in DESCRIPTION
    cost = tag_cost(TAGS)
    assert cost <= 470, f"tag budget {cost} > 470"

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)

    # 1. Snapshot + changeset (audit trail; this is a direct-write script like
    #    the other real-video scripts in this repo, not the generic CLI
    #    publish path, because that path can't fix defaultAudioLanguage or
    #    schedule publishAt).
    video = await fetch_video_details(VIDEO_ID)
    snapshot = write_snapshot(VIDEO_ID, video)
    changeset = write_changeset(
        VIDEO_ID, video,
        {"title_after": TITLE, "description_after": DESCRIPTION, "tags_after": TAGS},
        snapshot,
        kind="video",
        privacy_status_after="private",
        evidence={
            "vidiq_analysis_path": PKG["vidiq_analysis_path"],
            "vidiq_title_scores_path": PKG["vidiq_title_scores_path"],
            "vidiq_chosen_title_score": PKG["vidiq_chosen_title_score"],
            "vidiq_used": True,
            "schedule_evidence": PKG["schedule_evidence"],
        },
    )
    print(f"changeset: {changeset['changeset_id']}")

    before = {
        "title": video.get("title"),
        "description_len": len(video.get("description") or ""),
        "tag_count": len(video.get("tags") or []),
        "privacy_status": video.get("privacy_status"),
        "default_language": video.get("default_language"),
        "default_audio_language": video.get("default_audio_language"),
        "category_id": video.get("category_id"),
    }
    print("BEFORE:", json.dumps(before, ensure_ascii=False, indent=2))

    # 2. Metadata write: title/description/tags + category preserved + language fix.
    await client.update_video_metadata(
        video_id=VIDEO_ID,
        title=TITLE,
        description=DESCRIPTION,
        tags=TAGS,
        category_id=video.get("category_id") or "20",
        default_language="pt-BR",
        default_audio_language="pt-BR",
    )

    # 3. Privacy: unlisted -> private (required before scheduling).
    current_privacy = video.get("privacy_status")
    if current_privacy != "private":
        await client.update_video_privacy(VIDEO_ID, "private")

    # 4. Schedule publish.
    schedule_result = await client.schedule_video(VIDEO_ID, PUBLISH_AT)

    # 5. Readback verification.
    after = await fetch_video_details(VIDEO_ID)
    status_detail = await client.get_video_status(VIDEO_ID)
    raw_status = await asyncio.to_thread(
        client.service.videos().list(part="status", id=VIDEO_ID).execute
    )
    raw_publish_at = raw_status.get("items", [{}])[0].get("status", {}).get("publishAt")
    verified = {
        "title": after.get("title") == TITLE,
        "description": (after.get("description") or "").strip() == DESCRIPTION.strip(),
        "tags": sorted(after.get("tags") or []) == sorted(TAGS),
        "default_audio_language": after.get("default_audio_language") == "pt-BR",
        "category_id": str(after.get("category_id")) == "20",
        "privacy_status_private": after.get("privacy_status") == "private",
        "publish_at_set": raw_publish_at == PUBLISH_AT,
    }
    all_ok = all(verified.values())

    changeset["state"] = "VERIFIED" if all_ok else "VERIFICATION_FAILED"
    changeset["remote_after"] = after
    changeset["schedule_result"] = schedule_result
    changeset["verified_checks"] = verified
    Path(f"storage/changesets/{VIDEO_ID}_changeset.json").write_text(
        json.dumps(changeset, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )

    result = {
        "video_id": VIDEO_ID,
        "changeset_id": changeset["changeset_id"],
        "before": before,
        "after": {
            "title": TITLE,
            "description_len": len(DESCRIPTION),
            "tag_count": len(TAGS),
            "tag_cost": cost,
            "vidiq_title_score": PKG["vidiq_chosen_title_score"],
        },
        "publish_at_utc": PUBLISH_AT,
        "publish_at_brt": PKG["publish_at_brt"],
        "verified_checks": verified,
        "all_verified": all_ok,
        "status_detail": status_detail,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    out = D / "apply_result.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"receipt: {out}")


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("apply_gt7_tx9uzeeTlDs.py", supported="This script combines metadata, privacy changes and scheduling for a historical video; reprepare through the canonical CLI.")

