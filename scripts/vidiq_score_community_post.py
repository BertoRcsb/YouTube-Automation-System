import asyncio
import json
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
from src.infrastructure.vidiq.mcp_client import VidIQMcpClient
from src.infrastructure.vidiq.settings import VidIQSettings
from src.infrastructure.vidiq.thumbnail_tools import VidIQThumbnailTools

IMAGE = Path("storage/working/community_post_2026-11-16/community_post.jpg")
VIDEO_ID = "V0CGur15XXs"
TITLE = "Hoje nao tem live"
OUT = Path("storage/working/community_post_2026-11-16/vidiq_score.json")


async def main() -> None:
    client = VidIQMcpClient(VidIQSettings(), get_secret_provider())
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True))
    await client.connect()
    try:
        await client.list_tools()
        guard.initialize_run()
        thumb_tools = VidIQThumbnailTools(client, guard, known_costs={})
        score = await thumb_tools.score(image=IMAGE.read_bytes(), title=TITLE, video_id=VIDEO_ID)
        result = {
            "score": score.score, "summary": score.summary,
            "strengths": score.strengths, "improvements": score.improvements,
            "credits_used": score.credits_used,
        }
    finally:
        await client.close()
    OUT.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
