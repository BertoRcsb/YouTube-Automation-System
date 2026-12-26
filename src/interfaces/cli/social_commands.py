"""Entrypoints used by the conversational social publishing order."""

import asyncio
import os
import re
from datetime import UTC, datetime

from src.application.services import social_backfill, social_publication
from src.application.services.channel_profile import load_channel_profile
from src.application.services.daily_session_store import read_json, write_json
from src.application.services.instagram_cadence import BERTO_CHANNEL
from src.application.services.learning.ledger_store import load_ledger
from src.application.services.publication_schedule import social_backfill_policy
from src.application.services.series_templates import SeriesTemplates
from src.application.services.social_inventory import inventory
from src.application.services.social_publication import NETWORKS, SocialPublication
from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.social.buffer import SocialMediaStorage
from src.infrastructure.social.direct import DirectSocialPublisher
from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient
from src.infrastructure.youtube.youtube_client import YouTubeApiError

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _automatic_review(sources):
    """Create a conservative, auditable first caption from verified own Shorts."""
    rows = []
    for source in sources.values():
        platform = load_channel_profile().platform
        title = " ".join((source.get("title") or f"Gameplay no {platform}").split())
        base = f"{title}\n\n#Gaming #{platform} #Games"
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


async def _rank(store, youtube, analytics, policy, limit, storage):
    return await social_backfill.rank_candidates(
        analytics,
        youtube,
        channel_id=store.channel_id,
        game=policy["game"],
        matcher=SeriesTemplates.load().match,
        limit=limit,
        exclude=social_backfill.known_video_ids(storage),
        lookback_days=policy["lookback_days"],
    )


async def _prepare_backfill(store, youtube, analytics, quantity):
    """`preparar lote nas redes`: rank, download and draft the review. Writes nothing remote."""
    policy = social_backfill_policy()
    storage = store.root.parent
    limit = quantity or policy["max_items"]
    try:
        ranked = await _rank(store, youtube, analytics, policy, limit, storage)
    except YouTubeApiError as exc:
        raise RuntimeError("Falha ao ranquear os Shorts no YouTube.") from exc
    done = await asyncio.to_thread(social_backfill.prepare_batch, ranked, storage)
    rows = [
        done["registry"]["items"][row["video_id"]]
        for row in ranked
        if row["video_id"] in done["registry"]["items"]
    ]
    draft = social_backfill.draft_review(rows, policy)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    draft_path = social_backfill.backfill_dir(storage) / f"review-draft-{stamp}.json"
    write_json(draft_path, draft)
    return {
        "status": "SOCIAL_BACKFILL_PREPARADO",
        "game": policy["game"],
        "items": [
            {
                key: row.get(key)
                for key in ("video_id", "views", "duration", "title", "asset", "asset_sha256")
            }
            for row in rows
        ],
        "failed": done["failed"],
        "review_draft": str(draft_path),
    }


async def execute_social(
    action, store, read_youtube, review_path=None, quantity=None, options=None
):
    if action == "social_backfill_cancel":
        # Local only: archives scheduled batch items that were not sent yet.
        return social_publication.cancel_backfill(store.root.parent)
    if (
        store.channel_id == BERTO_CHANNEL
        and action in {"social_publish", "social_backfill_publish"}
        and not review_path
    ):
        raise RuntimeError("Informe a revisao explicita dos Reels com --social-review <arquivo>.")
    sources = {}
    if action != "social_metrics":
        youtube = await read_youtube()
        try:
            analytics = YouTubeAnalyticsClient(youtube.credentials)
        except Exception:
            analytics = None
        if action == "social_backfill_prepare":
            if analytics is None:
                raise RuntimeError(
                    "O YouTube Analytics não está disponível para ranquear os Shorts."
                )
            return await _prepare_backfill(store, youtube, analytics, quantity)
        try:
            if action == "social_backfill_publish":
                sources = {
                    row["video_id"]: row
                    for row in await inventory(
                        store,
                        youtube,
                        None,
                        sources=social_backfill.registry_sources(store.root.parent),
                    )
                }
            else:
                sources = {
                    row["video_id"]: row for row in await inventory(store, youtube, analytics)
                }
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

    if not _EMAIL.match(os.getenv("SOCIAL_OWNER_EMAIL", "").strip()):
        raise RuntimeError(
            "Configure SOCIAL_OWNER_EMAIL com o e-mail da sua conta pessoal de games "
            "(a mesma dona do app da Meta)."
        )
    # A network takes part only when both its ID and handle are configured.
    accounts = {}
    for network in NETWORKS:
        row = {
            "id": os.getenv(f"SOCIAL_{network.upper()}_ID"),
            "handle": os.getenv(f"SOCIAL_{network.upper()}_HANDLE"),
        }
        if all(row.values()):
            accounts[network] = row
    bucket = os.getenv("SOCIAL_DELIVERY_BUCKET") or None
    if not accounts or (accounts.keys() - {"instagram"} and not bucket):
        raise RuntimeError(
            "Configure o ID e o handle pessoais de ao menos uma rede e SOCIAL_OWNER_EMAIL "
            "(o bucket privado só é necessário para redes que não sejam o Instagram)."
        )
    secrets = get_secret_provider()
    token_keys = {"instagram": "META_INSTAGRAM_ACCESS_TOKEN", "tiktok": "TIKTOK_ACCESS_TOKEN"}
    tokens = {network: await secrets.get(token_keys[network]) for network in accounts}
    publisher = DirectSocialPublisher(accounts, tokens)
    # Without a bucket the Instagram receives the MP4 by direct upload.
    delivery = SocialMediaStorage(bucket) if bucket else None
    workflow = SocialPublication(
        store.root.parent,
        publisher,
        delivery,
        accounts,
        channel_id=store.channel_id,
        destination={"provider": "direct-official-api", "bucket": bucket}
        if bucket
        else {"provider": "direct-official-api", "delivery": "resumable-upload"},
    )
    if action == "social_backfill_publish":
        if not review_path:
            raise RuntimeError("Informe a revisão do lote com --social-review <arquivo>.")
        document = read_json(review_path)
        policy = {**social_backfill_policy(), **(options or {})}
        policy["max_items"] = max(policy["max_items"], len(document.get("items", [])))
        return await asyncio.to_thread(
            workflow.run, sources, document, publish=True, backfill=policy
        )
    document = read_json(review_path) if review_path else _automatic_review(sources)
    return await asyncio.to_thread(
        workflow.run,
        sources,
        document if action == "social_publish" else None,
        publish=action == "social_publish",
        native=document.get("items", ()) if action == "social_metrics" else (),
    )
