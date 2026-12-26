"""Six permanent learning ledgers and conservative promotion policy."""

from dataclasses import dataclass

LEDGER_NAMES = (
    "channel_performance",
    "market_benchmarks",
    "seo_packaging",
    "live_performance",
    "video_performance",
    "shorts_performance",
)


@dataclass(frozen=True)
class PromotionDecision:
    promoted: bool
    reason: str
    improvement: float | None = None


def evaluate_promotion(
    baseline: float | None,
    candidate: float | None,
    *,
    min_improvement: float = 0.10,
    max_regression: float = 0.05,
) -> PromotionDecision:
    if baseline is None or candidate is None:
        return PromotionDecision(False, "IMMATURE_OR_UNAVAILABLE")
    if baseline == 0:
        return PromotionDecision(
            candidate > 0, "BASELINE_ZERO" if candidate <= 0 else "IMPROVED", None
        )
    improvement = (candidate - baseline) / abs(baseline)
    if improvement < -max_regression:
        return PromotionDecision(False, "REGRESSION_EXCEEDS_TOLERANCE", improvement)
    if improvement < min_improvement:
        return PromotionDecision(False, "IMPROVEMENT_BELOW_THRESHOLD", improvement)
    return PromotionDecision(True, "PROMOTED", improvement)


def ledger_names() -> tuple[str, ...]:
    return LEDGER_NAMES
