"""Mapping from AI value signals to edit-plan cut/keep decisions.

Negative signals (dead time, repetition) become cut candidates; positive
signals (tension, payoff, action, dialogue, social) become protected keep
windows that override any overlapping signal-derived cut. Signals below the
confidence threshold are ignored. Empty signal lists produce no windows, so
callers fall back to their existing behavior unchanged.
"""

from typing import Any

# Negative signals that justify cutting a window around their timestamp.
CUT_SIGNAL_TYPES = frozenset({"DEAD_TIME", "REPETITION"})

# Positive signals that protect a window from being cut.
PROTECT_SIGNAL_TYPES = frozenset(
    {"TENSION", "PAYOFF", "ACTION", "TACTICAL_DIALOGUE", "SOCIAL_INTERACTION"}
)

# Minimum confidence for a signal to influence the edit plan.
SIGNAL_CONFIDENCE_THRESHOLD = 0.6

# Signals carry a single point timestamp; expand it to a window this many
# seconds on each side (matches the 5s highlight window used elsewhere).
SIGNAL_WINDOW_SECONDS = 5.0


def _signal_fields(signal: Any) -> tuple[float, str, float]:
    """Extract (seconds, signal_type, confidence) from a ValueSignal or dict."""
    if isinstance(signal, dict):
        return (
            float(signal.get("seconds", 0.0)),
            str(signal.get("type", "")),
            float(signal.get("confidence", 0.0)),
        )
    timestamp = signal.timestamp
    ms = getattr(timestamp, "milliseconds", None)
    seconds = float(ms) / 1000.0 if ms is not None else float(timestamp)
    return seconds, signal.signal_type, float(signal.confidence)


def _merge_windows(windows: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Merge overlapping/touching (start, end) windows."""
    merged: list[list[float]] = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(start, end) for start, end in merged]


def _subtract_windows(
    cuts: list[tuple[float, float]],
    protects: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Remove protected ranges from cut ranges."""
    result: list[tuple[float, float]] = []
    for cut_start, cut_end in cuts:
        pieces = [(cut_start, cut_end)]
        for p_start, p_end in protects:
            next_pieces: list[tuple[float, float]] = []
            for start, end in pieces:
                if p_end <= start or p_start >= end:
                    next_pieces.append((start, end))
                    continue
                if start < p_start:
                    next_pieces.append((start, p_start))
                if p_end < end:
                    next_pieces.append((p_end, end))
            pieces = next_pieces
        result.extend(pieces)
    return [(start, end) for start, end in result if end > start]


def derive_signal_cut_windows(
    value_signals: list[Any],
    duration_seconds: float,
    confidence_threshold: float = SIGNAL_CONFIDENCE_THRESHOLD,
    window_seconds: float = SIGNAL_WINDOW_SECONDS,
) -> list[tuple[float, float]]:
    """Turn value signals into (start, end) cut windows in seconds.

    Negative signals above the threshold propose cuts; positive signals above
    the threshold protect their window, overriding overlapping cuts.
    """
    cuts: list[tuple[float, float]] = []
    protects: list[tuple[float, float]] = []
    for signal in value_signals or []:
        seconds, signal_type, confidence = _signal_fields(signal)
        if confidence < confidence_threshold:
            continue
        start = max(seconds - window_seconds, 0.0)
        end = min(seconds + window_seconds, duration_seconds)
        if end <= start:
            continue
        if signal_type in CUT_SIGNAL_TYPES:
            cuts.append((start, end))
        elif signal_type in PROTECT_SIGNAL_TYPES:
            protects.append((start, end))
    return _subtract_windows(_merge_windows(cuts), _merge_windows(protects))


def derive_signal_protect_windows(
    value_signals: list[Any],
    duration_seconds: float,
    confidence_threshold: float = SIGNAL_CONFIDENCE_THRESHOLD,
    window_seconds: float = SIGNAL_WINDOW_SECONDS,
) -> list[tuple[float, float]]:
    """Return merged (start, end) windows for high-confidence positive signals."""
    protects: list[tuple[float, float]] = []
    for signal in value_signals or []:
        seconds, signal_type, confidence = _signal_fields(signal)
        if confidence < confidence_threshold or signal_type not in PROTECT_SIGNAL_TYPES:
            continue
        start = max(seconds - window_seconds, 0.0)
        end = min(seconds + window_seconds, duration_seconds)
        if end > start:
            protects.append((start, end))
    return _merge_windows(protects)
