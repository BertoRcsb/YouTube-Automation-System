"""Exercise the actual libpq parser without opening a database connection."""

import os
import subprocess
import sys

import pytest
from psycopg.conninfo import conninfo_to_dict

from src.infrastructure.persistence.langgraph_checkpointer import langgraph_dsn


@pytest.mark.parametrize(
    "scheme", ["postgresql", "postgresql+asyncpg", "postgres", "postgres+asyncpg"]
)
def test_convert_postgresql_schemes(scheme):
    dsn = langgraph_dsn(f"{scheme}://user:p%40ss@localhost:5432/testdb")
    params = conninfo_to_dict(dsn)
    assert dsn.startswith("postgresql://")
    assert params["user"] == "user"
    assert params["password"] == "p@ss"
    assert params["host"] == "localhost"
    assert params["port"] == "5432"
    assert params["dbname"] == "testdb"
    assert params["options"] == "-csearch_path=langgraph"


def test_url_without_credentials():
    params = conninfo_to_dict(langgraph_dsn("postgresql+asyncpg://localhost:5432/testdb"))
    assert params["dbname"] == "testdb"
    assert params["options"] == "-csearch_path=langgraph"


def test_preserves_transport_and_options():
    params = conninfo_to_dict(
        langgraph_dsn(
            "postgresql://localhost/testdb?sslmode=require&options=-cstatement_timeout%3D5000"
        )
    )
    assert params["sslmode"] == "require"
    assert params["options"] == "-cstatement_timeout=5000 -csearch_path=langgraph"


@pytest.mark.parametrize("scheme", ["mysql", "mysql+aiomysql"])
def test_invalid_scheme_raises_error(scheme):
    with pytest.raises(ValueError, match="Invalid database URL scheme"):
        langgraph_dsn(f"{scheme}://localhost/testdb")


def test_duplicate_options_rejected():
    with pytest.raises(ValueError, match="Duplicate PostgreSQL options"):
        langgraph_dsn("postgresql://localhost/testdb?options=-cfoo%3D1&options=-cfoo%3D2")


def test_none_database_url_uses_default_in_isolated_process():
    env = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from psycopg.conninfo import conninfo_to_dict;"
            "from src.infrastructure.persistence.langgraph_checkpointer import langgraph_dsn;"
            "d=conninfo_to_dict(langgraph_dsn());"
            "assert d['dbname']=='youtube_automation';"
            "assert d['options']=='-csearch_path=langgraph'",
        ],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_explicit_override_beats_env_in_isolated_process():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from psycopg.conninfo import conninfo_to_dict;"
            "from src.infrastructure.persistence.langgraph_checkpointer import langgraph_dsn;"
            "d=conninfo_to_dict(langgraph_dsn('postgresql://new:new@new:5432/newdb'));"
            "assert d['dbname']=='newdb';"
            "assert d['host']=='new'",
        ],
        env={**os.environ, "DATABASE_URL": "postgresql://old:old@old:5432/olddb"},
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
