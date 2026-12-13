"""Tests for the SeriesTemplates loader."""

from __future__ import annotations

import pytest

from src.application.services.series_templates import SeriesTemplates


@pytest.mark.unit
class TestSeriesTemplates:
    def test_load_real_file_succeeds(self):
        templates = SeriesTemplates.load()
        assert "arma_reforger" in templates.games
        assert templates.defaults

    def test_match_finds_by_alias_case_insensitive(self):
        templates = SeriesTemplates.load()
        entry = templates.match("Arma Reforger PS5 gameplay")
        assert entry is not None
        assert entry["display_name"] == "Arma Reforger"

    def test_match_returns_none_for_unrelated_title(self):
        templates = SeriesTemplates.load()
        assert templates.match("some unrelated game") is None

    def test_match_none_input_does_not_raise(self):
        templates = SeriesTemplates.load()
        assert templates.match(None) is None

    def test_render_title_fills_slots(self):
        templates = SeriesTemplates.load()
        entry = templates.match("arma reforger")
        title = templates.render_title(entry, hook="Resgate tenso", context="base atacada")
        assert "Resgate tenso" in title

    def test_render_title_missing_optional_slot_does_not_raise(self):
        templates = SeriesTemplates.load()
        entry = templates.match("arma reforger")
        title = templates.render_title(entry, hook="Hook only")
        assert "Hook only" in title

    def test_render_description_fills_slots(self):
        templates = SeriesTemplates.load()
        entry = templates.match("arma reforger")
        description = templates.render_description(entry, payoff="Big win", server="BR-01")
        assert "Big win" in description
        assert "BR-01" in description

    def test_load_nonexistent_path_returns_empty(self):
        templates = SeriesTemplates.load("config/knowledge/does_not_exist.yaml")
        assert templates.games == {}
        assert templates.defaults == {}
        assert templates.match("arma reforger") is None
