import asyncio
import json
from pathlib import Path

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

WORKSPACE = Path("storage/live_capture/V0CGur15XXs-c6retry/shorts_pipeline")


async def main() -> None:
    report = json.loads((WORKSPACE / "ready_for_review.json").read_text())
    item = report["approved_candidates"][0]
    candidate_id = item["candidate_id"]
    meta = item["metadata"]
    render_path = WORKSPACE / "renders" / f"{candidate_id}.mp4"

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    video_id = await client.upload_video(
        str(render_path),
        title=meta["title"],
        description=meta["description"],
        tags=meta["tags"],
        category_id="20",
        privacy_status="private",
        default_language="pt-BR",
        default_audio_language="pt-BR",
    )
    state = {"candidate_id": candidate_id, "video_id": video_id, "privacy_status": "private"}
    (WORKSPACE / f"private_upload_state.{candidate_id}.json").write_text(
        json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"{candidate_id} -> {video_id} (private) :: {meta['title']}")


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("upload_private_c6retry.py", supported="Historical upload has no current OrderLedger package; reprepare through the canonical session CLI.")

