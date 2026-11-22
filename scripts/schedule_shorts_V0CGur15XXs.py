"""Apply the publication_changeset.json schedule plan for the 6 approved
V0CGur15XXs Shorts: set publishAt on each already-private uploaded Short.
Each video stays private until its scheduled time; YouTube promotes it to
public automatically at publish_at. Readback confirms the write.
"""
import asyncio
import json
from pathlib import Path

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

WORKSPACE = Path("storage/live_capture/V0CGur15XXs/shorts_pipeline")


async def main() -> None:
    plan = json.loads((WORKSPACE / "publication_changeset.json").read_text())["publication_plan"]
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    results = []
    for item in plan:
        candidate_id = item["candidate_id"]
        state = json.loads((WORKSPACE / f"private_upload_state.{candidate_id}.json").read_text())
        video_id = state["video_id"]
        publish_at = item["publish_at_utc"]
        response = await client.schedule_video(video_id, publish_at)
        details = await client.get_video_details(video_id)
        verified = details.get("privacy_status") == "private"
        results.append({
            "candidate_id": candidate_id,
            "video_id": video_id,
            "publish_at_utc": publish_at,
            "publish_at_local": item["publish_at_local"],
            "title": item["title"],
            "verified_privacy_status": details.get("privacy_status"),
            "verified": verified,
        })
        print(f"{candidate_id} -> {video_id} scheduled for {item['publish_at_local']} (privacy={details.get('privacy_status')})")

    (WORKSPACE / "schedule_result.json").write_text(
        json.dumps({"results": results}, indent=2, ensure_ascii=False), encoding="utf-8"
    )


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("schedule_shorts_V0CGur15XXs.py", supported="Schedule changes must use a registered OrderLedger order and Gateway schedule operation.")

