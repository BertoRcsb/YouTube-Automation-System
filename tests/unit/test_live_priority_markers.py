from datetime import UTC, datetime, timedelta

import pytest

from src.application.services.live_priority_markers import (
    LivePriorityMarkers,
    parse_priority_command,
)

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
OTHER = "UC" + "a" * 22
LIVE = "abcdefghijk"
SECOND = "12345678901"
START = datetime(2026, 12, 25, 21, 0, tzinfo=UTC)
NOW = START + timedelta(hours=2)


def setup_live(tmp_path):
    store = LivePriorityMarkers(tmp_path, CHANNEL)
    store.arm("session-one")
    store.confirm_start("session-one", LIVE, START, observed_at=NOW)
    return store


@pytest.mark.parametrize(
    ("command", "minutes", "formats"),
    [
        ("Os \u00faltimos 5 minutos foram bons!", 5, ("shorts", "cortes", "gameplay")),
        ("\u00daltimos dez minutos bons para corte", 10, ("cortes",)),
        ("ultimos cinco minutos pra short", 5, ("shorts",)),
        ("os ultimos 10 minutos foram bons para gameplay", 10, ("gameplay",)),
        ("ultimos 10 minutos", 10, ("shorts", "cortes", "gameplay")),
    ],
)
def test_parse(command, minutes, formats):
    intent = parse_priority_command(command)
    assert (intent.minutes, intent.formats) == (minutes, formats)


@pytest.mark.parametrize(
    "text",
    [
        "os ultimos 5 minutos foram ruins",
        "noticias dos ultimos 5 minutos",
        "os ultimos 5/10 minutos",
        '"ultimos 10 minutos"',
        "ultimos 10 minutos?",
        "nao marque os ultimos 10 minutos",
        "ultimos 10 minutos para instagram",
        "ultimos 1.5 minutos",
        "ultimos NaN minutos",
    ],
)
def test_no_accidental_command(text):
    if "NaN" in text:
        with pytest.raises(ValueError):
            parse_priority_command(text)
    else:
        assert parse_priority_command(text) is None


@pytest.mark.parametrize("text", ["ultimos 0 minutos", "ultimos 121 minutos"])
def test_bad_interval(text):
    with pytest.raises(ValueError):
        parse_priority_command(text)


def test_armed_no_fabricated_clock(tmp_path):
    store = LivePriorityMarkers(tmp_path, CHANNEL)
    store.arm("session-one")
    with pytest.raises(ValueError):
        store.mark("session-one", LIVE, "ultimos 5 minutos", START, observed_at=NOW)
    with pytest.raises(ValueError):
        store.confirm_start("session-one", LIVE, None)
    with pytest.raises(ValueError):
        store.confirm_start("session-one", LIVE, START.replace(tzinfo=None))


def test_exact_time_clamp_targets_and_persistence(tmp_path):
    store = setup_live(tmp_path)
    event = START + timedelta(minutes=3, milliseconds=250)
    result = store.mark(
        "session-one", LIVE, "ultimos 5 minutos pra corte", event, event_id="msg1", observed_at=NOW
    )
    assert result["start_seconds"] == 0
    assert result["end_seconds"] == 180.25
    assert result["priority"] == "OWNER_DISCOVERY_ONLY"
    assert result["formats"] == ["cortes"]
    reopened = LivePriorityMarkers(tmp_path, CHANNEL)
    again = reopened.mark(
        "session-one",
        LIVE,
        "ultimos cinco minutos pra corte",
        event,
        event_id="msg1",
        observed_at=NOW,
    )
    assert again == result
    assert reopened.windows("session-one", LIVE, "shorts") == []
    assert reopened.windows("session-one", LIVE, "cortes") == [result]
    with pytest.raises(ValueError):
        reopened.mark(
            "session-one", LIVE, "ultimos 10 minutos", event, event_id="msg1", observed_at=NOW
        )


def test_closing_reconciles_markers_without_crossing_end(tmp_path):
    store = setup_live(tmp_path)
    end = START + timedelta(minutes=20)
    store.mark(
        "session-one", LIVE, "ultimos 5 minutos", end + timedelta(minutes=2), observed_at=NOW
    )
    store.confirm_end("session-one", LIVE, end, observed_at=NOW)
    row = store.windows("session-one", LIVE)[0]
    assert (row["start_seconds"], row["end_seconds"]) == (17 * 60, 20 * 60)
    with pytest.raises(ValueError):
        store.mark(
            "session-one", LIVE, "ultimos 5 minutos", end + timedelta(minutes=6), observed_at=NOW
        )


def test_rejects_old_live_unknown_wrong_channel_and_stale(tmp_path):
    store = setup_live(tmp_path)
    with pytest.raises(ValueError):
        store.mark(
            "session-one", LIVE, "ultimos 5 minutos", START - timedelta(seconds=1), observed_at=NOW
        )
    with pytest.raises(ValueError):
        store.mark(
            "session-one", LIVE, "ultimos 5 minutos", NOW + timedelta(seconds=1), observed_at=NOW
        )
    with pytest.raises(ValueError):
        LivePriorityMarkers(tmp_path, OTHER).windows("session-one", LIVE)
    with pytest.raises(ValueError):
        store.arm("session-two")
    store.confirm_end("session-one", LIVE, START + timedelta(minutes=20), observed_at=NOW)
    store.arm("session-two")
    store.confirm_start("session-two", SECOND, START + timedelta(minutes=21), observed_at=NOW)
    with pytest.raises(ValueError):
        store.mark(
            "session-one", LIVE, "ultimos 5 minutos", START + timedelta(minutes=15), observed_at=NOW
        )
    with pytest.raises(ValueError):
        store.windows("session-two", LIVE)
    assert store.windows("session-two", SECOND) == []


def test_dedupes_utc_equivalent_events_and_sorts(tmp_path):
    store = setup_live(tmp_path)
    first = START + timedelta(minutes=10)
    later = START + timedelta(minutes=15)
    store.mark("session-one", LIVE, "ultimos 5 minutos", later, observed_at=NOW)
    row = store.mark("session-one", LIVE, "ultimos 5 minutos", first, observed_at=NOW)
    assert (
        store.mark(
            "session-one", LIVE, "ultimos 5 minutos", "2026-12-25T18:10:00-03:00", observed_at=NOW
        )
        == row
    )
    assert [w["start_seconds"] for w in store.windows("session-one", LIVE)] == [300, 600]


def test_safe_paths(tmp_path):
    with pytest.raises(ValueError):
        LivePriorityMarkers(tmp_path, "../channel")
    store = LivePriorityMarkers(tmp_path, CHANNEL)
    elsewhere = tmp_path / "outside"
    elsewhere.mkdir()
    store.directory.symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(ValueError):
        store.arm("session-one")


def test_many_independent_windows_with_overlaps_and_auxiliary_clock(tmp_path):
    store = setup_live(tmp_path)
    for minute in range(3, 36, 3):
        stamp = START + timedelta(minutes=minute)
        store.mark(
            "session-one",
            LIVE,
            "ultimos doze minutos",
            stamp,
            event_id=f"event-{minute}",
            observed_at=NOW,
        )
    rows = store.windows("session-one", LIVE)
    assert len(rows) == 11
    assert rows[-1]["start_seconds"] == (33 - 12) * 60
    assert rows[-2]["end_seconds"] > rows[-1]["start_seconds"]
    assert store.clock("session-one", LIVE, START + timedelta(minutes=34)) == {
        "live_elapsed_seconds": 34 * 60,
        "since_last_marker_seconds": 60,
    }


def test_session_live_binding_is_immutable_after_end(tmp_path):
    store = setup_live(tmp_path)
    store.arm("session-one")  # Active preparation retry is harmless.
    store.confirm_start("session-one", LIVE, START, observed_at=NOW)
    end = START + timedelta(minutes=20)
    store.confirm_end("session-one", LIVE, end, observed_at=NOW)
    binding = store.binding("session-one")
    assert binding["live_id"] == LIVE
    with pytest.raises(ValueError, match="Sessao ja vinculada"):
        store.arm("session-one")
    with pytest.raises(ValueError, match="Sessao ja vinculada"):
        store.confirm_start("session-one", SECOND, end + timedelta(minutes=1), observed_at=NOW)
    assert store.binding("session-one") == binding
    assert store.confirm_start("session-one", LIVE, START, observed_at=NOW)["live_id"] == LIVE
    store.arm("session-two")
    store.confirm_start("session-two", SECOND, end + timedelta(minutes=1), observed_at=NOW)
    assert store.binding("session-one") == binding
    assert store.binding("session-two")["live_id"] == SECOND


def test_source_windows_require_exact_vod_identity_and_reconciled_timeline(tmp_path):
    from src.application.services.live_priority_markers import windows_for_source

    ledger = setup_live(tmp_path)
    ledger.mark(
        "session-one",
        LIVE,
        "ultimos 5 minutos para short",
        START + timedelta(minutes=10),
        observed_at=NOW,
    )
    from types import SimpleNamespace

    from src.application.services.daily_vod import fetch_own_vod

    class FakeDownloader:
        def download_vod(self, video_id, target, *, min_height):
            target.write_bytes(b"original")

    session_dir = tmp_path / "live_sessions" / "session-one"
    info = fetch_own_vod(
        LIVE,
        session_dir,
        verify_owner=lambda _: CHANNEL,
        downloader=FakeDownloader(),
        disk_usage=lambda _: SimpleNamespace(free=500 * 1024**3),
        probe=lambda _: SimpleNamespace(
            width=1920, height=1080, has_audio=True, duration_seconds=1200
        ),
    )
    source = {
        "sha256": info["verified_receipt"]["sha256"],
        "duration_seconds": 1200,
        "path": info["path"],
    }
    state = {
        "session_id": "session-one",
        "live_id": LIVE,
        "channel_id": CHANNEL,
        "priority_vod_identity": {
            "live_id": LIVE,
            "sha256": source["sha256"],
            "origin": "own_channel_vod",
            "channel_id": CHANNEL,
            "receipt_schema": 1,
        },
    }
    assert windows_for_source(tmp_path, state, source, "shorts") == []
    ledger.confirm_end("session-one", LIVE, START + timedelta(minutes=20), observed_at=NOW)
    windows = windows_for_source(tmp_path, state, source, "shorts")
    assert [(row["start_seconds"], row["end_seconds"]) for row in windows] == [(300, 600)]
    assert windows_for_source(tmp_path, state, source, "cuts") == []
    assert windows_for_source(tmp_path, state, {**source, "sha256": "b" * 64}, "shorts") == []
    assert windows_for_source(tmp_path, state, {**source, "duration_seconds": 900}, "shorts") == []
    assert (
        windows_for_source(
            tmp_path,
            {k: v for k, v in state.items() if k != "priority_vod_identity"},
            source,
            "shorts",
        )
        == []
    )

    proof = state["priority_vod_identity"]
    legacy = {k: v for k, v in proof.items() if k not in {"receipt_schema", "channel_id"}}
    assert (
        windows_for_source(tmp_path, {**state, "priority_vod_identity": legacy}, source, "shorts")
        == []
    )
    assert (
        windows_for_source(
            tmp_path,
            {**state, "priority_vod_identity": {**proof, "channel_id": "UCanother"}},
            source,
            "shorts",
        )
        == []
    )
    path = session_dir / "source" / f"live-{LIVE}.mp4"
    alternate = tmp_path / path.name
    alternate.write_bytes(path.read_bytes())
    assert windows_for_source(tmp_path, state, {**source, "path": str(alternate)}, "shorts") == []
    path.write_bytes(b"replaced")
    assert windows_for_source(tmp_path, state, source, "shorts") == []
    path.write_bytes(b"original")
    path.with_suffix(".receipt.json").unlink()
    assert windows_for_source(tmp_path, state, source, "shorts") == []
