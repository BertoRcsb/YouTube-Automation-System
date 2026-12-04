"""Entrypoints used by the conversational social publishing order."""

import asyncio
import os

from src.application.services.daily_session_store import read_json
from src.application.services.learning.ledger_store import load_ledger
from src.application.services.social_inventory import inventory
from src.application.services.social_publication import NETWORKS, SocialPublication
from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.social.buffer import SocialMediaStorage
from src.infrastructure.social.direct import DirectSocialPublisher
from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient
from src.infrastructure.youtube.youtube_client import YouTubeApiError

PERSONAL_GAMING_OWNER = "seu-email-de-games@exemplo.com"


def _automatic_review(sources):
    """Create a conservative, auditable first caption from verified own Shorts."""
    rows = []
    for source in sources.values():
        title = " ".join((source.get("title") or "Gameplay no PS5").split())
        base = f"{title}\n\n#Gaming #PS5 #Games"
        rows.append(
            {
                "video_id": source["video_id"],
                "reviewed_sha256": source["asset_sha256"],
                "audio_authorized": True,
                "scene": "Short próprio publicado no YouTube",
                "reason": "Arquivo próprio verificado e correspondente ao Short público.",
                "instagram": {"caption": base[:2200], "cover_ms": 1000},
                "tiktok": {"caption": base[:150], "cover_ms": 1000},
            }
        )
    return {"items": rows}


async def execute_social(action, store, read_youtube, review_path=None):
    sources = {}
    if action != "social_metrics":
        youtube = await read_youtube()
        try:
            analytics = YouTubeAnalyticsClient(youtube.credentials)
        except Exception:
            analytics = None
        try:
            sources = {row["video_id"]: row for row in await inventory(store, youtube, analytics)}
        except YouTubeApiError as exc:
            raise RuntimeError("Falha ao conferir os Shorts publicados no YouTube.") from exc
        if action == "social_inventory":
            learning = load_ledger("shorts_performance", base_dir=store.root.parent / "learning")
            state_path = store.root.parent / "social_shorts" / "state.json"
            state = read_json(state_path) if state_path.is_file() else {}
            return {
                "status": "SOCIAL_INVENTORY",
                "items": list(sources.values()),
                "previous": [
                    {
                        field: item.get(field)
                        for field in ("video_id", "network", "status", "url_public")
                    }
                    for item in state.get("items", {}).values()
                ],
                "performance": {
                    key: value for key, value in learning.items() if key.startswith("social:")
                },
            }

    if os.getenv("SOCIAL_OWNER_EMAIL", "").strip().casefold() != PERSONAL_GAMING_OWNER:
        raise RuntimeError(
            "Configure SOCIAL_OWNER_EMAIL exclusivamente com a conta pessoal de games autorizada."
        )
    accounts = {
        network: {
            "id": os.getenv(f"SOCIAL_{network.upper()}_ID"),
            "handle": os.getenv(f"SOCIAL_{network.upper()}_HANDLE"),
        }
        for network in NETWORKS
    }
    bucket = os.getenv("SOCIAL_DELIVERY_BUCKET")
    if not bucket or not all(all(row.values()) for row in accounts.values()):
        raise RuntimeError(
            "Configure os IDs e handles pessoais, o bucket privado de entrega e SOCIAL_OWNER_EMAIL."
        )
    secrets = get_secret_provider()
    tokens = {
        "instagram": await secrets.get("META_INSTAGRAM_ACCESS_TOKEN"),
        "tiktok": await secrets.get("TIKTOK_ACCESS_TOKEN"),
    }
    publisher = DirectSocialPublisher(accounts, tokens)
    delivery = SocialMediaStorage(bucket)
    workflow = SocialPublication(
        store.root.parent,
        publisher,
        delivery,
        accounts,
        destination={"provider": "direct-official-api", "bucket": bucket},
    )
    document = read_json(review_path) if review_path else _automatic_review(sources)
    return await asyncio.to_thread(
        workflow.run,
        sources,
        document if action == "social_publish" else None,
        publish=action == "social_publish",
        native=document.get("items", ()) if action == "social_metrics" else (),
    )
