import asyncio
import json
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
from src.infrastructure.vidiq.mcp_client import VidIQMcpClient
from src.infrastructure.vidiq.schema_args import schema_arguments
from src.infrastructure.vidiq.settings import VidIQSettings

TITLES = [
    "Gran Turismo 7 PS5 4K: Corvette original vence do 16º lugar contra tunados em Road Atlanta",
    "Gran Turismo 7 PS5 4K: virada do 16º ao 1º com Corvette original contra tunados em Road Atlanta",
]

OUT = Path("storage/working/live_optimizations/2026-11-16_gt7/vidiq_title_scores.json")


async def main() -> None:
    client = VidIQMcpClient(VidIQSettings(), get_secret_provider())
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True))
    await client.connect()
    try:
        tools = await client.list_tools()
        guard.initialize_run()
        scores = []
        for t in TITLES:
            try:
                args = schema_arguments(tools, "vidiq_score_title", {"title": t, "type": "long"})
                guard.authorize("vidiq_score_title", None)
                res = await client.call_tool("vidiq_score_title", args)
                guard.record("vidiq_score_title", None)
                scores.append({"title": t, "len": len(t), "result": res.data})
            except Exception as exc:  # noqa: BLE001
                scores.append({"title": t, "error": str(exc)})
    finally:
        await client.close()
    OUT.write_text(json.dumps(scores, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    for s in scores:
        print(s.get("title"), "len=", s.get("len"), "->", s.get("result", s.get("error")))


if __name__ == "__main__":
    asyncio.run(main())
