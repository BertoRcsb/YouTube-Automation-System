"""Run real vidIQ MCP research for today's live (2026-11-15) and save evidence.

Owner's explicit order today ("prepara a live de hoje com o vidiq") authorizes
vidIQ credit usage for this run (origins.md: vidIQ is opt-in by explicit
owner order). Nothing here writes to YouTube; this only queries vidIQ and
writes a local JSON evidence file.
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

D = Path("storage/working/live_optimizations/2026-11-15_live")
PKG = json.loads((D / "package.json").read_text())

TITLE_VARIANTS = [
    PKG["title"],
    "ARMA REFORGER PS5 AO VIVO | SEGURAMOS ZARIFKHEY OU VIROU GUERRILHA DE NOVO? 🇧🇷",
    "Arma Reforger PS5 ao vivo: a tropa tenta segurar Zarifkhey depois da emboscada",
]


async def main() -> None:
    settings = VidIQSettings()
    client = VidIQMcpClient(settings, get_secret_provider())
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True, max_credits_per_video=50.0))
    evidence: dict = {"video_id": None, "game": "Arma Reforger"}

    await client.connect()
    try:
        tools = await client.list_tools()
        guard.initialize_run()

        # 1. keyword research (PT-BR)
        try:
            kw_args = schema_arguments(
                tools,
                "vidiq_keyword_research",
                {"mode": "research", "keyword": "arma reforger anizay", "includeRelated": True, "country": "BR"},
            )
            kw = await client.call_tool("vidiq_keyword_research", kw_args)
            evidence["keyword_research"] = kw.data
        except Exception as exc:  # noqa: BLE001
            evidence["keyword_research"] = {"status": "FAILED", "error": str(exc)}

        # 2. trending videos (PT-BR, long-form)
        try:
            tv_args = schema_arguments(
                tools,
                "vidiq_trending_videos",
                {"videoFormat": "long", "titleQuery": "arma reforger anizay zarifkhey", "videoTitleLanguage": "pt", "limit": 15},
            )
            tv = await client.call_tool("vidiq_trending_videos", tv_args)
            evidence["trending_videos_pt"] = tv.data
        except Exception as exc:  # noqa: BLE001
            evidence["trending_videos_pt"] = {"status": "FAILED", "error": str(exc)}

        # 3. outliers for the niche
        try:
            ol_args = schema_arguments(
                tools,
                "vidiq_outliers",
                {"keyword": "arma reforger ps5 ao vivo", "contentType": "long"},
            )
            ol = await client.call_tool("vidiq_outliers", ol_args)
            evidence["outliers"] = ol.data
        except Exception as exc:  # noqa: BLE001
            evidence["outliers"] = {"status": "FAILED", "error": str(exc)}

        # 4. score_title for each variant (type is required by the real schema)
        scores = []
        for t in TITLE_VARIANTS:
            try:
                st_args = schema_arguments(tools, "vidiq_score_title", {"title": t, "type": "long"})
                guard.authorize("vidiq_score_title", None)
                res = await client.call_tool("vidiq_score_title", st_args)
                guard.record("vidiq_score_title", None)
                scores.append({"title": t, "result": res.data})
            except Exception as exc:  # noqa: BLE001
                scores.append({"title": t, "error": str(exc)})
        evidence["title_scores"] = scores

        # 5. balance, for the record
        try:
            bal = await client.call_tool("vidiq_balance", {})
            evidence["balance"] = bal.data
        except Exception as exc:  # noqa: BLE001
            evidence["balance"] = {"status": "FAILED", "error": str(exc)}
    finally:
        await client.close()

    out = D / "vidiq_research.json"
    out.write_text(json.dumps(evidence, indent=2, ensure_ascii=False, sort_keys=True, default=str), encoding="utf-8")
    print(f"WROTE {out}")
    for s in evidence.get("title_scores", []):
        print(" -", s.get("title"), "->", s.get("result", s.get("error")))


if __name__ == "__main__":
    asyncio.run(main())
