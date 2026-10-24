"""Tests for the SRT subtitle writer."""

from __future__ import annotations

import pytest

from src.infrastructure.audio.srt_writer import write_srt


@pytest.mark.unit
class TestSrtWriter:
    def test_writes_two_segments_with_correct_format(self, tmp_path):
        segments = [
            {"start": 0.0, "end": 2.5, "text": "Hello there"},
            {"start": 65.5, "end": 70.0, "text": "Second line"},
        ]
        out_path = tmp_path / "subs" / "out.srt"

        result = write_srt(segments, out_path)

        assert result == out_path
        content = out_path.read_text(encoding="utf-8")
        assert "1\n00:00:00,000 --> 00:00:02,500\nHello there" in content
        assert "2\n00:01:05,500 --> 00:01:10,000\nSecond line" in content

    def test_empty_segments_does_not_raise(self, tmp_path):
        out_path = tmp_path / "empty.srt"
        result = write_srt([], out_path)
        assert result == out_path
        assert out_path.exists()

    def test_accepts_attribute_style_segments(self, tmp_path):
        class Seg:
            def __init__(self, start, end, text):
                self.start = start
                self.end = end
                self.text = text

        out_path = tmp_path / "attr.srt"
        write_srt([Seg(0.0, 1.0, "Attr segment")], out_path)
        content = out_path.read_text(encoding="utf-8")
        assert "Attr segment" in content
        assert "00:00:00,000 --> 00:00:01,000" in content
