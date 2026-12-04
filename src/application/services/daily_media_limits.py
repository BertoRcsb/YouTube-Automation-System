"""Inclusive post-live format bounds, in seconds."""

SHORT_MIN = 3.0
SHORT_MAX = 180.0
CUT_MIN = 240.0
CUT_MAX = 900.0
GAMEPLAY_MIN = 1200.0
GAMEPLAY_MAX = 1500.0

# Provisional titles never reach the channel: a candidate carrying one still
# needs an individual editorial review (spec 003).
PROVISIONAL_TITLE_MARKERS = ("atividade registrada", "aguardando revisão editorial")


def is_provisional_title(title: str) -> bool:
    folded = str(title).casefold()
    return any(marker in folded for marker in PROVISIONAL_TITLE_MARKERS)
