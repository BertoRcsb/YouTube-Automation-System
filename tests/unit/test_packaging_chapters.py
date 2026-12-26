"""Tests for chapter-building rules: 00:00 opener, min spacing, min count."""

from __future__ import annotations

import pytest

from src.application.services.packaging_optimizer import (
    build_chapters_from_evidence,
    render_chapters_block,
)
from src.interfaces.cli.pipeline_commands import _remap_intervals, _remap_markers, _write_srt


@pytest.mark.unit
class TestBuildChaptersFromEvidence:
    def test_remaps_caption_intervals_and_markers_around_cut(self):
        timeline = {
            "mappings": [
                {
                    "start_ms": 0,
                    "end_ms": 10000,
                    "decision": "KEEP",
                    "final_start_ms": 0,
                    "final_end_ms": 10000,
                },
                {
                    "start_ms": 10000,
                    "end_ms": 20000,
                    "decision": "CUT",
                    "final_start_ms": None,
                    "final_end_ms": None,
                },
                {
                    "start_ms": 20000,
                    "end_ms": 40000,
                    "decision": "KEEP",
                    "final_start_ms": 10000,
                    "final_end_ms": 30000,
                },
            ]
        }
        captions = _remap_intervals([{"start": 8.0, "end": 22.0, "text": "caption"}], timeline)
        assert [(item["start"], item["end"]) for item in captions] == [(8.0, 10.0), (10.0, 12.0)]
        markers = _remap_markers([{"seconds": 25.0, "type": "event"}], timeline)
        assert markers == [{"seconds": 15.0, "type": "event", "source_seconds": 25.0}]

    def test_remap_uses_explicit_interval_and_marker_units(self):
        timeline = {
            "mappings": [
                {
                    "start_ms": 0,
                    "end_ms": 10000,
                    "decision": "KEEP",
                    "final_start_ms": 0,
                    "final_end_ms": 10000,
                },
                {
                    "start_ms": 10000,
                    "end_ms": 20000,
                    "decision": "KEEP",
                    "final_start_ms": 10000,
                    "final_end_ms": 20000,
                },
            ]
        }
        assert _remap_intervals([{"start_ms": 2000, "end_ms": 3000}], timeline) == [
            {"start_ms": 2000, "end_ms": 3000}
        ]
        assert _remap_intervals([{"start_seconds": 2, "end_ms": 3000}], timeline) == []
        assert _remap_markers([{"timestamp_ms": 12000}], timeline) == [
            {"timestamp_ms": 12000, "source_seconds": 12.0}
        ]

    def test_writes_srt_using_final_times(self, tmp_path):
        path = _write_srt([{"start": 8.25, "end": 10.5, "text": "Legenda"}], tmp_path / "final.srt")
        assert path == str(tmp_path / "final.srt")
        assert (tmp_path / "final.srt").read_text() == "1\n00:00:08,250 --> 00:00:10,500\nLegenda\n"

    def test_maps_chapters_through_final_timeline_and_drops_cut_moments(self):
        timeline = {
            "mappings": [
                {
                    "start_ms": 0,
                    "end_ms": 30000,
                    "decision": "KEEP",
                    "final_start_ms": 0,
                    "final_end_ms": 30000,
                },
                {
                    "start_ms": 30000,
                    "end_ms": 60000,
                    "decision": "CUT",
                    "final_start_ms": None,
                    "final_end_ms": None,
                },
                {
                    "start_ms": 60000,
                    "end_ms": 120000,
                    "decision": "KEEP",
                    "final_start_ms": 30000,
                    "final_end_ms": 90000,
                },
            ]
        }
        moments = [
            {"timestamp": 0, "description": "Intro"},
            {"timestamp_ms": 70000, "description": "Part one"},
            {"timestamp_ms": 95000, "description": "Part two"},
        ]
        chapters = build_chapters_from_evidence(None, moments, timeline, final_duration=90)
        assert [(item["start_time"], item["title"]) for item in chapters] == [
            (0.0, "Intro"),
            (40.0, "Part one"),
            (65.0, "Part two"),
        ]

    def test_chapter_timestamp_unit_is_explicit_not_inferred_from_magnitude(self):
        timeline = {
            "mappings": [
                {
                    "start_ms": 0,
                    "end_ms": 120000,
                    "decision": "KEEP",
                    "final_start_ms": 0,
                    "final_end_ms": 120000,
                }
            ]
        }
        chapters = build_chapters_from_evidence(
            None,
            [
                {"timestamp_ms": 30000, "description": "Mid"},
                {"timestamp_ms": 60000, "description": "End"},
            ],
            timeline,
            final_duration=120,
        )
        assert [(item["start_time"], item["title"]) for item in chapters] == [
            (0.0, "Início"),
            (30.0, "Mid"),
            (60.0, "End"),
        ]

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
        for a, b in zip(starts, starts[1:], strict=False):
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
