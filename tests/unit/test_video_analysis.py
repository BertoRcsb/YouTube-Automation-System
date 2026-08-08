import pytest
from uuid import uuid4

from src.application.ports.ai_provider import (
    KeyMoment,
    PacingIssue,
    VideoAnalysisResult,
)
from src.domain.entities.edit_plan import SegmentType
from src.domain.services.video_analysis_service import VideoAnalysisService
from src.domain.value_objects.timestamp import Timestamp
from src.infrastructure.ai.mock_ai_provider import MockAiProvider


class TestMockAiProvider:
    @pytest.mark.asyncio
    async def test_analyze_video(self):
        """Test mock AI provider."""
        provider = MockAiProvider()

        transcript = "The player makes an amazing kill. Long period of waiting. Another kill happens."
        metadata = {
            "title": "Epic Gaming Moments",
            "description": "Best plays",
            "game": "arma-reforger",
            "duration_seconds": 3600,
        }

        result = await provider.analyze_video(
            transcript=transcript,
            metadata=metadata,
        )

        assert isinstance(result, VideoAnalysisResult)
        assert isinstance(result.engagement_score, float)
        assert 0 <= result.engagement_score <= 100
        assert len(result.key_moments) >= 0
        assert len(result.pacing_issues) >= 0
        assert len(result.recommendations) > 0

    @pytest.mark.asyncio
    async def test_extract_key_moments(self):
        """Test key moment extraction."""
        transcript = "The player kills the enemy with a headshot."
        metadata = {"title": "Test", "duration_seconds": 3600}

        provider = MockAiProvider()
        moments = provider._extract_key_moments(transcript, metadata)

        assert len(moments) > 0
        assert all(hasattr(m, "timestamp") for m in moments)
        assert all(hasattr(m, "moment_type") for m in moments)


class TestVideoAnalysisService:
    def test_create_edit_plan_from_analysis(self):
        """Test edit plan creation from analysis."""
        video_id = uuid4()

        key_moments = [
            KeyMoment(
                timestamp=Timestamp(10000),
                moment_type="kill",
                description="Test kill",
                confidence=0.9,
            ),
        ]

        pacing_issues = [
            PacingIssue(
                start=Timestamp(20000),
                end=Timestamp(30000),
                issue_type="slow_pacing",
                severity=0.7,
            ),
        ]

        analysis = VideoAnalysisResult(
            key_moments=key_moments,
            pacing_issues=pacing_issues,
            engagement_score=75.0,
            recommendations=["Test recommendation"],
        )

        edit_plan = VideoAnalysisService.create_edit_plan_from_analysis(
            video_id,
            analysis,
            duration_seconds=3600.0,
        )

        assert edit_plan.video_id == video_id
        assert len(edit_plan.segments) > 0

        # Should have at least one CUT segment for pacing issue
        cut_segments = [s for s in edit_plan.segments if s.segment_type == SegmentType.CUT]
        assert len(cut_segments) > 0

    def test_merge_segments(self):
        """Test segment merging."""
        from src.domain.entities.edit_plan import EditSegment

        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(5000),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(4000),
                end=Timestamp(10000),
                segment_type=SegmentType.KEEP,
            ),
        ]

        merged = VideoAnalysisService._merge_segments(segments)

        # Should merge overlapping KEEP segments
        assert len(merged) == 1
        assert merged[0].start.milliseconds == 0
        assert merged[0].end.milliseconds == 10000

    def test_get_cut_duration(self):
        """Test cut duration calculation."""
        from src.domain.entities.edit_plan import EditSegment

        video_id = uuid4()
        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(5000),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(5000),
                end=Timestamp(15000),
                segment_type=SegmentType.CUT,
            ),
        ]

        edit_plan = VideoAnalysisService.__new__(VideoAnalysisService)
        edit_plan.id = uuid4()
        edit_plan.video_id = video_id
        edit_plan.segments = segments
        edit_plan.created_at = None
        edit_plan.updated_at = None

        cut_duration = VideoAnalysisService.get_cut_duration(edit_plan)

        assert cut_duration == 10.0  # 10 seconds
