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
    """Cut from the end (paragraphs, then lines, then words) until the text fits the byte limit."""
    for separator in ("\n\n", "\n", " "):
        while len(text.encode("utf-8")) > limit and separator in text:
            text = text.rsplit(separator, 1)[0]
    return text.encode("utf-8")[: max(limit, 0)].decode("utf-8", "ignore").rstrip()


def ensure_links_block(description: str, *, limit: int = DESCRIPTION_LIMIT_BYTES) -> str:
    """Return the description with the links block after its first paragraph."""
    text = (description or "").strip()
    if has_links(text):
        return text
    block = links_block()
    if not text:
        return block
    head, _, tail = text.partition("\n\n")
    # The block is mandatory: it is budgeted first, even against a huge first paragraph.
    head = _fit(head, limit - len(block.encode("utf-8")) - 2)
    fixed = f"{head}\n\n{block}" if head else block
    room = limit - len(fixed.encode("utf-8")) - 2
    tail = _fit(tail.strip(), room) if room > 0 else ""
    return f"{fixed}\n\n{tail}" if tail else fixed
