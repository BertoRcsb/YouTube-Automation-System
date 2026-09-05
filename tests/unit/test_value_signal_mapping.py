"""Tests for value-signal driven edit planning (Phase 3)."""

from src.application.ports.ai_provider import (
    PacingIssue,
    ValueSignal,
    VideoAnalysisResult,
)
from src.domain.entities.edit_plan import SegmentType
from src.domain.services.value_signal_mapping import (
    derive_signal_cut_windows,
    derive_signal_protect_windows,
)
from src.domain.services.video_analysis_service import VideoAnalysisService
from src.domain.value_objects.timestamp import Timestamp
from src.interfaces.cli.pipeline_commands import (
    build_highlight_keep_segments,
    build_keep_segments,
)


def _signal(seconds: float, signal_type: str, confidence: float) -> ValueSignal:
    return ValueSignal(
        timestamp=Timestamp(int(seconds * 1000)),
        signal_type=signal_type,
        confidence=confidence,
    )


def _analysis(value_signals=None, pacing_issues=None) -> VideoAnalysisResult:
    return VideoAnalysisResult(
        key_moments=[],
        pacing_issues=pacing_issues or [],
        engagement_score=0.5,
        recommendations=[],
        value_signals=value_signals or [],
    )


class TestDeriveSignalCutWindows:
    def test_dead_time_produces_cut_window(self):
        cuts = derive_signal_cut_windows([_signal(30.0, "DEAD_TIME", 0.9)], 120.0)
        assert cuts == [(25.0, 35.0)]

    def test_payoff_overlapping_dead_time_stays_kept(self):
        cuts = derive_signal_cut_windows(
            [_signal(30.0, "DEAD_TIME", 0.9), _signal(33.0, "PAYOFF", 0.9)],
            120.0,
        )
        # PAYOFF window (28-38) removes that range from the DEAD_TIME cut (25-35)
        assert cuts == [(25.0, 28.0)]

    def test_low_confidence_signals_ignored(self):
        cuts = derive_signal_cut_windows([_signal(30.0, "DEAD_TIME", 0.3)], 120.0)
        assert cuts == []
        protects = derive_signal_protect_windows([_signal(30.0, "PAYOFF", 0.3)], 120.0)
        assert protects == []

    def test_repetition_is_cut_and_positive_types_protect(self):
        cuts = derive_signal_cut_windows(
            [
                _signal(60.0, "REPETITION", 0.8),
                _signal(60.0, "TENSION", 0.8),
                _signal(100.0, "REPETITION", 0.8),
            ],
            200.0,
        )
        assert cuts == [(95.0, 105.0)]


class TestVideoAnalysisServiceSignals:
    def test_dead_time_signal_gets_cut(self):
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            "vid-1",
            _analysis(value_signals=[_signal(30.0, "DEAD_TIME", 0.9)]),
            120.0,
        )
        cut_segments = [s for s in plan.segments if s.segment_type == SegmentType.CUT]
        assert len(cut_segments) == 1
        assert cut_segments[0].start.milliseconds == 25000
        assert cut_segments[0].end.milliseconds == 35000
        assert cut_segments[0].reason == "low_value_signal"

    def test_payoff_overrides_overlapping_dead_time(self):
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            "vid-1",
            _analysis(
                value_signals=[
                    _signal(30.0, "DEAD_TIME", 0.9),
                    _signal(30.0, "PAYOFF", 0.9),
                ]
            ),
            120.0,
        )
        assert all(s.segment_type != SegmentType.CUT for s in plan.segments)

    def test_empty_value_signals_matches_previous_behavior(self):
        pacing = [
            PacingIssue(
                start=Timestamp(10000),
                end=Timestamp(20000),
                issue_type="low_engagement",
                severity=0.8,
            )
        ]
        plan_without = VideoAnalysisService.create_edit_plan_from_analysis(
            "vid-1", _analysis(pacing_issues=pacing), 60.0
        )
        # Expected legacy shape: KEEP 0-10, CUT 10-20, KEEP 20-60
        shapes = [
            (s.start.milliseconds, s.end.milliseconds, s.segment_type)
            for s in plan_without.segments
        ]
        assert shapes == [
            (0, 10000, SegmentType.KEEP),
            (10000, 20000, SegmentType.CUT),
            (20000, 60000, SegmentType.KEEP),
        ]

    def test_low_confidence_signal_ignored_in_plan(self):
        plan = VideoAnalysisService.create_edit_plan_from_analysis(
            "vid-1",
            _analysis(value_signals=[_signal(30.0, "DEAD_TIME", 0.4)]),
            120.0,
        )
        assert len(plan.segments) == 1
        assert plan.segments[0].segment_type == SegmentType.KEEP


class TestPipelineBuildersSignals:
    def test_build_keep_segments_empty_signals_unchanged(self):
        pacing = [{"start": 10.0, "end": 20.0, "severity": 0.8}]
        assert build_keep_segments(pacing, 60.0) == build_keep_segments(
            pacing, 60.0, value_signals=[]
        )

    def test_build_keep_segments_dead_time_cut(self):
        keeps = build_keep_segments(
            [],
            120.0,
            value_signals=[
                {"seconds": 30.0, "type": "DEAD_TIME", "confidence": 0.9}
            ],
        )
        assert keeps == [(0.0, 25.0), (35.0, 120.0)]

    def test_build_keep_segments_payoff_protects_dead_time(self):
        keeps = build_keep_segments(
            [],
            120.0,
            value_signals=[
                {"seconds": 30.0, "type": "DEAD_TIME", "confidence": 0.9},
                {"seconds": 30.0, "type": "PAYOFF", "confidence": 0.9},
            ],
        )
        assert keeps == [(0.0, 120.0)]

    def test_build_keep_segments_low_confidence_ignored(self):
        keeps = build_keep_segments(
            [],
            120.0,
            value_signals=[
                {"seconds": 30.0, "type": "DEAD_TIME", "confidence": 0.2}
            ],
        )
        assert keeps == [(0.0, 120.0)]

    def test_build_highlight_keep_segments_empty_signals_unchanged(self):
        moments = [{"seconds": 300.0, "confidence": 0.9}]
        assert build_highlight_keep_segments(
            moments, 1200.0
        ) == build_highlight_keep_segments(moments, 1200.0, value_signals=[])

    def test_build_highlight_keep_segments_positive_signal_adds_window(self):
        keeps = build_highlight_keep_segments(
            [{"seconds": 100.0, "confidence": 0.9}],
            1200.0,
            value_signals=[
                {"seconds": 600.0, "type": "TENSION", "confidence": 0.9}
            ],
        )
        assert any(start <= 595.0 and end >= 605.0 for start, end in keeps)
