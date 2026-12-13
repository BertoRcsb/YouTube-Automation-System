"""Real vidIQ keyword research for the 7 Shorts cut from live V0CGur15XXs.
Owner's explicit order (2026-11-16): "use o vidiq neles" / "use nao somente
nos titulos, use no pacote completo de SEO" authorizes vidIQ credit usage
for the full SEO package of these 7 shorts.
"""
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

OUT = Path("storage/live_capture/V0CGur15XXs/shorts_pipeline/vidiq_shorts_research.json")

SEEDS = {
    "c1_banter": "arma reforger ps5 engracado zoeira",
    "c2_banter": "arma reforger ps5 engracado zoeira",
    "c3_sniper": "arma reforger ps5 sniper abate",
    "c4_rescue": "arma reforger ps5 resgate tiro",
    "c5_base": "arma reforger ps5 base recapturada",
    "c6_nvg": "arma reforger ps5 visao noturna combate",
    "c7_nvg_kill": "arma reforger ps5 visao noturna abate",
}


async def main() -> None:
    client = VidIQMcpClient(VidIQSettings(), get_secret_provider())
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True))
    evidence: dict = {}
    await client.connect()
    try:
        tools = await client.list_tools()
        guard.initialize_run()
        kw_results = {}
        for label, seed in SEEDS.items():
            if seed in kw_results.values():
                continue
            try:
                args = schema_arguments(
                    tools, "vidiq_keyword_research",
                    {"mode": "research", "keyword": seed, "includeRelated": True, "country": "BR"},
                )
                res = await client.call_tool("vidiq_keyword_research", args)
                evidence[seed] = res.data
                kw_results[label] = seed
            except Exception as exc:  # noqa: BLE001
                evidence[seed] = {"status": "FAILED", "error": str(exc)}

        # Trending/outliers for shorts format specifically.
        try:
            args = schema_arguments(
                tools, "vidiq_trending_videos",
                {"videoFormat": "short", "titleQuery": "arma reforger", "videoTitleLanguage": "pt", "limit": 15},
            )
            res = await client.call_tool("vidiq_trending_videos", args)
            evidence["trending_shorts_pt"] = res.data
        except Exception as exc:  # noqa: BLE001
            evidence["trending_shorts_pt"] = {"status": "FAILED", "error": str(exc)}

        try:
            args = schema_arguments(
                tools, "vidiq_outliers",
                {"keyword": "arma reforger ps5 sniper abate", "contentType": "short"},
            )
            res = await client.call_tool("vidiq_outliers", args)
            evidence["outliers_shorts"] = res.data
        except Exception as exc:  # noqa: BLE001
            evidence["outliers_shorts"] = {"status": "FAILED", "error": str(exc)}

        try:
            bal = await client.call_tool("vidiq_balance", {})
            evidence["balance_after"] = bal.data
        except Exception:  # noqa: BLE001
            pass
    finally:
        await client.close()
    OUT.write_text(json.dumps(evidence, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"WROTE {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
