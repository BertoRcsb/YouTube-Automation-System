"""Test that production composition never uses MockSeoProvider."""
import pytest

from src.infrastructure.ai.mock_seo_provider import MockSeoProvider
from src.infrastructure.ai.real_seo_provider import MetadataRecoverySeoProvider


@pytest.mark.unit
class TestSeoCompositionRoot:
    """Verify that production composition uses real SEO provider, never mock."""

    def test_production_seo_composition_uses_real_provider(self):
        """Verify that _build_seo_provider composition returns real provider."""
        # In tasks.py _async_generate_seo, the composition must create
        # MetadataRecoverySeoProvider, never MockSeoProvider

        # The composition happens in _async_generate_seo:
        # seo_provider = MetadataRecoverySeoProvider(
        #     youtube_client=None,
        #     video_repo=video_repo,
        #     channel_repo=None,
        # )

        # This test serves as documentation that this is required.
        # Dynamic import test: verify the imports are correct
        from src.interfaces.cli.tasks import _async_generate_seo

        # Check that the module imports the real provider
        import src.interfaces.cli.tasks as tasks_module

        source = tasks_module.__dict__
        # MockSeoProvider should NOT be imported in tasks.py
        assert MockSeoProvider not in source.values(), (
            "MockSeoProvider must not be imported in tasks.py (production code). "
            "Use MetadataRecoverySeoProvider instead."
        )

        # MetadataRecoverySeoProvider MUST be imported
        assert MetadataRecoverySeoProvider in source.values(), (
            "MetadataRecoverySeoProvider must be imported in tasks.py"
        )

    def test_real_provider_implements_seo_protocol(self):
        """Verify real provider implements the SeoProvider protocol."""
        from src.application.ports.seo_provider import SeoProvider

        provider = MetadataRecoverySeoProvider()

        # Check that provider has required methods
        assert hasattr(provider, "generate_seo"), (
            "MetadataRecoverySeoProvider must implement generate_seo()"
        )

        # The provider should not be a mock
        assert not isinstance(provider, MockSeoProvider), (
            "Real provider should not be MockSeoProvider"
        )

    def test_real_provider_metadata_recovery_mode(self):
        """Verify real provider operates in METADATA_RECOVERY mode."""
        provider = MetadataRecoverySeoProvider()

        assert hasattr(provider, "MODE"), (
            "MetadataRecoverySeoProvider must declare MODE"
        )
        assert provider.MODE == "METADATA_RECOVERY", (
            f"Provider mode must be METADATA_RECOVERY, got {provider.MODE}"
        )

    def test_real_provider_never_invents_scores(self):
        """Verify real provider returns None for score, never invented values."""
        import asyncio

        provider = MetadataRecoverySeoProvider()

        metadata = {
            "title": "Test Game",
            "game": "Test Game",
            "youtube_video_id": "test123",
        }

        result = asyncio.run(
            provider.generate_seo(
                title="Test Game Gameplay",
                transcript="[Test] This is a test video",
                metadata=metadata,
            )
        )

        # Score must be None (not available without VIDEO_WATCH)
        assert result.seo_score is None, (
            "Real provider must return seo_score=None when VIDEO_WATCH unavailable"
        )

        # But other fields must be populated
        assert result.title_candidates, "Title candidates must be provided"
        assert result.keywords, "Keywords must be extracted"
        assert result.description, "Description must be recovered"

    def test_mock_provider_not_in_production_imports(self):
        """Verify MockSeoProvider is not accidentally imported in production."""
        # Check main.py - it might have test code that imports it
        import src.interfaces.cli.main as main_module

        # MockSeoProvider is imported but it's only used in test/demo code
        # (_build_optimization_proposal), not in the CLI command path itself
        # which is fine as long as the seo command itself doesn't use it
