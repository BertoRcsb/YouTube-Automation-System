"""Loads niche/platform knowledge (SEO rules, platform specs, reference channels,
learned patterns) from config/knowledge/*.yaml so generators can consult real,
transparent rules instead of hardcoded guesses.
"""

from __future__ import annotations

import json
import os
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
    def load(cls, config_dir: str = "config/knowledge") -> KnowledgeBase:
        base = Path(config_dir)
        seo = _load_yaml(base / "youtube_seo.yaml")
        platforms = _load_yaml(base / "shorts_platforms.yaml")
        shorts_editorial = _load_yaml(base / "shorts_editorial.yaml")
        live_shorts_evidence = _load_yaml(base / "live_shorts_evidence.yaml")
        reference_channels = _load_yaml(base / "reference_channels.yaml")
        storage_path = Path(os.getenv("STORAGE_PATH", "./storage"))
        learned_patterns = _load_json(storage_path / "learning" / "seo_packaging.json")
        learned_patterns = _normalize_learning_context(learned_patterns)
        if not learned_patterns:
            learned_patterns = _load_json(storage_path / "knowledge" / "learned_patterns.json")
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
        spec = self.platforms.get(platform)
        return spec if isinstance(spec, dict) else {}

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


def _normalize_learning_context(ledger: dict) -> dict:
    """Expose persisted observations as evidence, preserving nulls/provenance."""
    observations = []
    for key, record in ledger.items():
        if not isinstance(record, dict):
            continue
        for item in record.get("observations", []):
            if isinstance(item, dict):
                observations.append({"key": key, **item})
    return {"status": "OK", "observations": observations} if observations else {}
