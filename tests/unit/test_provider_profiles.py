"""Tests for LLM provider profiles."""

import pytest

from src.infrastructure.ai.routing.profiles import ProviderProfile, ProviderTier, load_profiles


class TestProviderProfile:
    """Test ProviderProfile creation and properties."""

    def test_create_profile(self):
        """Test creating a provider profile."""
        profile = ProviderProfile(
            name="anthropic",
            kind="text",
            tier=ProviderTier.PAID,
            quality_rank=0,
            usd_per_mtok_in=0.003,
            usd_per_mtok_out=0.015,
            rpm=10000,
            daily_request_cap=None,
        )
        assert profile.name == "anthropic"
        assert profile.tier == ProviderTier.PAID
        assert profile.quality_rank == 0

    def test_profile_is_frozen(self):
        """Profile should be immutable."""
        profile = ProviderProfile(
            name="anthropic",
            kind="text",
            tier=ProviderTier.PAID,
            quality_rank=0,
            usd_per_mtok_in=0.003,
            usd_per_mtok_out=0.015,
            rpm=None,
            daily_request_cap=None,
        )

        with pytest.raises(AttributeError):
            profile.name = "openai"

    def test_unknown_price_is_none_not_zero(self):
        """CRITICAL: unknown price must be None, NEVER 0.0."""
        profile = ProviderProfile(
            name="provider",
            kind="text",
            tier=ProviderTier.PAID,
            quality_rank=5,
            usd_per_mtok_in=None,  # Unknown cost
            usd_per_mtok_out=None,
            rpm=None,
            daily_request_cap=None,
        )

        # Assertion: None is not the same as 0.0
        assert profile.usd_per_mtok_in is None
        assert profile.usd_per_mtok_out is None
        assert profile.usd_per_mtok_in != 0.0


class TestLoadProfiles:
    """Test profile loading from environment."""

    def test_load_profiles_default_no_env(self):
        """Load profiles with empty env should have None costs."""
        profiles = load_profiles({})

        # Anthropic PAID should have entries
        assert ("anthropic", "text") in profiles
        assert ("anthropic", "vision") in profiles

        # Default env: prices should be None
        anthropic_text = profiles[("anthropic", "text")]
        assert anthropic_text.usd_per_mtok_in is None
        assert anthropic_text.usd_per_mtok_out is None

    def test_load_profiles_with_prices(self):
        """Load profiles with price env vars."""
        env = {
            "LLM_PRICE_ANTHROPIC_IN": "0.003",
            "LLM_PRICE_ANTHROPIC_OUT": "0.015",
            "LLM_PRICE_OPENAI_IN": "0.0005",
            "LLM_PRICE_OPENAI_OUT": "0.0015",
        }
        profiles = load_profiles(env)

        anthropic = profiles[("anthropic", "text")]
        assert anthropic.usd_per_mtok_in == 0.003
        assert anthropic.usd_per_mtok_out == 0.015

        openai = profiles[("openai", "text")]
        assert openai.usd_per_mtok_in == 0.0005
        assert openai.usd_per_mtok_out == 0.0015

    def test_load_profiles_with_limits(self):
        """Load profiles with RPM and daily cap."""
        env = {
            "LLM_RPM_ANTHROPIC": "10000",
            "LLM_DAILY_CAP_ANTHROPIC": "5000",
        }
        profiles = load_profiles(env)

        anthropic = profiles[("anthropic", "text")]
        assert anthropic.rpm == 10000
        assert anthropic.daily_request_cap == 5000

    def test_load_profiles_all_providers(self):
        """All major providers and kinds should be loaded."""
        profiles = load_profiles({})

        # Anthropic
        assert ("anthropic", "text") in profiles
        assert ("anthropic", "vision") in profiles

        # OpenAI
        assert ("openai", "text") in profiles
        assert ("openai", "image") in profiles

        # Google Gemini
        assert ("gemini", "text") in profiles
        assert ("gemini", "vision") in profiles

        # Local
        assert ("local", "text") in profiles
        assert ("local", "vision") in profiles
        assert ("local", "image") in profiles

    def test_quality_rank_ordering(self):
        """Quality ranks should order providers: anthropic < openai < gemini < local."""
        profiles = load_profiles({})

        anthropic = profiles[("anthropic", "text")]
        openai = profiles[("openai", "text")]
        gemini = profiles[("gemini", "text")]
        local = profiles[("local", "text")]

        # Rank 0 is best
        assert anthropic.quality_rank == 0
        assert openai.quality_rank == 1
        assert gemini.quality_rank == 2
        assert local.quality_rank == 9

    def test_tier_classification(self):
        """Providers should be classified by tier."""
        profiles = load_profiles({})

        anthropic = profiles[("anthropic", "text")]
        openai = profiles[("openai", "text")]
        gemini = profiles[("gemini", "text")]
        local = profiles[("local", "text")]

        assert anthropic.tier == ProviderTier.PAID
        assert openai.tier == ProviderTier.PAID
        # Gemini defaulta para FREE: o uso pretendido e fallback sem custo.
        # Conta faturada se declara com LLM_TIER_GEMINI=PAID.
        assert gemini.tier == ProviderTier.FREE
        assert (
            load_profiles({"LLM_TIER_GEMINI": "PAID"})[("gemini", "text")].tier == ProviderTier.PAID
        )
        assert local.tier == ProviderTier.LOCAL

    def test_local_always_free(self):
        """Local provider should never have pricing."""
        profiles = load_profiles(
            {
                "LLM_PRICE_ANTHROPIC_IN": "0.003",
                "LLM_PRICE_ANTHROPIC_OUT": "0.015",
            }
        )

        local_text = profiles[("local", "text")]
        local_vision = profiles[("local", "vision")]
        local_image = profiles[("local", "image")]

        # Local prices should always be None
        assert local_text.usd_per_mtok_in is None
        assert local_text.usd_per_mtok_out is None
        assert local_vision.usd_per_mtok_in is None
        assert local_image.usd_per_mtok_in is None

    def test_invalid_env_values_become_none(self):
        """Invalid numeric env values should become None or default."""
        env = {
            "LLM_PRICE_ANTHROPIC_IN": "invalid",
            "LLM_PRICE_ANTHROPIC_OUT": "",
            "LLM_RPM_ANTHROPIC": "not_a_number",
        }
        profiles = load_profiles(env)

        anthropic = profiles[("anthropic", "text")]
        assert anthropic.usd_per_mtok_in is None
        assert anthropic.usd_per_mtok_out is None
        assert anthropic.rpm is None
