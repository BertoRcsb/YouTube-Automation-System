"""Validated local VOD preparation intent shared by CLI and graph."""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.application.graphs.state import RunState


def validate_run_id(run_id: object) -> str:
    """Reject path traversal and the old ambiguous, synthesized run identifier."""
    if (
        not isinstance(run_id, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", run_id)
        or run_id.casefold() == "unknown"
    ):
        raise ValueError("Invalid run_id: use an explicit alphanumeric identifier")
    return run_id


def normalize_privacy(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Invalid final privacy")
    normalized = value.strip().lower()
    if normalized not in {"private", "unlisted", "public"}:
        raise ValueError("Invalid final privacy; choose private, unlisted or public")
    return normalized


@dataclass(frozen=True)
class PrepareOptions:
    """Owner options are preparation intent only, independent of approval."""

    run_id: str
    source_path: str
    final_privacy: str = "private"
    optimization_level: str = "MAX"
    game: str = ""
    title: str | None = None
    from_step: str | None = None
    skip_vidiq: bool = True
    thumbnail_path: str | None = None

    def __post_init__(self) -> None:
        validate_run_id(self.run_id)
        if not isinstance(self.source_path, str) or not self.source_path.strip():
            raise ValueError("VOD source path is required")
        object.__setattr__(self, "final_privacy", normalize_privacy(self.final_privacy))
        if not isinstance(self.optimization_level, str) or not self.optimization_level.strip():
            raise ValueError("VOD optimization level is required")
        if not isinstance(self.skip_vidiq, bool):
            raise ValueError("skip_vidiq must be boolean")
        if not isinstance(self.game, str):
            raise ValueError("game must be a string")
        for name, value in (
            ("title", self.title),
            ("from_step", self.from_step),
            ("thumbnail_path", self.thumbnail_path),
        ):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} must be a string or absent")

    @classmethod
    def from_state(cls, state: RunState) -> PrepareOptions:
        return cls(
            run_id=validate_run_id(state.get("run_id")),
            source_path=state.get("source_path", ""),
            final_privacy=state.get("final_privacy", "private"),
            optimization_level=state.get("optimization_level", "MAX"),
            game=state.get("game") or "",
            title=state.get("title"),
            from_step=state.get("from_step"),
            skip_vidiq=state.get("skip_vidiq", True),
            thumbnail_path=state.get("thumbnail_path"),
        )

    def to_state(self) -> RunState:
        return {
            "run_id": self.run_id,
            "source_path": self.source_path,
            "final_privacy": self.final_privacy,
            "optimization_level": self.optimization_level,
            "game": self.game,
            "title": self.title,
            "from_step": self.from_step,
            "skip_vidiq": self.skip_vidiq,
            "thumbnail_path": self.thumbnail_path,
        }
