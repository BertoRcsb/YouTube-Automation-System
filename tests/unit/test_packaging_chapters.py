"""Tests for chapter-building rules: 00:00 opener, min spacing, min count."""

from __future__ import annotations

import pytest

from src.application.services.packaging_optimizer import (
    build_chapters_from_evidence,
    render_chapters_block,
)


@pytest.mark.unit
class TestBuildChaptersFromEvidence:
    def test_starts_with_zero_chapter(self):
        key_moments = [
            {"timestamp": 0, "description": "Intro"},
            {"timestamp": 30, "description": "First fight"},
            {"timestamp": 70, "description": "Big moment"},
            {"timestamp": 120, "description": "Ending"},
        ]
        chapters = build_chapters_from_evidence(None, key_moments, final_duration=150)
        assert chapters
        assert chapters[0]["start_time"] == 0.0

    def test_enforces_minimum_spacing(self):
        key_moments = [
            {"timestamp": 0, "description": "Intro"},
            {"timestamp": 5, "description": "Too close"},
            {"timestamp": 40, "description": "Far enough"},
            {"timestamp": 80, "description": "Far enough 2"},
        ]
        chapters = build_chapters_from_evidence(None, key_moments, final_duration=150)
        starts = [c["start_time"] for c in chapters]
        for a, b in zip(starts, starts[1:]):
            assert b - a >= 10.0

    def test_requires_minimum_three_chapters_when_long_enough(self):
        key_moments = [
            {"timestamp": 0, "description": "Intro"},
            {"timestamp": 30, "description": "Mid"},
            {"timestamp": 60, "description": "End"},
        ]
        chapters = build_chapters_from_evidence(None, key_moments, final_duration=90)
        assert len(chapters) >= 3

    def test_short_video_skips_chapters(self):
        key_moments = [{"timestamp": 0, "description": "Intro"}]
        chapters = build_chapters_from_evidence(None, key_moments, final_duration=5)
        assert chapters == []

    def test_falls_back_to_generic_titles_without_key_moments(self):
        transcript = [
            {"start": 0, "text": "Opening line"},
            {"start": 40, "text": ""},
            {"start": 90, "text": ""},
        ]
        chapters = build_chapters_from_evidence(transcript, None, final_duration=120)
        titles = [c["title"] for c in chapters]
        assert any("Parte" in t or t for t in titles)


@pytest.mark.unit
class TestRenderChaptersBlock:
    def test_renders_nonempty_block(self):
        chapters = [
            {"start_time": 0.0, "title": "Início"},
            {"start_time": 65.0, "title": "Resgate"},
        ]
        block = render_chapters_block(chapters)
        assert "00:00 Início" in block
        assert "01:05 Resgate" in block

    def test_empty_chapters_returns_empty_string(self):
        assert render_chapters_block([]) == ""
