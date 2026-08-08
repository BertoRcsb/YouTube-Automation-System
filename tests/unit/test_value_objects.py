from uuid import UUID

import pytest

from src.domain.value_objects.seo_score import SeoScore
from src.domain.value_objects.tags import Tags
from src.domain.value_objects.timestamp import Timestamp
from src.domain.value_objects.title import Title
from src.domain.value_objects.video_id import VideoId


class TestVideoId:
    def test_video_id_from_uuid(self):
        uuid = UUID("12345678-1234-5678-1234-567812345678")
        vid = VideoId(uuid)
        assert vid.value == uuid

    def test_video_id_from_string(self):
        uuid_str = "12345678-1234-5678-1234-567812345678"
        vid = VideoId(uuid_str)
        assert str(vid) == uuid_str


class TestTimestamp:
    def test_timestamp_creation(self):
        ts = Timestamp(5000)
        assert ts.milliseconds == 5000
        assert ts.seconds == 5.0

    def test_timestamp_to_mmssff(self):
        ts = Timestamp(65500)
        result = ts.to_mmssff()
        assert result.startswith("01:05:")


class TestTitle:
    def test_valid_title(self):
        title = Title("Valid Title")
        assert title.value == "Valid Title"

    def test_title_too_short(self):
        with pytest.raises(ValueError):
            Title("Hi")

    def test_title_too_long(self):
        with pytest.raises(ValueError):
            Title("x" * 101)


class TestTags:
    def test_valid_tags(self):
        tags = Tags(["python", "code", "tutorial"])
        assert len(tags) == 3

    def test_tags_deduplication(self):
        tags = Tags(["python", "python", "code"])
        assert len(tags) == 2

    def test_tags_too_many(self):
        with pytest.raises(ValueError):
            Tags([f"tag{i}" for i in range(35)])


class TestSeoScore:
    def test_valid_score(self):
        score = SeoScore(75.5)
        assert score.value == 75.5
        assert score.percentage == "75.5%"

    def test_score_out_of_range(self):
        with pytest.raises(ValueError):
            SeoScore(150.0)

    def test_score_comparison(self):
        score1 = SeoScore(50.0)
        score2 = SeoScore(75.0)
        assert score1 < score2
