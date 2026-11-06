"""Loads niche/platform knowledge (SEO rules, platform specs, reference channels,
learned patterns) from config/knowledge/*.yaml so generators can consult real,
transparent rules instead of hardcoded guesses.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class KnowledgeBase:
    seo: dict = field(default_factory=dict)
    platforms: dict = field(default_factory=dict)
    shorts_editorial: dict = field(default_factory=dict)
    live_shorts_evidence: dict = field(default_factory=dict)
    reference_channels: dict = field(default_factory=dict)
    learned_patterns: dict = field(default_factory=dict)

    @classmethod
    def load(cls, config_dir: str = "config/knowledge") -> "KnowledgeBase":
        base = Path(config_dir)
        seo = _load_yaml(base / "youtube_seo.yaml")
        platforms = _load_yaml(base / "shorts_platforms.yaml")
        shorts_editorial = _load_yaml(base / "shorts_editorial.yaml")
        live_shorts_evidence = _load_yaml(base / "live_shorts_evidence.yaml")
        reference_channels = _load_yaml(base / "reference_channels.yaml")
        learned_patterns = _load_json(Path("storage/knowledge/learned_patterns.json"))
        if learned_patterns.get("status") == "INSUFFICIENT_DATA":
            learned_patterns = {}
        return cls(
            seo=seo,
            platforms=platforms,
            shorts_editorial=shorts_editorial,
            live_shorts_evidence=live_shorts_evidence,
            reference_channels=reference_channels,
            learned_patterns=learned_patterns,
        )

    def seo_rules(self) -> dict:
        return self.seo

    def platform_spec(self, platform: str) -> dict:
        return self.platforms.get(platform, {})

    def shorts_editorial_rules(self) -> dict:
        return self.shorts_editorial

    def live_shorts_evidence_catalog(self) -> dict:
        """Return the queryable evidence/source contract for live Shorts runs."""

        return self.live_shorts_evidence

    def niche_hints(self, game: str) -> dict:
        if not game:
            return {}
        game_lower = game.lower()
        for _channel, data in self.reference_channels.items():
            if isinstance(data, dict) and str(data.get("game", "")).lower() in game_lower:
                return data
        return {}


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}
