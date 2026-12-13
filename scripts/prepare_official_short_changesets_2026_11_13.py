import asyncio
import json
from pathlib import Path

from src.application.services.optimization_flow import write_changeset

ROOT = Path("storage/working/shorts_optimization_2026-11-13")
IDS = ["QZlgmm4XSOk", "NG5xR7MA8tk", "YxwPE9t8ytY", "BKhMDqX7a9g", "jN0FEPDu5Ww"]


async def main() -> None:
    for video_id in IDS:
        package = json.loads((ROOT / video_id / "READY_FOR_REVIEW.json").read_text())
        snapshot = json.loads((Path("storage/changesets") / f"{video_id}_snapshot.json").read_text())
        video = {
            "title": snapshot["title"], "description": snapshot["description"],
            "tags": snapshot.get("tags") or [], "category_id": snapshot["categoryId"],
            "privacy_status": snapshot["privacyStatus"], "published_at": snapshot["publishedAt"],
            "default_language": snapshot["defaultLanguage"],
            "default_audio_language": snapshot["defaultAudioLanguage"],
        }
        proposal = {
            "title_after": package["after"]["title"],
            "description_after": package["after"]["description"],
            "tags_after": package["after"]["tags"],
        }
        cs = write_changeset(
            video_id,
            video,
            proposal,
            snapshot,
            kind="short",
            evidence=package["evidence"],
            privacy_status_after=package["after"]["privacyStatus"],
        )
        print(f"READY_FOR_REVIEW {video_id} {cs['changeset_id']}")


if __name__ == "__main__":
    asyncio.run(main())
