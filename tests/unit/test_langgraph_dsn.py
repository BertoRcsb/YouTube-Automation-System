"""Test LangGraph DSN conversion from SQLAlchemy to psycopg3 format."""

import pytest

from src.infrastructure.persistence.langgraph_checkpointer import langgraph_dsn


class TestLangGraphDSNConversion:
    """Test DSN conversion from SQLAlchemy async format to psycopg3."""

    def test_convert_asyncpg_url_to_psycopg3(self):
        """Convert postgresql+asyncpg:// URL to postgresql:// with search_path."""
        input_url = "postgresql+asyncpg://user:pass@localhost:5432/testdb"
        result = langgraph_dsn(input_url)

        assert result.startswith("postgresql://")
        assert "user:pass@localhost:5432/testdb" in result
        assert "search_path=langgraph" in result

    def test_already_psycopg3_url_remains_unchanged_but_gains_search_path(self):
        """postgresql:// URL without search_path gains the search_path parameter."""
        input_url = "postgresql://user:pass@localhost:5432/testdb"
        result = langgraph_dsn(input_url)

        assert result.startswith("postgresql://")
        assert "user:pass@localhost:5432/testdb" in result
        assert "search_path=langgraph" in result

    def test_postgres_alias_converted_to_postgresql(self):
        """postgres:// alias is converted to postgresql://."""
        input_url = "postgres://user:pass@localhost:5432/testdb"
        result = langgraph_dsn(input_url)

        assert result.startswith("postgresql://")
        assert "search_path=langgraph" in result

    def test_postgres_asyncpg_alias_converted(self):
        """postgres+asyncpg:// is converted to postgresql://."""
        input_url = "postgres+asyncpg://user:pass@localhost:5432/testdb"
        result = langgraph_dsn(input_url)

        assert result.startswith("postgresql://")
        assert "search_path=langgraph" in result

    def test_url_with_special_chars_preserved(self):
        """Special characters in password are preserved."""
        input_url = "postgresql+asyncpg://user:p%40ss@localhost:5432/testdb"
        result = langgraph_dsn(input_url)

        assert "p%40ss" in result
        assert "search_path=langgraph" in result

    def test_url_without_credentials(self):
        """URL without user/pass is handled."""
        input_url = "postgresql+asyncpg://localhost:5432/testdb"
        result = langgraph_dsn(input_url)

        assert "localhost:5432/testdb" in result
        assert "search_path=langgraph" in result

    def test_invalid_scheme_raises_error(self):
        """Non-PostgreSQL scheme raises ValueError."""
        with pytest.raises(ValueError, match="Invalid database URL scheme"):
            langgraph_dsn("mysql+aiomysql://localhost/testdb")

    def test_invalid_url_scheme_mysql(self):
        """MySQL URL raises appropriate error."""
        with pytest.raises(ValueError, match="postgresql"):
            langgraph_dsn("mysql://user:pass@localhost/testdb")

    def test_none_database_url_uses_env_or_default(self, monkeypatch):
        """When database_url is None, uses environment variable or default."""
        # Test with no env var set (uses default)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        result = langgraph_dsn(None)
        assert "search_path=langgraph" in result
        assert "youtube_automation" in result  # from default

    def test_explicit_override_beats_env(self, monkeypatch):
        """Explicit database_url parameter overrides env var."""
        monkeypatch.setenv(
            "DATABASE_URL",
            "postgresql+asyncpg://old:old@old:5432/olddb",
        )
        result = langgraph_dsn("postgresql+asyncpg://new:new@new:5432/newdb")
        assert "new:new@new:5432/newdb" in result
        assert "old" not in result
