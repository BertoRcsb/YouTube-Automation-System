"""Fail-closed URL contract for destructive PostgreSQL test fixtures."""

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

DATABASE_NAMES = {
    "DATABASE_TEST_URL": "youtube_automation_test",
    "DATABASE_TEST_MIGRATIONS_URL": "youtube_automation_migrations_test",
    "DATABASE_TEST_UPGRADE_URL": "youtube_automation_upgrade_test",
}


def default_test_database_url(variable: str) -> str:
    """Return the disposable local target for the requested fixture."""
    return f"postgresql+asyncpg://youtube:youtube@127.0.0.1:5432/{DATABASE_NAMES[variable]}"


def validate_test_database_url(value: str, variable: str) -> str:
    """Allow only explicit local asyncpg URLs for that fixture's dedicated database."""
    expected_name = DATABASE_NAMES[variable]
    error = (
        f"{variable} must use PostgreSQL+asyncpg on loopback "
        f"(localhost, 127.0.0.1, or ::1), database {expected_name}, and no query options"
    )
    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise RuntimeError(error) from None
    if (
        url.drivername != "postgresql+asyncpg"
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or url.database != expected_name
        # Query options could override the connection host or database.
        or url.query
    ):
        raise RuntimeError(error)
    return value
