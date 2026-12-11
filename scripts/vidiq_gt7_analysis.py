"""Full vidIQ-backed fresh analysis for the new GT7 upload (tx9uzeeTlDs).

Owner's explicit order ("Pode fazer tudo com o vidiq e publicar e alterar as
informações") authorizes vidIQ credit usage and the eventual remote write for
this specific video. This script only researches/watches; it does not write
to YouTube.
"""
import asyncio
import json
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
from src.infrastructure.vidiq.job_store import VidIQJobRecord
from src.infrastructure.vidiq.jobs import extract_job_id, poll_job
from src.infrastructure.vidiq.mcp_client import VidIQMcpClient
from src.infrastructure.vidiq.schema_args import schema_arguments
from src.infrastructure.vidiq.settings import VidIQSettings

VIDEO_ID = "tx9uzeeTlDs"
OUT = Path("storage/working/live_optimizations/2026-11-16_gt7") / "vidiq_analysis.json"
OUT.parent.mkdir(parents=True, exist_ok=True)


async def main() -> None:
    settings = VidIQSettings()
    client = VidIQMcpClient(settings, get_secret_provider())
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True, max_credits_per_video=80.0))
    evidence: dict = {"video_id": VIDEO_ID}

    await client.connect()
    try:
        tools = await client.list_tools()
        guard.initialize_run()

        # 1. Watch the video for real content understanding (never optimize
        #    from title/description alone -- there IS none here yet).
        try:
            vw_args = schema_arguments(
                tools, "vidiq_video_watch",
                {
                    "video": VIDEO_ID,
                    "prompt": (
                        "Describe exactly what happens in this Gran Turismo 7 campaign race: "
                        "which car the player drives, its tuning level, the opponents' cars and "
                        "apparent tuning, difficulty signals, key overtakes/incidents, and the "
                        "final result/position."
                    ),
                },
            )
            guard.authorize("vidiq_video_watch", None)
            res = await client.call_tool("vidiq_video_watch", vw_args)
            guard.record("vidiq_video_watch", None)
            job_id = extract_job_id(res.data)
            if job_id and isinstance(res.data, dict) and res.data.get("status") in {"inprogress", "pending", "queued"}:
                record = VidIQJobRecord(youtube_video_id=VIDEO_ID, tool="vidiq_video_watch", provider_job_id=job_id)
                final = await poll_job(client, record, poll_timeout=240.0)
                evidence["video_watch"] = final
            else:
                evidence["video_watch"] = res.data
        except Exception as exc:  # noqa: BLE001
            evidence["video_watch"] = {"status": "FAILED", "error": str(exc)}

        # 2. Transcript, if available.
        try:
            tr_args = schema_arguments(tools, "vidiq_video_transcript", {"videoId": VIDEO_ID})
            res = await client.call_tool("vidiq_video_transcript", tr_args)
            evidence["transcript"] = res.data
        except Exception as exc:  # noqa: BLE001
            evidence["transcript"] = {"status": "FAILED", "error": str(exc)}

        # 3. Keyword research for the GT7 niche (campaign race, American tuned muscle cars).
        kw_seeds = [
            "gran turismo 7 corrida campanha",
            "gran turismo 7 muscle car",
            "gran turismo 7 carro de série",
            "gran turismo 7 gameplay 4k",
        ]
        kw_results = []
        for seed in kw_seeds:
            try:
                kw_args = schema_arguments(
                    tools, "vidiq_keyword_research",
                    {"mode": "research", "keyword": seed, "includeRelated": True, "country": "BR"},
                )
                res = await client.call_tool("vidiq_keyword_research", kw_args)
                kw_results.append({"seed": seed, "result": res.data})
            except Exception as exc:  # noqa: BLE001
                kw_results.append({"seed": seed, "error": str(exc)})
        evidence["keyword_research"] = kw_results

        # 4. Trending PT-BR GT7 content.
        try:
            tv_args = schema_arguments(
                tools, "vidiq_trending_videos",
                {"videoFormat": "long", "titleQuery": "gran turismo 7", "videoTitleLanguage": "pt", "limit": 15},
            )
            res = await client.call_tool("vidiq_trending_videos", tv_args)
            evidence["trending_videos_pt"] = res.data
        except Exception as exc:  # noqa: BLE001
            evidence["trending_videos_pt"] = {"status": "FAILED", "error": str(exc)}

        # 5. Outliers for the niche (campaign races vs AI, muscle cars).
        try:
            ol_args = schema_arguments(
                tools, "vidiq_outliers",
                {"keyword": "gran turismo 7 muscle car campanha", "contentType": "long"},
            )
            res = await client.call_tool("vidiq_outliers", ol_args)
            evidence["outliers"] = res.data
        except Exception as exc:  # noqa: BLE001
            evidence["outliers"] = {"status": "FAILED", "error": str(exc)}

        # 6. Balance after this run.
        try:
            bal = await client.call_tool("vidiq_balance", {})
            evidence["balance_after"] = bal.data
        except Exception as exc:  # noqa: BLE001
            evidence["balance_after"] = {"status": "FAILED", "error": str(exc)}
    finally:
        await client.close()

    OUT.write_text(json.dumps(evidence, indent=2, ensure_ascii=False, sort_keys=True, default=str), encoding="utf-8")
    print(f"WROTE {OUT}")
    print("VIDEO_WATCH status:", (evidence.get("video_watch") or {}).get("status") if isinstance(evidence.get("video_watch"), dict) else "see file")


if __name__ == "__main__":
    asyncio.run(main())
