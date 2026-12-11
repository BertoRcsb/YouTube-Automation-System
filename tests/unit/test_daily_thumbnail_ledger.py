import io
import json

import pytest
from PIL import Image

from src.application.services.daily_thumbnail_ledger import (
    ledger_path,
    load_entries,
    recent_entries,
    record,
    seed_from_channel,
)


def _png():
    buf = io.BytesIO()
    Image.new("RGB", (64, 36), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


def test_record_idempotent_by_key(tmp_path):
    record(tmp_path, {"key": "a", "date": "2026-12-01", "x": 1})
    record(tmp_path, {"key": "a", "date": "2026-12-01", "x": 2})
    entries = load_entries(tmp_path)
    assert len(entries) == 1 and entries[0]["x"] == 2


def test_recent_entries_sorted_by_date(tmp_path):
    for key, date in (("c", "2026-12-03"), ("a", "2026-12-01"), ("b", "2026-12-02")):
        record(tmp_path, {"key": key, "date": date})
    assert [r["key"] for r in recent_entries(tmp_path, 2)] == ["b", "c"]


def test_seed_from_channel(tmp_path):
    thumb = {"high": {"url": "https://i.ytimg.com/vi/x/hq.jpg"}}
    history = [
        {
            "video_id": "v1",
            "title": "LIVE Arma Reforger AO VIVO",
            "published_at": "2026-12-01T00:00:00Z",
            "thumbnails": thumb,
        },
        {"video_id": "v2", "title": "LIVE sem url", "published_at": "2026-12-02T00:00:00Z"},
        {
            "video_id": "v3",
            "title": "video comum",
            "published_at": "2026-12-03T00:00:00Z",
            "thumbnails": thumb,
        },
        {
            "video_id": "v4",
            "title": "LIVE falha",
            "published_at": "2026-11-30T00:00:00Z",
            "thumbnails": thumb,
        },
    ]
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) == 2:
            raise OSError("rede")
        return _png()

    kwargs = {
        "fetch": fetch,
        "hasher": lambda image: 42,
        "is_live_title": lambda t: t.startswith("LIVE"),
    }
    assert seed_from_channel(tmp_path, history, **kwargs) == 1
    entries = load_entries(tmp_path)
    assert [e["key"] for e in entries] == ["channel:v1"] and entries[0]["dhash"] == 42
    # second run: v1 already known; v4 now fetched OK
    assert seed_from_channel(tmp_path, history, **kwargs) == 1
    assert seed_from_channel(tmp_path, history, **kwargs) == 0


def test_record_writes_new_fields_with_defaults(tmp_path):
    digest = "ab" * 32
    record(tmp_path, {"key": "s1", "date": "2026-12-10"}, provider="openai", image_sha256=digest)
    row = load_entries(tmp_path)[0]
    assert row["provider"] == "openai" and row["image_sha256"] == digest
    assert row["style_version"] == "spec014" and row["kind"] == "live"


def test_record_new_fields_round_trip_and_kind(tmp_path):
    record(tmp_path, {"key": "v1", "date": "2026-12-10"}, kind="short", style_version="spec099")
    record(tmp_path, {"key": "v2", "date": "2026-12-11"}, kind="video")
    rows = {row["key"]: row for row in load_entries(tmp_path)}
    assert rows["v1"]["kind"] == "short" and rows["v1"]["style_version"] == "spec099"
    assert rows["v2"]["kind"] == "video" and rows["v2"]["provider"] is None
    assert rows["v2"]["image_sha256"] is None
    with pytest.raises(ValueError):
        record(tmp_path, {"key": "bad", "date": "2026-12-11"}, kind="clip")


def test_entry_keys_take_precedence_over_arguments(tmp_path):
    record(tmp_path, {"key": "p1", "date": "2026-12-10", "provider": "gemini"}, provider="openai")
    assert load_entries(tmp_path)[0]["provider"] == "gemini"


def test_old_entry_without_new_fields_loads_unchanged(tmp_path):
    path = ledger_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    old = {"key": "old", "date": "2026-11-01", "layout": "L1", "tipo": "T2"}
    path.write_text(json.dumps({"version": 1, "entries": [old]}), encoding="utf-8")
    rows = load_entries(tmp_path)
    assert rows == [old]
    assert "style_version" not in rows[0] and "kind" not in rows[0] and "provider" not in rows[0]
    record(tmp_path, {"key": "new", "date": "2026-12-01"})
    by_key = {row["key"]: row for row in load_entries(tmp_path)}
    assert by_key["old"] == old and by_key["new"]["style_version"] == "spec014"
    assert [row["key"] for row in recent_entries(tmp_path, 5)] == ["old", "new"]


def test_channel_cover_has_no_style_version(tmp_path):
    record(tmp_path, {"key": "channel:x", "source": "channel", "dhash": 1}, style_version=None)
    row = load_entries(tmp_path)[0]
    assert row["style_version"] is None and row["kind"] == "live"
