"""Resubmit + poll vidiq_video_watch only, merging into the existing
vidiq_analysis.json evidence file (avoids re-spending credits on the
keyword/trending/outliers calls that already succeeded)."""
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
OUT = Path("storage/working/live_optimizations/2026-11-16_gt7/vidiq_analysis.json")
EXISTING_JOB_ID = "job_a44795a1-5b30-4602-966e-56620c3ad9f8"


async def main() -> None:
    settings = VidIQSettings()
    client = VidIQMcpClient(settings, get_secret_provider())
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True))

    await client.connect()
    try:
        await client.list_tools()
        guard.initialize_run()
        record = VidIQJobRecord(youtube_video_id=VIDEO_ID, tool="vidiq_video_watch", provider_job_id=EXISTING_JOB_ID)
        try:
            final = await poll_job(client, record, poll_timeout=240.0)
            result = final
        except Exception as exc:  # noqa: BLE001
            result = {"status": "FAILED", "error": str(exc)}
    finally:
        await client.close()

    data = json.loads(OUT.read_text()) if OUT.exists() else {}
    data["video_watch"] = result
    OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True, default=str), encoding="utf-8")
    print("VIDEO_WATCH RESULT:")
    print(json.dumps(result, indent=2, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    asyncio.run(main())
