"""Channel keyword format and limits for `brandingSettings.channel` (spec 007 T18).

The Data API stores channel keywords as one string: terms separated by spaces,
a multi-word term wrapped in double quotes. The 500-character budget counts the
quotes and the spaces. The channel description is capped at 1000 characters
(above that the API answers a generic HTTP 400).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

KEYWORD_LIMIT = 500
DESCRIPTION_LIMIT = 1000

_TOKEN = re.compile(r'"([^"]*)"|(\S+)')


def format_keywords(terms: Iterable[str], limit: int = KEYWORD_LIMIT) -> str:
    """Serialize terms for the API; raises ValueError over the budget or on a bad term."""
    parts: list[str] = []
    for raw in terms:
        term = " ".join(str(raw).split())
        if not term or '"' in term or "," in term:
            raise ValueError(f"palavra-chave inválida: {raw!r}")
        parts.append(f'"{term}"' if " " in term else term)
    text = " ".join(parts)
    if len(text) > limit:
        raise ValueError(
            f"as palavras-chave somam {len(text)} caracteres (aspas e espaços contam); o limite é {limit}"
        )
    return text


def parse_keywords(text: str | None) -> list[str]:
    """Read the API string back into a list. Also accepts a comma-separated string."""
    if not text or not str(text).strip():
        return []
    text = str(text)
    if "," in text and '"' not in text:
        return [" ".join(part.split()) for part in text.split(",") if part.strip()]
    return [
        " ".join((quoted or bare).split())
        for quoted, bare in _TOKEN.findall(text)
        if (quoted or bare).strip()
    ]
