import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.engine import make_url

os.environ["SECRET_PROVIDER"] = "keyring"
os.environ.setdefault("DATABASE_TEST_URL_EXPLICIT", str(bool(os.getenv("DATABASE_TEST_URL"))))
# Use test database for integration tests
os.environ["DATABASE_TEST_URL"] = os.getenv(
    "DATABASE_TEST_URL",
    "postgresql+asyncpg://youtube:youtube@127.0.0.1:5432/youtube_automation_test",
)


def _test_database_url() -> str:
    """Return only an explicitly test-named database URL for destructive fixtures."""
    db_url = os.environ["DATABASE_TEST_URL"]
    database = make_url(db_url).database
    if not database or not database.endswith(("_test", "_test_db")):
        raise RuntimeError(
            "DATABASE_TEST_URL must point to a database whose name ends in '_test' or '_test_db'"
        )
    return db_url
# Configure Dramatiq with AsyncIO middleware for async actor tests
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
# Tests run against the reference channel profile, never the local config/channel.yaml.
os.environ["CHANNEL_PROFILE"] = str(
    Path(__file__).resolve().parents[1] / "config" / "channels" / "berto-rcsb-plays.yaml"
)
# Tests never spawn the real Codex CLI (it would generate images on the owner's ChatGPT
# quota). Provider tests pass `binary=` explicitly or patch `is_available`/`subprocess`.
os.environ["CODEX_CLI_BIN"] = "codex-disabled-in-tests"
os.environ["CLAUDE_CLI_BIN"] = "claude-disabled-in-tests"


@pytest.fixture(scope="session", autouse=True)
def _session_storage_path(tmp_path_factory):
    """Point STORAGE_PATH at a temporary folder so no test falls back to the real ./storage."""
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setenv("STORAGE_PATH", str(tmp_path_factory.mktemp("storage")))
        yield


@pytest.fixture(autouse=True)
def _test_storage_path(request, monkeypatch):
    """Give a test that owns a tmp_path its storage root inside it.

    Keeps those tests isolated from each other and lands where the cwd-relative
    default ("./storage") did for tests that call monkeypatch.chdir(tmp_path).
    """
    if "tmp_path" in request.fixturenames:
        monkeypatch.setenv("STORAGE_PATH", str(request.getfixturevalue("tmp_path") / "storage"))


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

    # Initialize Dramatiq broker with AsyncIO middleware for test session.
    # Default to a hermetic in-memory StubBroker so the standard (unit) suite
    # never requires a real Redis server. A real RedisBroker is only wired up
    # when a test explicitly needs one (opt-in via USE_REAL_REDIS_BROKER=1),
    # which integration/e2e tests should set themselves.
    import dramatiq
    from dramatiq.middleware import AsyncIO

    if os.getenv("USE_REAL_REDIS_BROKER") == "1":
        from dramatiq.brokers.redis import RedisBroker

        broker = RedisBroker(url=os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    else:
        from dramatiq.brokers.stub import StubBroker

        broker = StubBroker()
    broker.add_middleware(AsyncIO())
    dramatiq.set_broker(broker)


@pytest.fixture
async def db_engine():
    """Create test database engine with real PostgreSQL."""
    from sqlalchemy.ext.asyncio import create_async_engine

    from src.infrastructure.persistence.models import Base

    db_url = _test_database_url()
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


@pytest.fixture(autouse=True)
def _improvement_offline(monkeypatch, tmp_path_factory):
    """The daily routine never reaches Analytics, public search or ytimg from the suite,
    and never writes the real config/knowledge/learned_patterns.yaml."""
    from src.interfaces.cli import improvement_commands

    async def no_network(*_args, **_kwargs):
        raise RuntimeError("rede desligada nos testes")

    def no_fetch(_url):
        raise RuntimeError("rede desligada nos testes")

    def no_vidiq_client(*_args, **_kwargs):
        raise RuntimeError("vidIQ desligado nos testes")

    monkeypatch.setattr(improvement_commands, "METRICS_SOURCE_FACTORY", no_network)
    monkeypatch.setattr(improvement_commands, "RESEARCH_COLLECTOR", no_network)
    monkeypatch.setattr(improvement_commands, "CHANNEL_SERVICE_FACTORY", no_network)
    monkeypatch.setattr(improvement_commands, "REPORTING_CLIENT_FACTORY", no_network)
    monkeypatch.setattr(improvement_commands, "AI_DIAGNOSE_REGISTRY_FACTORY", no_network)
    monkeypatch.setattr(improvement_commands, "VIDIQ_CLIENT_FACTORY", no_vidiq_client)
    monkeypatch.setattr(improvement_commands, "VIDIQ_STUDY_CLIENT_FACTORY", no_vidiq_client)
    monkeypatch.setattr(improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", no_network)
    monkeypatch.setattr(improvement_commands, "THUMB_FETCHER", no_fetch)
    monkeypatch.setattr(
        improvement_commands,
        "PATTERNS_PATH",
        tmp_path_factory.mktemp("patterns") / "learned_patterns.yaml",
    )
