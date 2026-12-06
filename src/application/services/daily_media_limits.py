"""Inclusive post-live format bounds, in seconds."""

SHORT_MIN = 3.0
SHORT_MAX = 180.0
# Automatic Shorts only (spec 007 RF-09); owner segments and reviewed scenes keep SHORT_*.
AUTO_SHORT_MIN = 15.0
AUTO_SHORT_MAX = 45.0
CUT_MIN = 240.0
CUT_MAX = 900.0
GAMEPLAY_MIN = 1200.0
# 30 min video plus render rounding margin (spec 007 weekly video).
GAMEPLAY_MAX = 2100.0
# Automatic gameplay selection keeps the original 20 to 25 min target (no owner `--gameplay`).
AUTO_GAMEPLAY_MAX = 1500.0
# Gameplay gigante compilation ceiling: TARGET_MAX_MINUTES (75) in daily_gameplay_gigante.
GIGANTE_MAX = 4500.0
# Owner-chosen opening that leads a gameplay montage (spec 007 RF-10).
OPENING_MIN = 8.0
OPENING_MAX = 15.0

# Provisional titles never reach the channel: a candidate carrying one still
# needs an individual editorial review (spec 003).
PROVISIONAL_TITLE_MARKERS = ("atividade registrada", "aguardando revisão editorial")


def is_provisional_title(title: str) -> bool:
    folded = str(title).casefold()
    return any(marker in folded for marker in PROVISIONAL_TITLE_MARKERS)
