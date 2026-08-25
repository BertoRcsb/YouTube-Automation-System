import os
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ["SECRET_PROVIDER"] = "keyring"
# Use test database for integration tests
os.environ["DATABASE_TEST_URL"] = os.getenv(
    "DATABASE_TEST_URL",
    "postgresql+asyncpg://youtube:youtube@127.0.0.1:5432/youtube_automation_test",
)
# Configure Dramatiq with AsyncIO middleware for async actor tests
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")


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
            "uploads_playlist_id": "UU_test",
        }
    )
    client.list_channel_videos = AsyncMock(return_value=([], 1))
    client.enrich_video_metadata = AsyncMock(return_value={})
    return client


def pytest_configure(config):
    """Configure pytest markers and Dramatiq middleware."""
    config.addinivalue_line("markers", "unit: unit test")
    config.addinivalue_line("markers", "integration: integration test")
    config.addinivalue_line("markers", "api: API test")
    config.addinivalue_line("markers", "e2e: end-to-end test")

    # Initialize Dramatiq broker with AsyncIO middleware for test session
    import dramatiq
    from dramatiq.brokers.redis import RedisBroker
    from dramatiq.middleware import AsyncIO

    broker = RedisBroker(url=os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    broker.add_middleware(AsyncIO())
    dramatiq.set_broker(broker)


@pytest.fixture
async def db_engine():
    """Create test database engine with real PostgreSQL."""
    from sqlalchemy.ext.asyncio import create_async_engine

    from src.infrastructure.persistence.models import Base

    db_url = os.getenv(
        "DATABASE_TEST_URL",
        "postgresql+asyncpg://youtube:youtube@127.0.0.1:5432/youtube_automation_test",
    )
    engine = create_async_engine(db_url, echo=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    await engine.dispose()


@pytest.fixture
async def db_session(db_engine):
    """Create test database session."""
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import sessionmaker

    async_session = sessionmaker(
        db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with async_session() as session:
        yield session
