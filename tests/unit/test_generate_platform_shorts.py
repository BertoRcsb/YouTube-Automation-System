"""Tests for GeneratePlatformShortsUseCase."""

from unittest.mock import MagicMock, AsyncMock
import pytest

from src.application.use_cases.shorts.generate_platform_shorts import (
    GeneratePlatformShortsUseCase,
)
from src.application.ports.ai_provider import ValueSignal
from src.application.services.knowledge_base import KnowledgeBase
from src.application.services.shorts_renderer import ShortsRenderer
from src.domain.services.value_signal_mapping import SIGNAL_CONFIDENCE_THRESHOLD


@pytest.mark.unit
class TestGeneratePlatformShortsUseCase:
    """Test suite for GeneratePlatformShortsUseCase."""

    @pytest.fixture
    def fake_knowledge_base(self):
        """Create a fake KnowledgeBase for testing."""
        kb = MagicMock(spec=KnowledgeBase)
        kb.platform_spec.return_value = {"sweet_spot_s": [15, 34]}
        return kb

    @pytest.fixture
    def fake_renderer(self):
        """Create a fake ShortsRenderer for testing."""
        renderer = MagicMock(spec=ShortsRenderer)
        renderer.render = MagicMock()
        return renderer

    @pytest.fixture
    def use_case(self, fake_knowledge_base, fake_renderer):
        """Create a use case instance with mocks."""
        return GeneratePlatformShortsUseCase(
            knowledge_base=fake_knowledge_base,
            renderer=fake_renderer,
        )

    def test_select_moments_filters_positive_signals_above_threshold(self, use_case):
        """Test that positive signals above confidence threshold are selected."""
        value_signals = [
            {
                "seconds": 10.0,
                "type": "ACTION",
                "confidence": 0.9,
                "description": "First action",
            },
            {
                "seconds": 30.0,
                "type": "TENSION",
                "confidence": 0.8,
                "description": "Tension moment",
            },
            {
                "seconds": 50.0,
                "type": "FUNNY",
                "confidence": 0.5,  # Below threshold of 0.6
                "description": "Funny but weak",
            },
        ]
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=3)

        # Should have exactly 2 clips (0.9 and 0.8, not 0.5)
        assert len(result["clips"]) == 2
        assert result["reason"] is None

        # Check order by confidence (descending)
        assert result["clips"][0]["confidence"] == 0.9
        assert result["clips"][1]["confidence"] == 0.8

        # Check start/end calculation: start = peak - 2, end = start + 15 (min duration)
        assert result["clips"][0]["start"] == 8.0  # 10.0 - 2.0
        assert result["clips"][0]["end"] == 23.0   # 8.0 + 15
        assert result["clips"][1]["start"] == 28.0  # 30.0 - 2.0
        assert result["clips"][1]["end"] == 43.0   # 28.0 + 15

        # Check source
        assert result["clips"][0]["source"] == "value_signal"
        assert result["clips"][1]["source"] == "value_signal"

    def test_select_moments_detects_overlap(self, use_case):
        """Test that overlapping clips are filtered (only highest confidence kept)."""
        # Two signals that would create overlapping clips
        value_signals = [
            {
                "seconds": 20.0,
                "type": "ACTION",
                "confidence": 0.95,  # Will be kept
                "description": "High confidence",
            },
            {
                "seconds": 25.0,
                "type": "TENSION",
                "confidence": 0.85,  # Would overlap, should be rejected
                "description": "Lower confidence but overlaps",
            },
        ]
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=3)

        # Should have exactly 1 clip (the high-confidence one)
        assert len(result["clips"]) == 1
        assert result["clips"][0]["confidence"] == 0.95
        assert result["clips"][0]["start"] == 18.0
        assert result["clips"][0]["end"] == 33.0

    def test_select_moments_fallback_to_key_moments(self, use_case):
        """Test fallback to key moments when no positive value signals exist."""
        value_signals = []
        key_moments = [
            {
                "seconds": 15.0,
                "type": "scene_change",
                "confidence": 0.9,
                "description": "Key moment 1",
            },
            {
                "seconds": 40.0,
                "type": "speech_pause",
                "confidence": 0.7,
                "description": "Key moment 2",
            },
        ]

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=3)

        # Should use key moments
        assert len(result["clips"]) == 2
        assert result["reason"] is None

        # Check that source is "key_moment" and signal_type is None
        assert result["clips"][0]["source"] == "key_moment"
        assert result["clips"][0]["signal_type"] is None
        assert result["clips"][0]["confidence"] == 0.9

        # Verify start/end calculation
        assert result["clips"][0]["start"] == 13.0  # 15.0 - 2.0
        assert result["clips"][0]["end"] == 28.0    # 13.0 + 15

    def test_select_moments_empty_lists_returns_empty_with_reason(self, use_case):
        """Test that empty value_signals and key_moments returns empty clips."""
        value_signals = []
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=3)

        assert result["clips"] == []
        assert result["reason"] == "NO_HIGH_VALUE_MOMENTS"

    def test_select_moments_respects_max_clips(self, use_case):
        """Test that max_clips limit is respected."""
        value_signals = [
            {
                "seconds": 10.0,
                "type": "ACTION",
                "confidence": 0.9,
                "description": "Clip 1",
            },
            {
                "seconds": 100.0,
                "type": "TENSION",
                "confidence": 0.85,
                "description": "Clip 2",
            },
            {
                "seconds": 200.0,
                "type": "FUNNY",
                "confidence": 0.8,
                "description": "Clip 3",
            },
            {
                "seconds": 300.0,
                "type": "PAYOFF",
                "confidence": 0.75,
                "description": "Clip 4",
            },
        ]
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=2)

        # Should only have 2 clips despite 4 candidates
        assert len(result["clips"]) == 2
        assert result["clips"][0]["confidence"] == 0.9
        assert result["clips"][1]["confidence"] == 0.85

    def test_select_moments_sorts_by_confidence_descending(self, use_case):
        """Test that selected clips are sorted by confidence descending."""
        value_signals = [
            {
                "seconds": 50.0,
                "type": "ACTION",
                "confidence": 0.65,
                "description": "Lower",
            },
            {
                "seconds": 10.0,
                "type": "TENSION",
                "confidence": 0.9,
                "description": "Higher",
            },
            {
                "seconds": 100.0,
                "type": "PAYOFF",
                "confidence": 0.8,
                "description": "Middle",
            },
        ]
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=5)

        confidences = [clip["confidence"] for clip in result["clips"]]
        assert confidences == [0.9, 0.8, 0.65]

    def test_select_moments_with_different_platform_specs(self, use_case):
        """Test that platform-specific sweet_spot is used correctly."""
        # Customize knowledge base to return different sweet spot for reels
        use_case.knowledge_base.platform_spec.return_value = {"sweet_spot_s": [7, 30]}

        value_signals = [
            {
                "seconds": 20.0,
                "type": "ACTION",
                "confidence": 0.9,
                "description": "Action",
            },
        ]
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "reels", max_clips=3)

        # Duration should be min of sweet_spot = 7
        assert result["clips"][0]["start"] == 18.0  # 20.0 - 2.0
        assert result["clips"][0]["end"] == 25.0    # 18.0 + 7

    def test_strict_editorial_rules_reject_generic_and_weak_signals(self, use_case):
        use_case.knowledge_base.shorts_editorial_rules.return_value = {
            "selection": {
                "minimum_signal_confidence": 0.75,
                "candidate_signal_types": ["ACTION", "FUNNY"],
                "allow_unclassified_key_moments": False,
            }
        }
        result = use_case.select_moments(
            [
                {"seconds": 10, "type": "INFORMATION", "confidence": 0.99},
                {"seconds": 30, "type": "ACTION", "confidence": 0.70},
                {"seconds": 50, "type": "ACTION", "confidence": 0.95},
            ],
            [{"seconds": 70, "type": "scene_change", "confidence": 0.99}],
            "tiktok",
            max_clips=3,
        )

        assert len(result["clips"]) == 1
        assert result["clips"][0]["signal_type"] == "ACTION"
        assert result["clips"][0]["confidence"] == 0.95

    def test_select_moments_start_clamp_to_zero(self, use_case):
        """Test that start time is clamped to 0.0 when peak is close to beginning."""
        value_signals = [
            {
                "seconds": 1.0,
                "type": "ACTION",
                "confidence": 0.9,
                "description": "Early action",
            },
        ]
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=3)

        # start should be max(0, 1.0 - 2.0) = 0.0
        assert result["clips"][0]["start"] == 0.0
        assert result["clips"][0]["end"] == 15.0  # 0.0 + 15

    def test_clips_overlap_detection(self):
        """Test the overlap detection logic."""
        # Test overlapping clips
        assert GeneratePlatformShortsUseCase._clips_overlap(10, 20, 15, 25) is True
        assert GeneratePlatformShortsUseCase._clips_overlap(15, 25, 10, 20) is True

        # Test non-overlapping clips
        assert GeneratePlatformShortsUseCase._clips_overlap(10, 20, 20, 30) is False
        assert GeneratePlatformShortsUseCase._clips_overlap(20, 30, 10, 20) is False

        # Test adjacent clips (touching edges)
        assert GeneratePlatformShortsUseCase._clips_overlap(10, 20, 20, 30) is False

        # Test contained clips
        assert GeneratePlatformShortsUseCase._clips_overlap(10, 30, 15, 25) is True
        assert GeneratePlatformShortsUseCase._clips_overlap(15, 25, 10, 30) is True

    @pytest.mark.asyncio
    async def test_generate_dry_run(self, use_case):
        """Test generate with execute=False (dry-run mode)."""
        analysis = {
            "value_signals": [
                {
                    "seconds": 10.0,
                    "type": "ACTION",
                    "confidence": 0.9,
                    "description": "Action",
                },
            ],
            "key_moments": [],
        }

        result = await use_case.generate(
            analysis,
            platforms=["tiktok"],
            max_clips=3,
            execute=False,
            source_video_path="/tmp/video.mp4",
        )

        # Should not call renderer in dry-run
        use_case.renderer.render.assert_not_called()

        # Should still have platform results
        assert "platforms" in result
        assert "tiktok" in result["platforms"]
        assert len(result["platforms"]["tiktok"]["clips"]) == 1

    @pytest.mark.asyncio
    async def test_generate_multiple_platforms(self, use_case):
        """Test generate with multiple platforms."""
        analysis = {
            "value_signals": [
                {
                    "seconds": 10.0,
                    "type": "ACTION",
                    "confidence": 0.9,
                    "description": "Action",
                },
                {
                    "seconds": 50.0,
                    "type": "TENSION",
                    "confidence": 0.85,
                    "description": "Tension",
                },
            ],
            "key_moments": [],
        }

        result = await use_case.generate(
            analysis,
            platforms=["tiktok", "reels"],
            max_clips=2,
            execute=False,
        )

        # Should have results for both platforms
        assert "tiktok" in result["platforms"]
        assert "reels" in result["platforms"]

        # Each should have the same clips (same algorithm)
        assert len(result["platforms"]["tiktok"]["clips"]) == 2
        assert len(result["platforms"]["reels"]["clips"]) == 2

    def test_only_positive_signals_selected(self, use_case):
        """Test that only positive value signals are selected, not negative ones."""
        value_signals = [
            {
                "seconds": 10.0,
                "type": "ACTION",
                "confidence": 0.9,
                "description": "Good",
            },
            {
                "seconds": 20.0,
                "type": "DEAD_TIME",  # Negative signal
                "confidence": 0.9,
                "description": "Bad",
            },
            {
                "seconds": 30.0,
                "type": "MENU",  # Negative signal
                "confidence": 0.9,
                "description": "Bad",
            },
        ]
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=5)

        # Should only have 1 clip (only the positive ACTION signal)
        assert len(result["clips"]) == 1
        assert result["clips"][0]["signal_type"] == "ACTION"

    def test_select_moments_with_empty_value_signals_but_valid_key_moments(self, use_case):
        """Test fallback to key moments when value_signals is None or empty."""
        # Test with None
        result = use_case.select_moments(None, [{"seconds": 15.0, "type": "moment", "confidence": 0.9, "description": "test"}], "tiktok", max_clips=3)
        assert len(result["clips"]) == 1
        assert result["clips"][0]["source"] == "key_moment"

        # Test with empty list
        result = use_case.select_moments([], [{"seconds": 15.0, "type": "moment", "confidence": 0.9, "description": "test"}], "tiktok", max_clips=3)
        assert len(result["clips"]) == 1
        assert result["clips"][0]["source"] == "key_moment"

    def test_signal_fields_extraction(self, use_case):
        """Test correct extraction of fields from both dict and object formats."""
        # Dict format
        signal_dict = {
            "seconds": 10.0,
            "type": "ACTION",
            "confidence": 0.9,
            "description": "Test action",
        }
        result = use_case.select_moments([signal_dict], [], "tiktok", max_clips=3)
        assert len(result["clips"]) == 1
        assert result["clips"][0]["confidence"] == 0.9

    def test_multiple_clips_with_complex_overlaps(self, use_case):
        """Test complex overlap scenarios with multiple clips."""
        # Create a complex scenario:
        # Clip 1: 20-35 (peak at 22)
        # Clip 2: 50-65 (peak at 52)
        # Clip 3: 55-70 (peak at 57) <- overlaps with Clip 2
        # Expected: Clip 1 (high conf) and Clip 2 (higher conf than 3), not Clip 3
        value_signals = [
            {
                "seconds": 22.0,
                "type": "ACTION",
                "confidence": 0.95,
                "description": "Action 1",
            },
            {
                "seconds": 52.0,
                "type": "TENSION",
                "confidence": 0.90,
                "description": "Tension 1",
            },
            {
                "seconds": 57.0,
                "type": "PAYOFF",
                "confidence": 0.85,
                "description": "Payoff overlaps",
            },
        ]
        key_moments = []

        result = use_case.select_moments(value_signals, key_moments, "tiktok", max_clips=5)

        # Should have 2 clips (1st and 2nd, but not 3rd due to overlap with 2nd)
        assert len(result["clips"]) == 2
        assert result["clips"][0]["confidence"] == 0.95
        assert result["clips"][1]["confidence"] == 0.90
