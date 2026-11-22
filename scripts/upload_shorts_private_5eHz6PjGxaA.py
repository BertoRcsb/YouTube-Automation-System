"""Upload the 2 approved Shorts from the 5eHz6PjGxaA live as private videos,
writing private_upload_state.<candidate_id>.json so `live-shorts schedule-plan`
can compute publishAt times. Uploads are private only -- no public write, no
privacy promotion here. Never writes anything other than a private upload.
"""
import asyncio
import json
from pathlib import Path

from src.application.services.optimization_flow import fetch_video_details  # noqa: F401 (keeps import style consistent)
from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

WORKSPACE = Path("storage/live_capture/5eHz6PjGxaA/shorts_pipeline")
RENDERS = WORKSPACE / "renders"

ITEMS = [
    {
        "candidate_id": "short-8bb8fa89b9fb",
        "render": RENDERS / "short-8bb8fa89b9fb.mp4",
        "title": "COMPANHEIRO CAIU E A GENTE TEVE QUE REANIMAR | Arma Reforger PS5 #Shorts",
        "description": (
            "An incapacitated squadmate lies on the floor next to blood stains while "
            "teammates prepare medical treatment.\n\n"
            "Comente se já passou por um combate assim. #ArmaReforger #PS5"
        ),
        "tags": ["arma reforger", "arma reforger ps5", "reanimação", "resgate sob fogo", "anizay", "gameplay ps5", "milsim"],
    },
    {
        "candidate_id": "short-7054e7dacc5a",
        "render": RENDERS / "short-7054e7dacc5a.mp4",
        "title": "TIRO DE SNIPER NA BASE INIMIGA | Arma Reforger PS5 #Shorts",
        "description": (
            "A sniper rifle shot hits a target near a compound wall, generating a cloud "
            "of dust and debris seen through the scope.\n\n"
            "Comente a distância desse tiro de sniper. #ArmaReforger #PS5"
        ),
        "tags": ["arma reforger", "arma reforger ps5", "sniper", "anizay", "gameplay ps5", "milsim", "tiro de precisão"],
    },
]


async def main() -> None:
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    for item in ITEMS:
        video_id = await client.upload_video(
            str(item["render"]),
            title=item["title"],
            description=item["description"],
            tags=item["tags"],
            category_id="20",
            privacy_status="private",
            default_language="pt-BR",
            default_audio_language="pt-BR",
        )
        state = {
            "candidate_id": item["candidate_id"],
            "video_id": video_id,
            "privacy_status": "private",
        }
        state_path = WORKSPACE / f"private_upload_state.{item['candidate_id']}.json"
        state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"{item['candidate_id']} -> {video_id} (private)")


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("upload_shorts_private_5eHz6PjGxaA.py", supported="Historical upload has no current OrderLedger package; reprepare through the canonical session CLI.")

