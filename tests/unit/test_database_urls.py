"""Pure URL parsing tests: no network, mocks, or destructive operations."""

import pytest
from sqlalchemy.engine import make_url

from tests.database_urls import (
    DATABASE_NAMES,
    default_test_database_url,
    validate_test_database_url,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("variable", tuple(DATABASE_NAMES))
@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_allows_only_the_fixture_specific_local_database(variable, host):
    name = DATABASE_NAMES[variable]
    value = f"postgresql+asyncpg://youtube:youtube@{host}:5432/{name}"
    assert validate_test_database_url(value, variable) == value


@pytest.mark.parametrize("variable", tuple(DATABASE_NAMES))
def test_default_is_unique_to_the_fixture(variable):
    default = default_test_database_url(variable)
    assert validate_test_database_url(default, variable) == default
    assert make_url(default).database == DATABASE_NAMES[variable]
    assert len(set(DATABASE_NAMES.values())) == len(DATABASE_NAMES)


@pytest.mark.parametrize(
    "value",
    [
        "postgresql+asyncpg://youtube:youtube@db.example:5432/youtube_automation_test",
        "postgresql+asyncpg://youtube:youtube@127.0.0.1:5432/youtube_automation",
        "postgresql+asyncpg://youtube:youtube@127.0.0.1:5432/other_test",
        "postgresql+asyncpg://youtube:youtube@127.0.0.1:5432/youtube_automation_migrations_test",
        "postgresql+asyncpg://youtube:youtube@127.0.0.1:5432/youtube_automation_upgrade_test",
        "postgresql+asyncpg:///youtube_automation_test",
        "sqlite+aiosqlite:///youtube_automation_test",
        "postgresql+asyncpg://127.0.0.1/youtube_automation_test?host=db.example",
        "postgresql+asyncpg://127.0.0.1/youtube_automation_test?database=youtube_automation",
        "postgresql+asyncpg://127.0.0.1/youtube_automation_test?host=%2Fvar%2Frun",
        "not-a-database-url",
    ],
)
def test_rejects_unsafe_or_cross_fixture_urls_before_connection(value):
    with pytest.raises(RuntimeError, match="DATABASE_TEST_URL must use"):
        validate_test_database_url(value, "DATABASE_TEST_URL")


@pytest.mark.parametrize("variable", ("DATABASE_TEST_MIGRATIONS_URL", "DATABASE_TEST_UPGRADE_URL"))
def test_migration_fixtures_cannot_use_runtime_database(variable):
    with pytest.raises(RuntimeError, match=f"{variable} must use"):
        validate_test_database_url(default_test_database_url("DATABASE_TEST_URL"), variable)
