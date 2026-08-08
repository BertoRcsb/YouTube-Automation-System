import pytest
from uuid import uuid4

from src.domain.entities.analytics import Analytics


class TestAnalytics:
    def test_create_analytics(self):
        """Test analytics creation."""
        video_id = uuid4()
        analytics = Analytics(
            video_id=video_id,
            views=1000,
            likes=100,
            comments=50,
        )

        assert analytics.video_id == video_id
        assert analytics.views == 1000
        assert analytics.likes == 100

    def test_engagement_rate(self):
        """Test engagement rate calculation."""
        video_id = uuid4()
        analytics = Analytics(
            video_id=video_id,
            views=1000,
            likes=100,
            comments=50,
        )

        rate = analytics.engagement_rate()
        assert rate == 15.0  # (100 + 50) / 1000 * 100

    def test_engagement_rate_no_views(self):
        """Test engagement rate with no views."""
        video_id = uuid4()
        analytics = Analytics(video_id=video_id)

        rate = analytics.engagement_rate()
        assert rate == 0.0
