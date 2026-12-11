import io

from PIL import Image

from src.application.services.daily_thumbnail_ledger import (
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
        {"video_id": "v1", "title": "LIVE Arma Reforger AO VIVO", "published_at": "2026-12-01T00:00:00Z", "thumbnails": thumb},
        {"video_id": "v2", "title": "LIVE sem url", "published_at": "2026-12-02T00:00:00Z"},
        {"video_id": "v3", "title": "video comum", "published_at": "2026-12-03T00:00:00Z", "thumbnails": thumb},
        {"video_id": "v4", "title": "LIVE falha", "published_at": "2026-11-30T00:00:00Z", "thumbnails": thumb},
    ]
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) == 2:
            raise OSError("rede")
        return _png()

    kwargs = dict(fetch=fetch, hasher=lambda image: 42, is_live_title=lambda t: t.startswith("LIVE"))
    assert seed_from_channel(tmp_path, history, **kwargs) == 1
    entries = load_entries(tmp_path)
    assert [e["key"] for e in entries] == ["channel:v1"] and entries[0]["dhash"] == 42
    # second run: v1 already known; v4 now fetched OK
    assert seed_from_channel(tmp_path, history, **kwargs) == 1
    assert seed_from_channel(tmp_path, history, **kwargs) == 0
