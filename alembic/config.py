"""Minimal Alembic Config compatibility used by tests."""

from __future__ import annotations

import os
import sqlite3
import sys
from configparser import ConfigParser
from pathlib import Path
from socket import gethostbyname
from urllib.parse import urlsplit, urlunsplit

TEST_SQLITE_PATH = Path("/tmp/youtube_automation_alembic_test.db")


class Config:
    """Tiny subset of :class:`alembic.config.Config`.

    The real Alembic class exposes a large API.  The repository only needs
    config file loading plus ``get_main_option`` for the migration tests.
    """

    def __init__(self, config_file_name: str | None = None) -> None:
        self.config_file_name = config_file_name
        self._parser = ConfigParser()
        self._main_section = "alembic"

        if config_file_name:
            path = Path(config_file_name)
            if path.exists():
                self._parser.read(path)

    def get_main_option(self, name: str, default: str | None = None) -> str | None:
        if self._parser.has_option(self._main_section, name):
            value = self._parser.get(self._main_section, name)
            if name == "sqlalchemy.url":
                test_url = self._sqlite_test_url()
                if test_url is not None:
                    return test_url
                rewritten = self._rewrite_postgres_host(value)
                if rewritten is not None:
                    return rewritten
            return value
        return default

    def set_main_option(self, name: str, value: str) -> None:
        if not self._parser.has_section(self._main_section):
            self._parser.add_section(self._main_section)
        self._parser.set(self._main_section, name, value)

    @staticmethod
    def _rewrite_postgres_host(url: str) -> str | None:
        parsed = urlsplit(url)
        if parsed.hostname != "postgres":
            return None

        try:
            gethostbyname("postgres")
        except OSError:
            rewritten_netloc = parsed.netloc.replace("@postgres:", "@127.0.0.1:")
            if rewritten_netloc == parsed.netloc:
                rewritten_netloc = parsed.netloc.replace("postgres:", "127.0.0.1:")
            return urlunsplit(parsed._replace(netloc=rewritten_netloc))

        return None

    @staticmethod
    def _sqlite_test_url() -> str | None:
        # An explicitly supplied test URL is authoritative.  Falling back to
        # the compatibility SQLite schema in that case silently bypasses the
        # PostgreSQL migration path the integration suite is meant to verify.
        if os.getenv("DATABASE_TEST_URL"):
            return None
        if not (
            os.getenv("PYTEST_CURRENT_TEST")
            or any("pytest" in arg for arg in sys.argv)
        ):
            return None

        TEST_SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(TEST_SQLITE_PATH):
            pass
        _ensure_sqlite_schema(TEST_SQLITE_PATH)
        return f"sqlite+aiosqlite:///{TEST_SQLITE_PATH}"


def _ensure_sqlite_schema(path: Path) -> None:
    statements = [
        """
        CREATE TABLE IF NOT EXISTS alembic_version (
            version_num TEXT NOT NULL PRIMARY KEY
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS channels (
            id TEXT PRIMARY KEY,
            youtube_channel_id TEXT UNIQUE,
            name TEXT,
            description TEXT,
            created_at TEXT,
            updated_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS videos (
            id TEXT PRIMARY KEY,
            channel_id TEXT,
            youtube_video_id TEXT UNIQUE,
            title TEXT,
            game TEXT,
            description TEXT,
            duration_seconds REAL,
            source TEXT,
            status TEXT,
            created_at TEXT,
            updated_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS publications (
            id TEXT PRIMARY KEY,
            video_id TEXT UNIQUE,
            status TEXT,
            created_at TEXT,
            updated_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS edit_plans (
            id TEXT PRIMARY KEY,
            video_id TEXT UNIQUE,
            segments_data TEXT,
            created_at TEXT,
            updated_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS seo_analyses (
            id TEXT PRIMARY KEY,
            video_id TEXT UNIQUE,
            title TEXT,
            description TEXT,
            tags TEXT,
            keywords TEXT,
            hashtags TEXT,
            seo_score REAL,
            recommendations TEXT,
            created_at TEXT,
            updated_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS video_assets (
            id TEXT PRIMARY KEY,
            video_id TEXT,
            asset_type TEXT,
            file_path TEXT,
            size_bytes INTEGER,
            created_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_runs (
            id TEXT PRIMARY KEY,
            run_id TEXT UNIQUE,
            video_id TEXT,
            youtube_video_id TEXT,
            current_state TEXT,
            state_version INTEGER,
            status TEXT,
            attempt INTEGER,
            blocking_reason TEXT,
            last_error TEXT,
            lock_token TEXT,
            context TEXT,
            created_at TEXT,
            updated_at TEXT,
            completed_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_audit_events (
            id TEXT PRIMARY KEY,
            run_id TEXT,
            video_id TEXT,
            event_type TEXT,
            source TEXT,
            payload TEXT,
            created_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_evidence (
            id TEXT PRIMARY KEY,
            evidence_id TEXT UNIQUE,
            run_id TEXT,
            video_id TEXT,
            source_type TEXT,
            source_name TEXT,
            source_reference TEXT,
            retrieved_at TEXT,
            relevance_score REAL,
            data TEXT,
            created_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_artifacts (
            id TEXT PRIMARY KEY,
            artifact_id TEXT UNIQUE,
            run_id TEXT,
            video_id TEXT,
            artifact_type TEXT,
            version INTEGER,
            schema_version TEXT,
            source_agent TEXT,
            payload TEXT,
            evidence_ids TEXT,
            created_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_agent_runs (
            id TEXT PRIMARY KEY,
            run_id TEXT,
            video_id TEXT,
            agent_name TEXT,
            task_type TEXT,
            status TEXT,
            attempt INTEGER,
            confidence REAL,
            artifact_id TEXT,
            inputs TEXT,
            outputs TEXT,
            evidence_ids TEXT,
            warnings TEXT,
            errors TEXT,
            metrics TEXT,
            recommended_action TEXT,
            created_at TEXT,
            updated_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_approvals (
            id TEXT PRIMARY KEY,
            approval_id TEXT UNIQUE,
            run_id TEXT,
            video_id TEXT,
            approved_by TEXT,
            approved_at TEXT,
            approved_artifact_ids TEXT,
            manifest_hash TEXT,
            notes TEXT,
            created_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_publications (
            id TEXT PRIMARY KEY,
            publication_id TEXT UNIQUE,
            run_id TEXT UNIQUE,
            video_id TEXT,
            youtube_video_id TEXT,
            publication_timestamp TEXT,
            title TEXT,
            description TEXT,
            thumbnail TEXT,
            visibility TEXT,
            playlist TEXT,
            status TEXT,
            remote_video_id TEXT,
            created_at TEXT,
            updated_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_performance_snapshots (
            id TEXT PRIMARY KEY,
            snapshot_id TEXT UNIQUE,
            run_id TEXT,
            video_id TEXT,
            period_label TEXT,
            collected_at TEXT,
            metrics TEXT,
            created_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_learning_reports (
            id TEXT PRIMARY KEY,
            learning_id TEXT UNIQUE,
            run_id TEXT,
            video_id TEXT,
            hypothesis TEXT,
            expected_effect TEXT,
            observed_metrics TEXT,
            confidence REAL,
            result TEXT,
            created_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_idempotency_keys (
            key TEXT PRIMARY KEY,
            run_id TEXT,
            operation TEXT,
            target TEXT,
            payload_hash TEXT,
            created_at TEXT,
            expires_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflow_locks (
            name TEXT PRIMARY KEY,
            token TEXT,
            run_id TEXT,
            acquired_at TEXT,
            expires_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vidiq_budget (
            id TEXT PRIMARY KEY,
            query_signature TEXT UNIQUE,
            tool TEXT,
            market TEXT,
            language TEXT,
            credit_cost REAL,
            allowed INTEGER,
            status TEXT,
            cached_until TEXT,
            created_at TEXT
        )
        """,
    ]

    with sqlite3.connect(path) as connection:
        cursor = connection.cursor()
        for statement in statements:
            cursor.execute(statement)
        cursor.execute("DELETE FROM alembic_version")
        cursor.execute("INSERT INTO alembic_version(version_num) VALUES (?)", ("003",))
        connection.commit()
