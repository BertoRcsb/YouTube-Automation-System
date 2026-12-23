"""Site and Instagram block that every published description carries (spec 021).

Owner order of 2026-12-19: the J4CKASS site and the channel Instagram must appear,
well visible, in every video, Short, cut, gameplay and live description. The block
goes right after the first paragraph, above the "show more" fold. The function is
idempotent: a description that already carries both links is returned unchanged.
"""

from __future__ import annotations

SITE_URL = "https://j4ckass.pages.dev/"
INSTAGRAM_URL = "https://www.instagram.com/gameplay_do_berto"
DESCRIPTION_LIMIT_BYTES = 5_000

_LINE_SITE = f"🌐 Site do J4CKASS: {SITE_URL}"
_LINE_INSTAGRAM = f"📸 Instagram: {INSTAGRAM_URL}"


def links_block() -> str:
    return f"{_LINE_SITE}\n{_LINE_INSTAGRAM}"


def has_links(description: str) -> bool:
    text = description or ""
    return SITE_URL in text and INSTAGRAM_URL in text


def _fit(text: str, limit: int) -> str:
    """Cut whole paragraphs from the end until the text fits the byte limit."""
    while len(text.encode("utf-8")) > limit and "\n\n" in text:
        text = text.rsplit("\n\n", 1)[0]
    while len(text.encode("utf-8")) > limit:
        text = text[:-1]
    return text.rstrip()


def ensure_links_block(description: str, *, limit: int = DESCRIPTION_LIMIT_BYTES) -> str:
    """Return the description with the links block after its first paragraph."""
    text = (description or "").strip()
    if has_links(text):
        return text
    block = links_block()
    if not text:
        return block
    head, sep, tail = text.partition("\n\n")
    fixed = f"{head}\n\n{block}"
    room = limit - len(fixed.encode("utf-8")) - 2
    if not sep or not tail.strip():
        return fixed
    tail = _fit(tail.strip(), max(room, 0)) if room > 0 else ""
    return f"{fixed}\n\n{tail}" if tail else fixed
