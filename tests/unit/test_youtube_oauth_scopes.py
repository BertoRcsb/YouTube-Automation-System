"""Tests for YouTube OAuth scope configuration.

Verifies that scopes are correctly built based on environment variables:
- Default mode (no vars) should be read-only only
- Analytics flag adds analytics scope to read-only
- Write mode adds both legacy and force-ssl write scopes
- Combined mode includes all four scopes
"""

import os

import pytest

from src.infrastructure.youtube.youtube_oauth import (
    ANALYTICS_SCOPE,
    LEGACY_WRITE_SCOPE,
    READONLY_SCOPE,
    WRITE_SCOPE,
    get_scopes,
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Clean YouTube OAuth environment variables before each test."""
    monkeypatch.delenv("YOUTUBE_OAUTH_MODE", raising=False)
    monkeypatch.delenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS", raising=False)


def test_default_mode_readonly_only(monkeypatch):
    """Without env vars, get_scopes() returns only READONLY_SCOPE."""
    monkeypatch.delenv("YOUTUBE_OAUTH_MODE", raising=False)
    monkeypatch.delenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS", raising=False)

    scopes = get_scopes()

    assert scopes == [READONLY_SCOPE]
    assert LEGACY_WRITE_SCOPE not in scopes
    assert WRITE_SCOPE not in scopes
    assert ANALYTICS_SCOPE not in scopes


def test_analytics_flag_adds_analytics_scope(monkeypatch):
    """With YOUTUBE_OAUTH_INCLUDE_ANALYTICS=1, adds ANALYTICS_SCOPE but no write scopes."""
    monkeypatch.setenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS", "1")
    monkeypatch.delenv("YOUTUBE_OAUTH_MODE", raising=False)

    scopes = get_scopes()

    assert READONLY_SCOPE in scopes
    assert ANALYTICS_SCOPE in scopes
    assert LEGACY_WRITE_SCOPE not in scopes
    assert WRITE_SCOPE not in scopes
    assert len(scopes) == 2


def test_write_mode_includes_both_write_scopes(monkeypatch):
    """With YOUTUBE_OAUTH_MODE=write, includes READONLY_SCOPE, LEGACY_WRITE_SCOPE, and WRITE_SCOPE."""
    monkeypatch.setenv("YOUTUBE_OAUTH_MODE", "write")
    monkeypatch.delenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS", raising=False)

    scopes = get_scopes()

    assert READONLY_SCOPE in scopes
    assert LEGACY_WRITE_SCOPE in scopes
    assert WRITE_SCOPE in scopes
    assert ANALYTICS_SCOPE not in scopes
    assert len(scopes) == 3


def test_write_mode_with_analytics(monkeypatch):
    """With both YOUTUBE_OAUTH_MODE=write and YOUTUBE_OAUTH_INCLUDE_ANALYTICS=1, all four scopes present."""
    monkeypatch.setenv("YOUTUBE_OAUTH_MODE", "write")
    monkeypatch.setenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS", "1")

    scopes = get_scopes()

    assert READONLY_SCOPE in scopes
    assert LEGACY_WRITE_SCOPE in scopes
    assert WRITE_SCOPE in scopes
    assert ANALYTICS_SCOPE in scopes
    assert len(scopes) == 4


def test_analytics_flag_ignored_without_write_mode(monkeypatch):
    """Analytics flag is independent and works in non-write mode."""
    monkeypatch.setenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS", "1")

    scopes = get_scopes()

    assert READONLY_SCOPE in scopes
    assert ANALYTICS_SCOPE in scopes
    assert LEGACY_WRITE_SCOPE not in scopes
    assert WRITE_SCOPE not in scopes


def test_write_mode_case_sensitive(monkeypatch):
    """YOUTUBE_OAUTH_MODE must be exactly 'write' (lowercase)."""
    monkeypatch.setenv("YOUTUBE_OAUTH_MODE", "Write")

    scopes = get_scopes()

    # Should not recognize "Write" (uppercase), so no write scopes
    assert scopes == [READONLY_SCOPE]
    assert LEGACY_WRITE_SCOPE not in scopes
    assert WRITE_SCOPE not in scopes


def test_analytics_flag_case_sensitive(monkeypatch):
    """YOUTUBE_OAUTH_INCLUDE_ANALYTICS must be exactly '1'."""
    monkeypatch.setenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS", "true")

    scopes = get_scopes()

    # Should not recognize "true", only "1"
    assert scopes == [READONLY_SCOPE]
    assert ANALYTICS_SCOPE not in scopes
