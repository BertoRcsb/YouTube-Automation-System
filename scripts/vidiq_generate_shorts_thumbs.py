"""Generate a custom 9:16 portrait thumbnail per Short (7 total) via vidIQ,
grounded in each clip's real factual content.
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

OUT_DIR = Path("storage/working/shorts_thumbs_2026-11-16")
OUT_DIR.mkdir(parents=True, exist_ok=True)

ITEMS = {
    "c1_zoeira_radio": (
        "A military jeep crashed and tipped on a dusty dirt road at golden hour, visible dust "
        "cloud, no fire, a soldier in tactical gear facing the camera in the foreground with a "
        "surprised/laughing expression. High-impact YouTube gamer thumbnail style, dramatic "
        "lighting, no text."
    ),
    "c2_devops_base": (
        "A soldier running along a desert military compound wall at midday, a glowing red "
        "'alert lost' icon effect near him, dusty battlefield in background, dramatic lighting. "
        "High-impact YouTube gamer thumbnail style, no text."
    ),
    "c3_sniper_hit": (
        "View through a sniper rifle scope reticle, an enemy soldier silhouette at the "
        "crosshair with a bright orange hit-impact flash, dust and smoke around a stone "
        "compound wall, dramatic warm lighting. High-impact YouTube gamer thumbnail style, no "
        "text."
    ),
    "c4_resgate": (
        "A wounded soldier being dragged and helped by a teammate through a stone archway, "
        "blood on the ground, dusty desert compound, dramatic warm backlight. High-impact "
        "YouTube gamer thumbnail style, no text."
    ),
    "c5_base_recapturada": (
        "A soldier with a suppressed rifle pushing into a captured military compound with a "
        "tent and sandbags, a downed enemy visible on the ground near a tree, dusk lighting, "
        "smoke in the air. High-impact YouTube gamer thumbnail style, no text."
    ),
    "c6_nvg_defesa": (
        "Green-tinted night vision view of a soldier aiming down sights near a sandbagged wall "
        "and palm trees, an enemy silhouette visible at distance lit by a weapon flashlight, "
        "tense atmosphere. High-impact YouTube gamer thumbnail style, no text."
    ),
    "c7_nvg_estrada": (
        "Green-tinted night vision view along a foggy roadside ditch with sandbags, a downed "
        "enemy body visible on the ground in the open, soldier silhouette in foreground aiming "
        "a rifle. High-impact YouTube gamer thumbnail style, no text."
    ),
}

TITLES = {
    "c1_zoeira_radio": "ACHOU GRACA? O CARRO CAPOTOU",
    "c2_devops_base": "PAPO RENDEU DEMAIS, PERDEMOS A BASE",
    "c3_sniper_hit": "ABATE A 200 METROS",
    "c4_resgate": "O TIRO QUE SALVOU A VIDA",
    "c5_base_recapturada": "BASE RECAPTURADA",
    "c6_nvg_defesa": "VISAO NOTURNA: ABATE CONFIRMADO",
    "c7_nvg_estrada": "CACA NOTURNA TERMINOU NO CHAO",
}


async def main() -> None:
    client = VidIQMcpClient(VidIQSettings(), get_secret_provider())
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True))
    results = {}
    await client.connect()
    try:
        tools = await client.list_tools()
        guard.initialize_run()
        for key, query in ITEMS.items():
            try:
                args = schema_arguments(
                    tools, "vidiq_generate_thumbnail",
                    {
                        "userQuery": query,
                        "title": TITLES[key],
                        "purpose": "thumbnail",
                        "orientation": "portrait",
                    },
                )
                guard.authorize("vidiq_generate_thumbnail", None)
                res = await client.call_tool("vidiq_generate_thumbnail", args)
                guard.record("vidiq_generate_thumbnail", None)
                data = res.data
                job_id = extract_job_id(data) if isinstance(data, dict) else None
                if job_id and isinstance(data, dict) and data.get("status") in {"inprogress", "pending", "queued"}:
                    record = VidIQJobRecord(youtube_video_id=key, tool="vidiq_generate_thumbnail", provider_job_id=job_id)
                    final = await poll_job(client, record, poll_timeout=240.0)
                    payload = final.get("data") if isinstance(final, dict) else None
                else:
                    payload = {"data": data}
                result_block = (payload or {}).get("result") or (payload or {}).get("data", {})
                image_url = None
                if isinstance(payload, dict):
                    r = payload.get("result")
                    if isinstance(r, dict):
                        image_url = r.get("imageUrl") or r.get("image_url")
                    if not image_url:
                        image_url = payload.get("imageUrl") or payload.get("image_url")
                if not image_url:
                    raise RuntimeError(f"no imageUrl in payload: {json.dumps(payload, default=str)[:500]}")
                import urllib.request
                with urllib.request.urlopen(image_url, timeout=30) as resp:  # noqa: S310
                    img_bytes = resp.read()
                ext = "png" if img_bytes[:8] == b"\x89PNG\r\n\x1a\n" else "jpg"
                out_path = OUT_DIR / f"{key}.{ext}"
                out_path.write_bytes(img_bytes)
                results[key] = {"status": "OK", "path": str(out_path)}
                print("OK", key, "->", out_path)
            except Exception as exc:  # noqa: BLE001
                results[key] = {"status": "FAILED", "error": str(exc)}
                print("FAILED", key, exc)
    finally:
        await client.close()
    (OUT_DIR / "generation_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
