"""Value object describing what a video actually is (game, subject, content type)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ContentIdentity:
    """Identity of the video content, derived from vision + transcript analysis.

    Attributes:
        game: Name of the game (or franchise) shown in the footage.
        subject: What the video is about (e.g. "helicopter extraction mission").
        content_type: Kind of content (e.g. "gameplay", "tutorial", "highlights").
        confidence: 0.0-1.0 confidence in this identification.
        evidence: Short strings describing why this identity was chosen.
    """

    game: str
    subject: str = ""
    content_type: str = ""
    confidence: float = 0.0
    evidence: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not isinstance(self.game, str):
            raise TypeError("game must be a string")
        object.__setattr__(self, "game", self.game.strip())
        object.__setattr__(self, "subject", str(self.subject or "").strip())
        object.__setattr__(self, "content_type", str(self.content_type or "").strip())
        try:
            confidence = float(self.confidence)
        except (TypeError, ValueError):
            confidence = 0.0
        object.__setattr__(self, "confidence", min(max(confidence, 0.0), 1.0))
        object.__setattr__(
            self,
            "evidence",
            tuple(str(item) for item in (self.evidence or ()) if str(item).strip()),
        )

    def is_confident(self, threshold: float = 0.6) -> bool:
        """Whether this identity is trustworthy enough to use automatically."""
        return bool(self.game) and self.confidence >= threshold

    def to_dict(self) -> dict[str, Any]:
        return {
            "game": self.game,
            "subject": self.subject,
            "content_type": self.content_type,
            "confidence": self.confidence,
            "evidence": list(self.evidence),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContentIdentity":
        if not isinstance(data, dict):
            raise TypeError("ContentIdentity.from_dict expects a dict")
        return cls(
            game=str(data.get("game") or ""),
            subject=str(data.get("subject") or ""),
            content_type=str(data.get("content_type") or ""),
            confidence=data.get("confidence", 0.0),
            evidence=tuple(data.get("evidence") or ()),
        )

    def __repr__(self) -> str:
        return (
            f"ContentIdentity(game={self.game!r}, subject={self.subject!r}, "
            f"content_type={self.content_type!r}, confidence={self.confidence:.2f})"
        )
