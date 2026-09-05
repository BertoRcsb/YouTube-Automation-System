import structlog

from src.application.ports.ai_provider import PacingIssue, VideoAnalysisResult
from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType
from src.domain.services.value_signal_mapping import derive_signal_cut_windows
from src.domain.value_objects.timestamp import Timestamp

logger = structlog.get_logger(__name__)


class VideoAnalysisService:
    """Generate edit plan from AI analysis."""

    @staticmethod
    def create_edit_plan_from_analysis(
        video_id,
        analysis: VideoAnalysisResult,
        video_duration_seconds: float,
    ) -> EditPlan:
        """
        Convert AI analysis into concrete edit plan.

        Strategy:
        - KEEP: All segments except pacing issues
        - CUT: Identified pacing issues
        - HIGHLIGHT: Key moments
        - SHORT_CANDIDATE: High-confidence moments suitable for shorts
        """
        segments = []

        # Start with full video as KEEP
        total_duration_ms = int(video_duration_seconds * 1000)

        # Sort pacing issues by start time
        pacing_issues = sorted(analysis.pacing_issues, key=lambda x: x.start.milliseconds)

        # Value signals: high-confidence negative signals (dead time, repetition)
        # propose extra cuts; positive signals protect overlapping windows.
        # Empty value_signals leaves pacing_issues untouched (regression guard).
        signal_cut_windows = derive_signal_cut_windows(
            getattr(analysis, "value_signals", []),
            video_duration_seconds,
        )
        if signal_cut_windows:
            for cut_start, cut_end in signal_cut_windows:
                pacing_issues.append(
                    PacingIssue(
                        start=Timestamp(int(cut_start * 1000)),
                        end=Timestamp(int(cut_end * 1000)),
                        issue_type="low_value_signal",
                        severity=1.0,
                    )
                )
            pacing_issues = VideoAnalysisService._merge_pacing_issues(pacing_issues)

        current_position = 0

        for issue in pacing_issues:
            # Add KEEP segment before issue
            if issue.start.milliseconds > current_position:
                keep_segment = EditSegment(
                    start=Timestamp(current_position),
                    end=issue.start,
                    segment_type=SegmentType.KEEP,
                )
                segments.append(keep_segment)

            # Add CUT segment for the issue
            cut_segment = EditSegment(
                start=issue.start,
                end=issue.end,
                segment_type=SegmentType.CUT,
                reason=issue.issue_type,
            )
            segments.append(cut_segment)

            current_position = issue.end.milliseconds

        # Add final KEEP segment if there's remaining video
        if current_position < total_duration_ms:
            final_segment = EditSegment(
                start=Timestamp(current_position),
                end=Timestamp(total_duration_ms),
                segment_type=SegmentType.KEEP,
            )
            segments.append(final_segment)

        # Mark key moments as HIGHLIGHT or SHORT_CANDIDATE by splicing them
        # into the KEEP/CUT timeline built above. A highlight window almost
        # always falls inside an existing KEEP span, so it must split that
        # span rather than be appended as an overlapping segment.
        for moment in analysis.key_moments:
            # Extend moment to 10 second window for editing
            window_size = 5000  # 5 seconds before and after

            start_ms = max(0, moment.timestamp.milliseconds - window_size)
            end_ms = min(
                total_duration_ms,
                moment.timestamp.milliseconds + window_size,
            )
            if end_ms <= start_ms:
                continue

            # Determine segment type based on moment type and confidence
            if moment.moment_type == "kill" and moment.confidence > 0.8:
                seg_type = SegmentType.HIGHLIGHT
            elif moment.moment_type in ("funny", "surprise") and moment.confidence > 0.7:
                seg_type = SegmentType.SHORT_CANDIDATE
            else:
                seg_type = SegmentType.HIGHLIGHT

            segments = VideoAnalysisService._insert_marker_segment(
                segments,
                marker_start=Timestamp(start_ms),
                marker_end=Timestamp(end_ms),
                marker_type=seg_type,
                reason=f"{moment.moment_type} (confidence: {moment.confidence:.0%})",
            )

        # Merge adjacent segments of the same type (e.g. two nearby highlights)
        segments = VideoAnalysisService._merge_segments(segments)

        if not segments:
            # Fallback: keep entire video if no analysis
            segments = [
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(total_duration_ms),
                    segment_type=SegmentType.KEEP,
                )
            ]

        return EditPlan(
            video_id=video_id,
            segments=segments,
        )

    @staticmethod
    def _merge_pacing_issues(pacing_issues: list[PacingIssue]) -> list[PacingIssue]:
        """Merge overlapping/touching cut ranges so the KEEP/CUT sweep stays valid."""
        merged: list[PacingIssue] = []
        for issue in sorted(pacing_issues, key=lambda x: x.start.milliseconds):
            if merged and issue.start.milliseconds <= merged[-1].end.milliseconds:
                previous = merged[-1]
                merged[-1] = PacingIssue(
                    start=previous.start,
                    end=Timestamp(
                        max(previous.end.milliseconds, issue.end.milliseconds)
                    ),
                    issue_type=previous.issue_type,
                    severity=max(previous.severity, issue.severity),
                )
            else:
                merged.append(issue)
        return merged

    @staticmethod
    def _insert_marker_segment(
        segments: list[EditSegment],
        marker_start: Timestamp,
        marker_end: Timestamp,
        marker_type: SegmentType,
        reason: str,
    ) -> list[EditSegment]:
        """Insert a marker (HIGHLIGHT/SHORT_CANDIDATE) into timeline by splitting overlapping segments."""
        result = []
        for seg in segments:
            if marker_end <= seg.start or marker_start >= seg.end:
                result.append(seg)
                continue

            if marker_start > seg.start:
                result.append(
                    EditSegment(
                        start=seg.start,
                        end=marker_start,
                        segment_type=seg.segment_type,
                        reason=seg.reason,
                    )
                )

            result.append(
                EditSegment(
                    start=marker_start,
                    end=marker_end,
                    segment_type=marker_type,
                    reason=reason,
                )
            )

            if marker_end < seg.end:
                result.append(
                    EditSegment(
                        start=marker_end,
                        end=seg.end,
                        segment_type=seg.segment_type,
                        reason=seg.reason,
                    )
                )

        return result

    @staticmethod
    def _merge_segments(segments: list[EditSegment]) -> list[EditSegment]:
        """Merge overlapping segments of the same type."""
        if not segments:
            return segments

        merged = []
        current = segments[0]

        for segment in segments[1:]:
            # Check if segments overlap or touch
            if (
                segment.start.milliseconds <= current.end.milliseconds
                and segment.segment_type == current.segment_type
            ):
                # Merge: extend current segment
                current = EditSegment(
                    start=current.start,
                    end=Timestamp(
                        max(
                            current.end.milliseconds,
                            segment.end.milliseconds,
                        )
                    ),
                    segment_type=current.segment_type,
                    reason=current.reason,
                )
            else:
                # No overlap: add current to result and start new
                merged.append(current)
                current = segment

        merged.append(current)
        return merged

    @staticmethod
    def get_cut_duration(edit_plan: EditPlan) -> float:
        """Calculate total duration to be cut (in seconds)."""
        total_ms = sum(
            seg.duration().milliseconds
            for seg in edit_plan.segments
            if seg.segment_type == SegmentType.CUT
        )
        return total_ms / 1000.0

    @staticmethod
    def get_keep_duration(edit_plan: EditPlan) -> float:
        """Calculate total duration to be kept (in seconds)."""
        total_ms = sum(
            seg.duration().milliseconds
            for seg in edit_plan.segments
            if seg.segment_type == SegmentType.KEEP
        )
        return total_ms / 1000.0
