from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from os import environ


class ProviderTier(StrEnum):
    """Pricing tier of an LLM provider."""

    PAID = "PAID"
    FREE = "FREE"
    LOCAL = "LOCAL"


@dataclass(frozen=True, slots=True)
class ProviderProfile:
    """Metadata about an LLM provider and its capabilities.

    Attributes:
        name: Provider identifier ("anthropic", "openai", "gemini", "local").
        kind: What this provider does ("text", "vision", "image").
        tier: Pricing tier (PAID, FREE, LOCAL).
        quality_rank: Quality ordering (0=best, anthropic=0, openai=1, gemini=2, local=9).
        usd_per_mtok_in: Cost per million input tokens, or None if unknown.
        usd_per_mtok_out: Cost per million output tokens, or None if unknown.
        rpm: Requests per minute limit, or None if unlimited.
        daily_request_cap: Daily request limit, or None if unlimited.

    CRITICAL RULE: unknown cost must be None, NEVER 0.0.
    Zero means "free" and would pass the guard for expensive calls.
    """

    name: str
    kind: str
    tier: ProviderTier
    quality_rank: int
    usd_per_mtok_in: float | None
    usd_per_mtok_out: float | None
    rpm: int | None
    daily_request_cap: int | None


def _tier_for(provider: str, env: Mapping[str, str], *, default: ProviderTier) -> ProviderTier:
    """Resolve o tier de um provider a partir de LLM_TIER_<PROVIDER>.

    O tier nao e propriedade do modelo, e da CONTA: a mesma chave Gemini pode
    estar no free tier ou num projeto faturado. Por isso e configuravel, com
    default FREE para o Gemini (uso pretendido: fallback sem custo).
    """
    raw = (env.get(f"LLM_TIER_{provider.upper()}") or "").strip().upper()
    if raw in {t.value for t in ProviderTier}:
        return ProviderTier(raw)
    return default


def load_profiles(env: Mapping[str, str] | None = None) -> dict[tuple[str, str], ProviderProfile]:
    """Load provider profiles from environment variables.

    Environment variables follow the pattern:
    - LLM_PRICE_{PROVIDER}_{IN|OUT}: USD per million tokens (None if unset)
    - LLM_RPM_{PROVIDER}: Requests per minute limit
    - LLM_DAILY_CAP_{PROVIDER}: Daily request cap

    Args:
        env: Environment dict (defaults to os.environ).

    Returns:
        Dictionary keyed by (name, kind) tuples.
    """
    if env is None:
        env = environ

    profiles: dict[tuple[str, str], ProviderProfile] = {}

    # Anthropic (primary, highest quality)
    profiles[("anthropic", "text")] = ProviderProfile(
        name="anthropic",
        kind="text",
        tier=_tier_for("anthropic", env, default=ProviderTier.PAID),
        quality_rank=0,
        usd_per_mtok_in=_parse_float(env.get("LLM_PRICE_ANTHROPIC_IN")),
        usd_per_mtok_out=_parse_float(env.get("LLM_PRICE_ANTHROPIC_OUT")),
        rpm=_parse_int(env.get("LLM_RPM_ANTHROPIC")),
        daily_request_cap=_parse_int(env.get("LLM_DAILY_CAP_ANTHROPIC")),
    )

    profiles[("anthropic", "vision")] = ProviderProfile(
        name="anthropic",
        kind="vision",
        tier=_tier_for("anthropic", env, default=ProviderTier.PAID),
        quality_rank=0,
        usd_per_mtok_in=_parse_float(env.get("LLM_PRICE_ANTHROPIC_IN")),
        usd_per_mtok_out=_parse_float(env.get("LLM_PRICE_ANTHROPIC_OUT")),
        rpm=_parse_int(env.get("LLM_RPM_ANTHROPIC")),
        daily_request_cap=_parse_int(env.get("LLM_DAILY_CAP_ANTHROPIC")),
    )

    # OpenAI (second-best quality)
    profiles[("openai", "text")] = ProviderProfile(
        name="openai",
        kind="text",
        tier=_tier_for("openai", env, default=ProviderTier.PAID),
        quality_rank=1,
        usd_per_mtok_in=_parse_float(env.get("LLM_PRICE_OPENAI_IN")),
        usd_per_mtok_out=_parse_float(env.get("LLM_PRICE_OPENAI_OUT")),
        rpm=_parse_int(env.get("LLM_RPM_OPENAI")),
        daily_request_cap=_parse_int(env.get("LLM_DAILY_CAP_OPENAI")),
    )

    profiles[("openai", "image")] = ProviderProfile(
        name="openai",
        kind="image",
        tier=_tier_for("openai", env, default=ProviderTier.PAID),
        quality_rank=1,
        usd_per_mtok_in=_parse_float(env.get("LLM_PRICE_OPENAI_IN")),
        usd_per_mtok_out=_parse_float(env.get("LLM_PRICE_OPENAI_OUT")),
        rpm=_parse_int(env.get("LLM_RPM_OPENAI")),
        daily_request_cap=_parse_int(env.get("LLM_DAILY_CAP_OPENAI")),
    )

    # Google Gemini (third-best quality)
    profiles[("gemini", "text")] = ProviderProfile(
        name="gemini",
        kind="text",
        tier=_tier_for("gemini", env, default=ProviderTier.FREE),
        quality_rank=2,
        usd_per_mtok_in=_parse_float(env.get("LLM_PRICE_GEMINI_IN")),
        usd_per_mtok_out=_parse_float(env.get("LLM_PRICE_GEMINI_OUT")),
        rpm=_parse_int(env.get("LLM_RPM_GEMINI")),
        daily_request_cap=_parse_int(env.get("LLM_DAILY_CAP_GEMINI")),
    )

    profiles[("gemini", "vision")] = ProviderProfile(
        name="gemini",
        kind="vision",
        tier=_tier_for("gemini", env, default=ProviderTier.FREE),
        quality_rank=2,
        usd_per_mtok_in=_parse_float(env.get("LLM_PRICE_GEMINI_IN")),
        usd_per_mtok_out=_parse_float(env.get("LLM_PRICE_GEMINI_OUT")),
        rpm=_parse_int(env.get("LLM_RPM_GEMINI")),
        daily_request_cap=_parse_int(env.get("LLM_DAILY_CAP_GEMINI")),
    )

    # Local (lowest quality, always free)
    profiles[("local", "text")] = ProviderProfile(
        name="local",
        kind="text",
        tier=ProviderTier.LOCAL,
        quality_rank=9,
        usd_per_mtok_in=None,
        usd_per_mtok_out=None,
        rpm=None,
        daily_request_cap=None,
    )

    profiles[("local", "vision")] = ProviderProfile(
        name="local",
        kind="vision",
        tier=ProviderTier.LOCAL,
        quality_rank=9,
        usd_per_mtok_in=None,
        usd_per_mtok_out=None,
        rpm=None,
        daily_request_cap=None,
    )

    profiles[("local", "image")] = ProviderProfile(
        name="local",
        kind="image",
        tier=ProviderTier.LOCAL,
        quality_rank=9,
        usd_per_mtok_in=None,
        usd_per_mtok_out=None,
        rpm=None,
        daily_request_cap=None,
    )

    return profiles


def _parse_float(value: str | None) -> float | None:
    """Parse float from env, return None if invalid or missing."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _parse_int(value: str | None) -> int | None:
    """Parse int from env, return None if invalid or missing."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except ValueError:
        return None
