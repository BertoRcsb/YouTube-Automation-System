"""Loads per-game/series title and description templates from
config/knowledge/series_templates.yaml, used by the Thumbnail Studio / MAX
packaging path to render channel-consistent titles and descriptions.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_PATH = Path("config/knowledge/series_templates.yaml")


@dataclass(slots=True)
class SeriesTemplates:
    games: dict = field(default_factory=dict)
    defaults: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path = DEFAULT_PATH) -> SeriesTemplates:
        """Load and parse the YAML file. Never raises: a missing/invalid file
        yields an empty-but-valid SeriesTemplates (games={}, defaults={}),
        matching callers' expectation that `.match(...)` may return None.
        """
        file_path = Path(path)
        if not file_path.exists():
            return cls(games={}, defaults={})
        try:
            with file_path.open("r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
        except Exception:
            return cls(games={}, defaults={})
        if not isinstance(data, dict):
            return cls(games={}, defaults={})
        games = data.get("games") or {}
        defaults = data.get("defaults") or {}
        if file_path == DEFAULT_PATH and isinstance(games, dict):
            games, defaults = _apply_channel_profile(
                games, defaults if isinstance(defaults, dict) else {}
            )
        return cls(
            games=games if isinstance(games, dict) else {},
            defaults=defaults if isinstance(defaults, dict) else {},
        )

    def match(self, game_or_title: str | None) -> dict | None:
        """Case-insensitive substring match against each game's aliases
        (plus its own key as an implicit alias). Returns the matched entry
        merged over defaults (game-specific values win), or None.
        """
        if not game_or_title:
            return None
        needle = game_or_title.lower()
        for key, entry in self.games.items():
            if not isinstance(entry, dict):
                continue
            aliases = list(entry.get("aliases") or [])
            aliases.append(key.replace("_", " "))
            for alias in aliases:
                if str(alias).lower() in needle:
                    merged = dict(self.defaults)
                    merged.update(entry)
                    return merged
        return None

    def render_title(self, entry: dict, *, hook: str, context: str = "", server: str = "") -> str:
        """Render the first title pattern, safely ignoring missing slots."""
        patterns = (
            entry.get("title_patterns") or self.defaults.get("title_patterns") or ["{game}: {hook}"]
        )
        if not isinstance(patterns, (list, tuple)) or not patterns:
            raise ValueError("title_patterns must contain a textual title pattern")
        pattern = patterns[0]
        if not isinstance(pattern, str):
            raise ValueError("title_patterns must contain a textual title pattern")
        slots = defaultdict(
            str, hook=hook, context=context, server=server, game=entry.get("display_name", "")
        )
        return pattern.format_map(slots)

    def render_description(self, entry: dict, **slots) -> str:
        """Render the description_template, validating that all provided slots
        are consumed by the template. Raises ValueError if a provided slot is
        not referenced in the template (discipline of evidence: given data must
        not be silently discarded).
        """
        import string

        template = entry.get("description_template", "")

        # Extract all field names from the template by parsing format strings
        formatter = string.Formatter()
        template_fields = {
            field_name for _, field_name, _, _ in formatter.parse(template) if field_name
        }

        # Check if any provided slots are not in the template
        provided_fields = set(slots.keys())
        unused_fields = provided_fields - template_fields
        if unused_fields:
            raise ValueError(
                f"Template does not consume provided slots: {', '.join(sorted(unused_fields))}"
            )

        from src.application.services.channel_links import ensure_links_block

        safe_slots = defaultdict(str, **slots)
        return ensure_links_block(template.format_map(safe_slots))


def _apply_channel_profile(games: dict, defaults: dict) -> tuple[dict, dict]:
    """Merge the channel's own game texts and fill the profile tokens (spec 016)."""
    from src.application.services.channel_profile import (
        ChannelProfileError,
        deep_merge,
        fill_tokens,
        load_channel_profile,
    )

    try:
        profile = load_channel_profile()
    except ChannelProfileError:
        return games, defaults
    for slug, override in profile.series.items():
        if isinstance(override, dict):
            games = {**games, slug: deep_merge(games.get(slug) or {}, override)}
    tokens = profile.tokens()
    return fill_tokens(games, tokens), fill_tokens(defaults, tokens)
