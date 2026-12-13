"""Score today's thumbnail with vidIQ and maximize tag/description SEO.

Owner's explicit order ("verifique com o vidiq essa thumb... foco em
eficiencia e pontuacao maxima... pesquisar palavras chave, pontuacao em tag,
composicao na descricao") authorizes vidIQ credit usage for this run.
Local-only: writes evidence JSON next to today's package, does not touch
YouTube and does not change package.json by itself (freeze_package.py does
that after review).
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
from src.infrastructure.vidiq.thumbnail_tools import VidIQThumbnailTools

D = Path("storage/working/live_optimizations/2026-11-15_live")
PKG = json.loads((D / "package.json").read_text())
THUMB = D / "thumb-zarifkhey-v1.jpg"

TAG_SEEDS = [
    "arma reforger ps5", "arma reforger anizay", "arma reforger zarifkhey",
    "arma reforger brasil", "arma reforger gameplay", "arma reforger milsim",
    "arma reforger ao vivo", "arma reforger pve", "arma reforger pvp",
    "arma reforger mods", "arma reforger crossplay", "arma reforger hardcore",
    "arma reforger realism", "milsim brasil", "simulador militar",
    "simulação de guerra", "servidor j4ckass", "j4ckass", "gameplay ps5",
    "tactical shooter",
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

        # 1. Score the thumbnail image itself.
        thumb_tools = VidIQThumbnailTools(client, guard, known_costs={})
        try:
            # vidiq_score_thumbnail requires a videoId even for a new image;
            # anchor to the channel's own most recent live as a real,
            # existing video (yesterday's 5eHz6PjGxaA) so the required field
            # is satisfiable without inventing anything.
            score = await thumb_tools.score(
                image=THUMB.read_bytes(), title=PKG["title"], video_id="5eHz6PjGxaA"
            )
            evidence["thumbnail_score"] = {
                "score": score.score,
                "summary": score.summary,
                "strengths": score.strengths,
                "improvements": score.improvements,
                "credits_used": score.credits_used,
            }
        except Exception as exc:  # noqa: BLE001
            evidence["thumbnail_score"] = {"status": "FAILED", "error": str(exc)}

        # 2. Deep keyword research per current tag seed, to score/maximize tags.
        tag_scores = []
        for seed in TAG_SEEDS:
            try:
                kw_args = schema_arguments(
                    tools, "vidiq_keyword_research",
                    {"mode": "research", "keyword": seed, "includeRelated": False, "country": "BR"},
                )
                res = await client.call_tool("vidiq_keyword_research", kw_args)
                tag_scores.append({"tag": seed, "result": res.data})
            except Exception as exc:  # noqa: BLE001
                tag_scores.append({"tag": seed, "error": str(exc)})
        evidence["tag_keyword_scores"] = tag_scores

        # 3. Broader keyword research for tag expansion opportunities (zarifkhey/anizay cluster).
        try:
            kw_args = schema_arguments(
                tools, "vidiq_keyword_research",
                {"mode": "research", "keyword": "arma reforger zarifkhey anizay conflict", "includeRelated": True, "country": "BR"},
            )
            res = await client.call_tool("vidiq_keyword_research", kw_args)
            evidence["keyword_expansion"] = res.data
        except Exception as exc:  # noqa: BLE001
            evidence["keyword_expansion"] = {"status": "FAILED", "error": str(exc)}

        # 4. Title/thumbnail wins for the niche (what's winning right now) -> informs description composition.
        try:
            ttw_args = schema_arguments(
                tools, "vidiq_title_thumbnail_wins",
                {"keyword": "arma reforger ps5 ao vivo", "videoTitleLanguage": "pt"},
            )
            res = await client.call_tool("vidiq_title_thumbnail_wins", ttw_args)
            evidence["title_thumbnail_wins"] = res.data
        except Exception as exc:  # noqa: BLE001
            evidence["title_thumbnail_wins"] = {"status": "FAILED", "error": str(exc)}

        # 5. Balance after this run.
        try:
            bal = await client.call_tool("vidiq_balance", {})
            evidence["balance_after"] = bal.data
        except Exception as exc:  # noqa: BLE001
            evidence["balance_after"] = {"status": "FAILED", "error": str(exc)}
    finally:
        await client.close()

    out = D / "vidiq_thumb_and_seo_research.json"
    out.write_text(json.dumps(evidence, indent=2, ensure_ascii=False, sort_keys=True, default=str), encoding="utf-8")
    print(f"WROTE {out}")
    print("THUMBNAIL SCORE:", evidence.get("thumbnail_score"))


if __name__ == "__main__":
    asyncio.run(main())
