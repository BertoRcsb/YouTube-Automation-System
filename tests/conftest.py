import os
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ["SECRET_PROVIDER"] = "keyring"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"


@pytest.fixture
def mock_secret_provider():
    """Mock secret provider for tests."""
    provider = AsyncMock()
    provider.get = AsyncMock(return_value="test-secret")
    provider.set = AsyncMock()
    provider.exists = AsyncMock(return_value=True)
    return provider


@pytest.fixture
def mock_youtube_client():
    """Mock YouTube client for tests."""
    client = MagicMock()
    client.get_authenticated_channel = AsyncMock(
        return_value={
            "youtube_channel_id": "UC_test",
            "name": "Test Channel",
            "description": "Test Description",
        }
    )
    client.list_videos = AsyncMock(return_value=[])
    client.get_video_duration = AsyncMock(return_value=3600.0)
    return client
