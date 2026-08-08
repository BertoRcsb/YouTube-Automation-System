from uuid import uuid4

import pytest

from src.domain.entities.channel import Channel
from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType
from src.domain.entities.publication import Publication
from src.domain.entities.video import Video
from src.domain.enums.video_status import VideoStatus
from src.domain.value_objects.timestamp import Timestamp
from src.domain.value_objects.title import Title


class TestChannel:
    def test_create_channel(self):
        channel = Channel(
            youtube_channel_id="UCxxx",
            name="Test Channel",
            description="Test",
        )
        assert channel.youtube_channel_id == "UCxxx"
        assert channel.name == "Test Channel"

    def test_channel_update_name(self):
        channel = Channel(
            youtube_channel_id="UCxxx",
            name="Original",
        )
        channel.update_name("Updated")
        assert channel.name == "Updated"


class TestVideo:
    def test_create_video(self):
        channel_id = uuid4()
        video = Video(
            channel_id=channel_id,
            youtube_video_id="dQw4w9WgXcQ",
            title=Title("Test Video"),
            game="arma-reforger",
        )
        assert video.status == VideoStatus.IMPORTED

    def test_video_status_transitions(self):
        channel_id = uuid4()
        video = Video(
            channel_id=channel_id,
            youtube_video_id="dQw4w9WgXcQ",
            title=Title("Test Video"),
        )

        assert video.status == VideoStatus.IMPORTED

        video.mark_as_analyzing()
        assert video.status == VideoStatus.ANALYZING

        video.mark_as_analyzed()
        assert video.status == VideoStatus.ANALYZED

        video.mark_as_ready()
        assert video.status == VideoStatus.READY


class TestEditPlan:
    def test_create_edit_plan(self):
        video_id = uuid4()
        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(5000),
                segment_type=SegmentType.KEEP,
            ),
        ]
        plan = EditPlan(video_id=video_id, segments=segments)
        assert plan.video_id == video_id
        assert len(plan.segments) == 1

    def test_edit_plan_overlapping_segments_fail(self):
        video_id = uuid4()
        segments = [
            EditSegment(
                start=Timestamp(0),
                end=Timestamp(5000),
                segment_type=SegmentType.KEEP,
            ),
            EditSegment(
                start=Timestamp(3000),
                end=Timestamp(8000),
                segment_type=SegmentType.CUT,
            ),
        ]
        with pytest.raises(ValueError):
            EditPlan(video_id=video_id, segments=segments)


class TestPublication:
    def test_create_publication(self):
        video_id = uuid4()
        pub = Publication(video_id=video_id)
        assert pub.status.value == "draft"

    def test_publication_workflow(self):
        video_id = uuid4()
        pub = Publication(video_id=video_id)

        pub.mark_analyzed()
        assert pub.status.value == "analyzed"

        pub.mark_ready_for_review()
        assert pub.status.value == "ready_for_review"

        pub.approve()
        assert pub.status.value == "approved"

        assert pub.can_publish() is True
