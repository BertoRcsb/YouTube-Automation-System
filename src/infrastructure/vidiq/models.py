from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(slots=True)
class VidIQTool:
    name: str
    description: str | None = None
    input_schema: dict[str, Any] | None = None


@dataclass(slots=True)
class VidIQEvidence:
    source: str
    provider: str
    tool: str
    status: str
    fetched_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    youtube_video_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    confidence: float | None = None
    cost_credits: float | None = None

