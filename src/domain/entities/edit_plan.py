from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from src.domain.value_objects.timestamp import Timestamp


class SegmentType(StrEnum):
    KEEP = "keep"
    CUT = "cut"
    HIGHLIGHT = "highlight"
    SHORT_CANDIDATE = "short_candidate"


class EditSegment:
    def __init__(
        self,
        start: Timestamp,
        end: Timestamp,
        segment_type: SegmentType,
        reason: str | None = None,
    ):
        if end <= start:
            raise ValueError("End timestamp must be after start timestamp")
        self.start = start
        self.end = end
        self.segment_type = segment_type
        self.reason = reason

    def duration(self) -> Timestamp:
        return Timestamp(self.end.milliseconds - self.start.milliseconds)

    def __eq__(self, other) -> bool:
        if isinstance(other, EditSegment):
            return (
                self.start == other.start
                and self.end == other.end
                and self.segment_type == other.segment_type
            )
        return False

    def __repr__(self) -> str:
        return (
            f"EditSegment({self.start} → {self.end}, "
            f"type={self.segment_type}, reason={self.reason!r})"
        )


class EditPlan:
    def __init__(
        self,
        video_id: UUID,
        segments: list[EditSegment],
        entity_id: UUID | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ):
        if not segments:
            raise ValueError("EditPlan must have at least one segment")

        # Auto-sort segments by start_time
        sorted_segments = sorted(segments, key=lambda s: s.start.milliseconds)
        self._validate_segments(sorted_segments)

        self.id = entity_id or uuid4()
        self.video_id = video_id
        self.segments = sorted_segments
        self.created_at = created_at or datetime.now(UTC)
        self.updated_at = updated_at or datetime.now(UTC)

    def _validate_segments(self, segments: list[EditSegment]) -> None:
        for i in range(len(segments) - 1):
            if segments[i].end > segments[i + 1].start:
                raise ValueError("Segments cannot overlap")

    def add_segment(self, segment: EditSegment) -> None:
        self.segments.append(segment)
        self.segments.sort(key=lambda s: s.start.milliseconds)
        self._validate_segments(self.segments)
        self.updated_at = datetime.now(UTC)

    def total_keep_duration(self) -> Timestamp:
        total_ms = sum(
            seg.duration().milliseconds
            for seg in self.segments
            if seg.segment_type == SegmentType.KEEP
        )
        return Timestamp(total_ms)

    def total_cut_duration(self) -> Timestamp:
        total_ms = sum(
            seg.duration().milliseconds
            for seg in self.segments
            if seg.segment_type == SegmentType.CUT
        )
        return Timestamp(total_ms)

    def short_candidates(self) -> list[EditSegment]:
        return [seg for seg in self.segments if seg.segment_type == SegmentType.SHORT_CANDIDATE]

    def highlights(self) -> list[EditSegment]:
        return [seg for seg in self.segments if seg.segment_type == SegmentType.HIGHLIGHT]

    def __eq__(self, other) -> bool:
        if isinstance(other, EditPlan):
            return self.id == other.id
        return False

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return f"EditPlan(id={self.id}, video_id={self.video_id}, segments={len(self.segments)})"
