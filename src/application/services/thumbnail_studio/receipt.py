from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from src.application.services.thumbnail_studio.models import ResearchReceipt

if TYPE_CHECKING:
    from src.application.services.thumbnail_studio.models import StudioRequest


def build_receipt(
    request: StudioRequest, *, chosen_archetype: str | None = None
) -> ResearchReceipt:
    payload = request.research_payload or {}
    identity = request.identity or {}
    queries = list(payload.get("queries_used") or [])
    if not queries and request.key_moments:
        queries = [
            str(m.get("title") or m.get("description") or "") for m in request.key_moments if m
        ]
        queries = [q for q in queries if q]
    if not queries:
        queries = [request.title]

    evidence_ids = list(payload.get("evidence_video_ids") or [])

    return ResearchReceipt(
        niche=payload.get("niche") or request.game or "gaming",
        game=request.game,
        platform=identity.get("platform") or _profile_platform(),
        video_subject=request.title,
        research_date=datetime.now(UTC).date().isoformat(),
        queries_used=queries,
        references_total=len(evidence_ids),
        recent_references=len(evidence_ids),
        outliers=0,
        competitor_channels=list(payload.get("competitor_channels") or evidence_ids),
        dominant_visual_patterns=list(payload.get("dominant_visual_patterns") or []),
        saturated_patterns=list(payload.get("saturated_patterns") or []),
        emerging_patterns=list(payload.get("emerging_patterns") or []),
        audience_intent=payload.get("audience_intent") or "DISCOVERY",
        primary_keyword=payload.get("primary_keyword") or request.title,
        secondary_keywords=list(payload.get("secondary_keywords") or []),
        chosen_archetype=chosen_archetype,
        vidiq_status="NOT_ATTEMPTED",
    )


def write_receipt(receipt: ResearchReceipt, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(receipt.to_dict(), indent=2, default=str))


def _profile_platform() -> str:
    from src.application.services.channel_profile import load_channel_profile

    return load_channel_profile().platform
