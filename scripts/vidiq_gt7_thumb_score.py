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

VIDEO_ID = "tx9uzeeTlDs"
D = Path("storage/working/live_optimizations/2026-11-16_gt7")
PKG = json.loads((D / "package.json").read_text())
THUMB = D / "thumb-gt7-v2.jpg"
OUT = D / "vidiq_thumb_score_v2.json"


async def main() -> None:
    client = VidIQMcpClient(VidIQSettings(), get_secret_provider())
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True))
    await client.connect()
    try:
        await client.list_tools()
        guard.initialize_run()
        thumb_tools = VidIQThumbnailTools(client, guard, known_costs={})
        score = await thumb_tools.score(image=THUMB.read_bytes(), title=PKG["title"], video_id=VIDEO_ID)
        result = {
            "score": score.score,
            "summary": score.summary,
            "strengths": score.strengths,
            "improvements": score.improvements,
            "credits_used": score.credits_used,
        }
    finally:
        await client.close()
    OUT.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
