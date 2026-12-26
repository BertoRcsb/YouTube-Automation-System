"""Spec 005: gameplay gigante. Short synthetic media only; nothing touches real sessions."""

from __future__ import annotations

import inspect
import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.application.services import daily_gameplay_gigante as gig
from src.application.services.daily_media_limits import is_provisional_title
from src.application.services.daily_session_store import DailySessionError, DailySessionStore
from src.application.services.daily_vod import VodUnavailable
from src.application.services.shorts_metadata_generator import tag_list_cost
from src.infrastructure.video.ffprobe import FFProbeWrapper

CHANNEL = "UCtestchannel0000000000"
LIVE_A, LIVE_B, LIVE_C = "AAAAAAAAAAA", "BBBBBBBBBBB", "CCCCCCCCCCC"


# ----------------------------------------------------------------------- helpers


def _row(
    part_sha: str, start: float, end: float, score: float, *, session="s1", reason="atividade"
) -> dict:
    return {
        "start": start,
        "end": end,
        "score": score,
        "source_sha256": part_sha,
        "session_id": session,
        "reason": reason,
    }


def _part(
    sha: str, session: str, n: int = 30, length: float = 60.0, base: float = 0.0
) -> list[dict]:
    """n separated rows of ``length`` seconds with rising scores."""
    return [
        _row(
            sha,
            base + i * (length + 30),
            base + i * (length + 30) + length,
            0.1 + i / (n * 2),
            session=session,
        )
        for i in range(n)
    ]


def _video(path: Path, seconds: int, *, size: str = "320x240", freq: int = 440) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={size}:rate=15:duration={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration={seconds}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        check=True,
        timeout=120,
    )
    return path


def _segments(path: Path, sha: str, spans: list[tuple[float, float]]) -> list[dict]:
    return [
        {
            "source_path": str(path),
            "source_sha256": sha,
            "start": a,
            "end": b,
            "part": 0,
            "session_id": sha,
        }
        for a, b in spans
    ]


# ------------------------------------------------------------------ T1 selection


def test_selection_keeps_origin_hash_and_reason_in_chronological_order() -> None:
    parts = [_part("h1", "s1"), _part("h2", "s2"), _part("h3", "s3")]
    chosen = gig.select_best_moments(parts, 3600.0)
    assert chosen.segments
    for seg in chosen.segments:  # CA-02
        assert seg["source_sha256"] in {"h1", "h2", "h3"}
        assert seg["session_id"] in {"s1", "s2", "s3"}
        assert seg["reason"] and seg["end"] > seg["start"]
    order = [(s["part"], s["start"]) for s in chosen.segments]
    assert order == sorted(order)


def test_selection_never_overlaps_and_respects_segment_bounds() -> None:
    overlapping = [
        _row("h1", 0, 100, 0.5),
        _row("h1", 80, 400, 0.9),
        _row("h1", 1000, 1010, 1.0),
        _row("h1", 2000, 2300, 0.3),
    ]
    chosen = gig.select_best_moments([overlapping], 3000.0)
    for seg in chosen.segments:
        assert 20.0 <= seg["end"] - seg["start"] <= 240.0 + 1e-6
    ordered = chosen.segments
    for left, right in zip(ordered, ordered[1:], strict=False):
        assert left["end"] <= right["start"]
    assert all(s["start"] != 1000 for s in ordered)  # 10 s row is below the 20 s minimum


def test_selection_joins_neighbours_closer_than_five_seconds() -> None:
    rows = [_row("h1", 0, 60, 0.5), _row("h1", 63, 120, 0.4), _row("h1", 130, 190, 0.4)]
    chosen = gig.select_best_moments([rows], 10_000.0, min_share=0, max_share=1)
    spans = [(s["start"], s["end"]) for s in chosen.segments]
    assert (0.0, 120.0) in spans and (130.0, 190.0) in spans


def test_selection_total_is_close_to_target_and_never_above() -> None:
    parts = [_part("h1", "s1"), _part("h2", "s2")]
    chosen = gig.select_best_moments(parts, 3600.0)
    assert 3600.0 - 60.0 <= chosen.total_seconds <= 3600.0


def test_selection_respects_share_rule_ca03() -> None:
    parts = [_part("h1", "s1", n=40), _part("h2", "s2", n=40), _part("h3", "s3", n=40)]
    # part 1 has by far the best scores: it would take everything without the 60% ceiling
    for row in parts[0]:
        row["score"] += 5
    chosen = gig.select_best_moments(parts, 3600.0)
    assert not chosen.share_exceptions
    for seconds in chosen.part_seconds:
        assert 0.10 <= seconds / chosen.total_seconds <= 0.60 + 1e-9


def test_short_part_enters_whole_and_records_share_exception() -> None:
    parts = [_part("h1", "s1", n=40), [_row("h2", 0, 90, 0.2, session="s2")]]
    chosen = gig.select_best_moments(parts, 3600.0)
    assert chosen.part_seconds[1] == pytest.approx(90.0)
    by_part = {e["session_id"]: e["reason"] for e in chosen.share_exceptions}
    assert by_part["s2"] == "part_too_short"
    # the long part has to carry the target alone, which is recorded rather than hidden
    assert by_part["s1"] == "other_parts_insufficient"


def test_single_part_records_exception_instead_of_stopping_short() -> None:
    chosen = gig.select_best_moments([_part("h1", "s1", n=80)], 3600.0)
    assert chosen.total_seconds >= 3500.0
    assert chosen.share_exceptions[0]["reason"] == "single_part"


def test_selection_rejects_non_positive_target() -> None:
    with pytest.raises(ValueError):
        gig.select_best_moments([[]], 0)


def test_target_minutes_validation_only_in_real_range() -> None:
    assert gig.validate_target_minutes(None) == 60
    for good in (20, 30, 45, 75):
        assert gig.validate_target_minutes(good) == good
    for bad in (19, 76, 0):
        with pytest.raises(DailySessionError, match="20 e 75"):
            gig.validate_target_minutes(bad)


def test_minimum_good_content_scales_with_target() -> None:
    assert gig.default_min_seconds(30 * 60.0) == 22.5 * 60
    assert gig.default_min_seconds(20 * 60.0) == 15 * 60
    assert gig.default_min_seconds(60 * 60.0) == 45 * 60
    assert gig.default_min_seconds(75 * 60.0) == 45 * 60


# ------------------------------------------------------------------- score_part


def test_score_part_uses_existing_analysis_and_skips_low_value(monkeypatch, tmp_path) -> None:
    from src.application.services import daily_game_events, daily_media

    windows = [
        {
            "start": float(t),
            "end": float(t + 5),
            "scene_score": 0.2,
            "audio_rms_db": -20.0,
            "activity_score": 0.7,
        }
        for t in range(0, 200, 5)
    ]
    analysis = {
        "activity_windows": windows,
        "coverage_seconds": [100.0],
        "semantic_events": [
            {
                "timestamp": 30.0,
                "moment_type": "COMBAT",
                "description": "Combate observado no jogo",
                "confidence": 0.9,
            }
        ],
        "ai_analysis": {
            "value_signals": [
                {"signal_type": "MENU", "confidence": 0.9, "timestamp": {"milliseconds": 100000}}
            ]
        },
    }
    monkeypatch.setattr(daily_media, "_analysis", lambda *_a, **_k: analysis)
    monkeypatch.setattr(
        daily_game_events,
        "analyze_game_events",
        lambda *_a, **_k: {
            "status": "OK",
            "windows": [
                {
                    "status": "CORROBORATED",
                    "start": 150.0,
                    "end": 160.0,
                    "event": {"moment_type": "MENU", "timestamp": 150.0, "description": "Menu"},
                }
            ],
        },
    )
    source = {"path": "x.mp4", "sha256": "h1", "duration_seconds": 200.0, "session_id": "s1"}
    rows = gig.score_part(source, tmp_path, {"game": "Arma Reforger"})
    assert rows
    for row in rows:
        assert row["source_sha256"] == "h1" and row["session_id"] == "s1" and row["reason"]
        assert not (row["start"] < 105 and row["end"] > 100)  # menu bucket at 100-105 s
        assert not (row["start"] < 160 and row["end"] > 150)  # corroborated menu window
    assert any(r["reason"] == "Combate observado no jogo" for r in rows)
    best = max(rows, key=lambda r: r["score"])
    assert best["reason"] == "Combate observado no jogo"


# ------------------------------------------------------------- T2 multi-source render


def test_render_two_sources_into_one_continuous_video(tmp_path) -> None:
    a = _video(tmp_path / "a.mp4", 30, freq=440)
    b = _video(tmp_path / "b.mp4", 30, freq=880)
    segs = _segments(a, "ha", [(2, 8), (12, 18)]) + _segments(b, "hb", [(0, 6), (20, 26)])
    result = gig.render_multi_source(segs, tmp_path / "out", min_seconds=20, max_seconds=30)
    probe = FFProbeWrapper.probe_video(result["path"])
    assert probe.has_audio and 23.0 <= probe.duration_seconds <= 25.0
    assert result["rendered_units"] == 2 and result["reused_units"] == 0


def test_render_with_different_resolutions_reencodes_once(tmp_path) -> None:
    a = _video(tmp_path / "a.mp4", 12, size="320x240")
    b = _video(tmp_path / "b.mp4", 12, size="640x360")
    segs = _segments(a, "ha", [(0, 5)]) + _segments(b, "hb", [(0, 5)])
    result = gig.render_multi_source(segs, tmp_path / "out", min_seconds=8, max_seconds=12)
    probe = FFProbeWrapper.probe_video(result["path"])
    assert (probe.width, probe.height) == (320, 240) and probe.has_audio


def test_render_rejects_duration_outside_ca01_range(tmp_path) -> None:
    a = _video(tmp_path / "a.mp4", 12)
    with pytest.raises(RuntimeError, match="fora de"):
        gig.render_multi_source(
            _segments(a, "ha", [(0, 5)]), tmp_path / "out", min_seconds=2700, max_seconds=4500
        )
    assert not list((tmp_path / "out").glob("gigante-*.mp4"))


def test_render_resume_reuses_intact_parts_ca07(tmp_path) -> None:
    a = _video(tmp_path / "a.mp4", 30)
    b = _video(tmp_path / "b.mp4", 30)
    segs = _segments(a, "ha", [(0, 6)]) + _segments(b, "hb", [(0, 6)])
    kwargs = {"min_seconds": 8, "max_seconds": 20}
    first = gig.render_multi_source(segs, tmp_path / "out", **kwargs)
    second = gig.render_multi_source(segs, tmp_path / "out", **kwargs)
    assert second["final_reused"] and second["reused_units"] == 2 and second["rendered_units"] == 0
    assert second["sha256"] == first["sha256"]


def test_render_resume_after_interruption_only_rerenders_missing_unit(tmp_path) -> None:
    a = _video(tmp_path / "a.mp4", 30)
    b = _video(tmp_path / "b.mp4", 30)
    segs = _segments(a, "ha", [(0, 6)]) + _segments(b, "hb", [(0, 6)])
    kwargs = {"min_seconds": 8, "max_seconds": 20}
    first = gig.render_multi_source(segs, tmp_path / "out", **kwargs)
    Path(first["path"]).unlink()  # the WSL restarted before the final join
    (Path(first["path"]).with_suffix(".mp4.manifest.json")).unlink()
    second = gig.render_multi_source(segs, tmp_path / "out", **kwargs)
    assert not second["final_reused"] and second["reused_units"] == 2


def test_render_deletes_artifact_whose_hash_diverges_from_manifest(tmp_path) -> None:
    a = _video(tmp_path / "a.mp4", 30)
    segs = _segments(a, "ha", [(0, 6), (10, 16)])
    kwargs = {"min_seconds": 8, "max_seconds": 20}
    first = gig.render_multi_source(segs, tmp_path / "out", **kwargs)
    unit_path = next((tmp_path / "out" / "units").glob("unit-*.mp4"))
    unit_path.write_bytes(unit_path.read_bytes() + b"corrupt")
    second = gig.render_multi_source(segs, tmp_path / "out", **kwargs)
    assert second["rendered_units"] == 1 and second["reused_units"] == 0
    manifest = json.loads(unit_path.with_suffix(".mp4.manifest.json").read_text())
    assert manifest["video_sha256"] == gig.daily_media._sha256(unit_path)
    assert FFProbeWrapper.probe_video(second["path"]).duration_seconds == pytest.approx(
        FFProbeWrapper.probe_video(first["path"]).duration_seconds, abs=1.0
    )


def test_render_discards_partial_files_left_by_an_interruption(tmp_path) -> None:
    a = _video(tmp_path / "a.mp4", 12)
    out = tmp_path / "out"
    (out / "units").mkdir(parents=True)
    leftover = out / "units" / ".unit-x.123.partial.mp4"
    leftover.write_bytes(b"half")
    gig.render_multi_source(_segments(a, "ha", [(0, 6)]), out, min_seconds=4, max_seconds=10)
    assert not leftover.exists()


# --------------------------------------------------- T3/T4 compilation and pending parts


@pytest.fixture
def store(tmp_path, monkeypatch) -> DailySessionStore:
    monkeypatch.setattr(gig, "MIN_SOURCE_HEIGHT", 200)
    monkeypatch.setattr(gig, "MIN_SOURCE_WIDTH", 300)
    return DailySessionStore(tmp_path / "live_sessions", CHANNEL)


def _session(
    store: DailySessionStore,
    session_id: str,
    live_id: str | None,
    *,
    seconds: int | None = 40,
    freq: int = 440,
) -> Path | None:
    store.save(
        {
            "version": 2,
            "phase": "IDLE",
            "session_id": session_id,
            "channel_id": CHANNEL,
            "date": "2026-12-04",
            "created_at": "2026-12-04T22:00:00+00:00",
            "live_id": live_id,
            "context": {"game": "Arma Reforger", "platform": "PS5", "map": "Anizay"},
            "candidates": {},
            "formats": {},
            "sources": [],
            "references": [],
        }
    )
    if seconds is None:
        return None
    return _video(
        store.directory(session_id) / "source" / f"live-{live_id}.mp4", seconds, freq=freq
    )


def _fake_scorer(source, _work_dir, _context):
    rows = []
    for i in range(3):
        start = 2.0 + i * 14
        rows.append(
            {
                "start": start,
                "end": start + 8,
                "score": 0.5 + i / 10,
                "source_sha256": source["sha256"],
                "source_path": source["path"],
                "session_id": source["session_id"],
                "reason": "atividade de cena e áudio medida",
            }
        )
    return rows


def _run(store, ids, **kwargs):
    defaults = {
        "target_seconds": 30.0,
        "min_seconds": 20.0,
        "max_seconds": 40.0,
        "scorer": _fake_scorer,
    }
    defaults.update(kwargs)
    return gig.prepare_gameplay_gigante(store, ids, **defaults)


def _segment_rules(monkeypatch) -> None:
    # synthetic parts are tiny: lower the per-segment minimum so selection can use them
    original = gig.select_best_moments
    monkeypatch.setattr(
        gig,
        "select_best_moments",
        lambda parts, target, **kw: original(parts, target, min_segment=5.0, **kw),
    )


def test_compilation_candidate_has_sources_chapters_title_links_and_tags(
    store, monkeypatch
) -> None:
    _segment_rules(monkeypatch)
    _session(store, "2026-12-04-1", LIVE_A, freq=440)
    _session(store, "2026-12-04-2", LIVE_B, freq=880)
    result = _run(store, ["2026-12-04-1", "2026-12-04-2"])
    assert result["status"] == "READY_FOR_REVIEW"
    assert result["session_id"].startswith("compilacao-")
    state = store.load(result["session_id"])
    # publication gate: the session date is the local date of the bound (first part's) live
    assert state["date"] == "2026-12-04"
    assert state["phase"] == "POST_PROCESSING" and state["formats"] == {
        "gameplay": "READY_FOR_REVIEW"
    }
    (candidate,) = state["candidates"].values()
    assert candidate["kind"] == "gameplay" and candidate["report"]["status"] == "READY_FOR_REVIEW"
    assert not is_provisional_title(candidate["title"])
    assert not any(
        word in candidate["title"].casefold() for word in ("vitória", "morte", "emboscada")
    )
    assert len(candidate["title"].encode()) <= 100
    for live in (LIVE_A, LIVE_B):  # CA-04
        assert f"https://www.youtube.com/watch?v={live}" in candidate["description"]
    assert len(candidate["description"].encode()) <= 5000
    assert tag_list_cost(candidate["tags"]) <= 500
    sources = candidate["evidence"]["sources"]
    assert [s["session_id"] for s in sources] == ["2026-12-04-1", "2026-12-04-2"]
    assert all(len(s["source_sha256"]) == 64 for s in sources)
    timeline = candidate["evidence"]["edit_timeline"]
    assert timeline[0]["edited_start"] == 0
    assert all(
        a["edited_end"] == pytest.approx(b["edited_start"])
        for a, b in zip(timeline, timeline[1:], strict=False)
    )
    assert {t["part_number"] for t in timeline} == {1, 2}
    chapters = Path(candidate["chapters"]["text_path"]).read_text(encoding="utf-8").splitlines()
    assert chapters[0].startswith("00:00 Parte 1") and any("Parte 2" in line for line in chapters)
    assert chapters[0] in candidate["description"]
    # no cover attestation exists: stays private and unscheduled until `anexar thumbnail`
    assert result["capa"] == "AUSENTE" and any("anexar thumbnail" in w for w in result["avisos"])
    probe = FFProbeWrapper.probe_video(candidate["video_path"])
    assert 20.0 <= probe.duration_seconds <= 40.0 and probe.has_audio


def test_pending_part_does_not_block_the_others_ca05(store, monkeypatch) -> None:
    _segment_rules(monkeypatch)
    _session(store, "2026-12-04-1", LIVE_A)
    _session(store, "2026-12-04-2", LIVE_B, seconds=None)  # VOD not downloaded yet
    calls = []

    def fetch(live_id, directory):
        calls.append(live_id)
        raise VodUnavailable("VOD ainda não disponível em HD: post_live")

    result = _run(store, ["2026-12-04-1", "2026-12-04-2"], fetch_vod=fetch)
    assert calls == [LIVE_B]
    assert result["status"] == "READY_FOR_REVIEW"
    assert [p["session_id"] for p in result["partes_pendentes"]] == ["2026-12-04-2"]
    assert any("Parte 2" in w and "post_live" in w and "--reabrir" in w for w in result["avisos"])
    state = store.load(result["session_id"])
    (candidate,) = state["candidates"].values()
    assert [s["session_id"] for s in candidate["evidence"]["sources"]] == ["2026-12-04-1"]


def test_all_parts_pending_returns_aguardando_vod_without_error_or_session(store) -> None:
    _session(store, "2026-12-04-1", LIVE_A, seconds=None)
    _session(store, "2026-12-04-2", None, seconds=None)

    def fetch(live_id, directory):
        raise VodUnavailable("truncado")

    result = _run(store, ["2026-12-04-1", "2026-12-04-2"], fetch_vod=fetch)
    assert result["status"] == "AGUARDANDO_VOD" and len(result["partes_pendentes"]) == 2
    assert len(result["avisos"]) == 2
    assert not [s for s in store.all() if s["session_id"].startswith("compilacao-")]


def test_unexpected_fetch_error_is_also_a_pending_part(store) -> None:
    _session(store, "2026-12-04-1", LIVE_A, seconds=None)

    def fetch(live_id, directory):
        raise ConnectionError("rede")

    result = _run(store, ["2026-12-04-1"], fetch_vod=fetch)
    assert result["status"] == "AGUARDANDO_VOD" and "ConnectionError" in result["avisos"][0]


def test_unknown_part_session_is_an_owner_error(store) -> None:
    with pytest.raises(DailySessionError):
        _run(store, ["2026-12-04-9"])


def test_rerun_with_same_parts_reuses_session_and_renders_ca07(store, monkeypatch) -> None:
    _segment_rules(monkeypatch)
    _session(store, "2026-12-04-1", LIVE_A)
    _session(store, "2026-12-04-2", LIVE_B, freq=880)
    first = _run(store, ["2026-12-04-1", "2026-12-04-2"])
    second = _run(store, ["2026-12-04-1", "2026-12-04-2"])
    assert second["session_id"] == first["session_id"]
    assert second["reaproveitado"] is True
    assert second["candidate"]["candidate_id"] == first["candidate"]["candidate_id"]
    compilations = [s for s in store.all() if s["session_id"].startswith("compilacao-")]
    assert len(compilations) == 1 and len(compilations[0]["candidates"]) == 1


def test_published_compilation_needs_reabrir(store, monkeypatch) -> None:
    _segment_rules(monkeypatch)
    _session(store, "2026-12-04-1", LIVE_A)
    first = _run(store, ["2026-12-04-1"])
    state = store.load(first["session_id"])
    store.record(state, "publicar", "PUBLISHED")
    assert _run(store, ["2026-12-04-1"])["status"] == "PUBLISHED"
    assert _run(store, ["2026-12-04-1"], reopen=True)["status"] == "READY_FOR_REVIEW"


def test_not_enough_good_footage_does_not_render_and_says_why(store, monkeypatch) -> None:
    _segment_rules(monkeypatch)
    _session(store, "2026-12-04-1", LIVE_A)
    result = _run(store, ["2026-12-04-1"], min_seconds=2700.0, max_seconds=4500.0)
    assert result["status"] == "TRECHOS_INSUFICIENTES" and "mínimo" in result["motivo"]
    state = store.load(result["session_id"])
    assert not state["candidates"] and state["formats"]["gameplay"] == "PENDENTE"


def test_duplicate_or_compilation_parts_are_rejected(store, monkeypatch) -> None:
    _segment_rules(monkeypatch)
    _session(store, "2026-12-04-1", LIVE_A)
    with pytest.raises(DailySessionError):
        _run(store, ["2026-12-04-1", "2026-12-04-1"])
    first = _run(store, ["2026-12-04-1"])
    with pytest.raises(DailySessionError, match="já é uma compilação"):
        _run(store, [first["session_id"]])


def test_cover_from_origin_live_is_reused_when_attested(store, monkeypatch) -> None:
    import hashlib

    from PIL import Image

    _segment_rules(monkeypatch)
    _session(store, "2026-12-04-1", LIVE_A)
    directory = store.directory("2026-12-04-1")
    art = directory / "art.png"
    Image.new("RGB", (1376, 768), "#223344").save(art)
    digest = hashlib.sha256(art.read_bytes()).hexdigest()
    (directory / "remote_attestations.json").write_text(
        json.dumps({LIVE_A: {"thumbnail_sha256": digest}}), encoding="utf-8"
    )
    state = store.load("2026-12-04-1")
    state["art"] = {"live": {"path": str(art), "sha256": digest, "valid": True}}
    store.save(state)
    result = _run(store, ["2026-12-04-1"])
    assert result["capa"] == "VALIDADA"
    compilation = store.load(result["session_id"])
    cover = compilation["art"][result["candidate"]["candidate_id"]]
    assert cover["valid"] and cover["path"].endswith(f"{LIVE_A}-GAMEPLAY.jpg")


# ------------------------------------------------------------------------- CLI


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", CHANNEL)
    monkeypatch.setattr(gig, "MIN_SOURCE_HEIGHT", 200)
    monkeypatch.setattr(gig, "MIN_SOURCE_WIDTH", 300)
    return DailySessionStore(tmp_path / "live_sessions", CHANNEL)


def _invoke(*args: str):
    from src.interfaces.cli.daily_commands import daily

    return CliRunner().invoke(daily, list(args))


def test_parse_order_keeps_plain_gameplay_and_adds_gigante() -> None:
    from src.interfaces.cli.daily_commands import parse_order

    assert parse_order("preparar a gameplay gigante") == ("gigante", (), {})
    assert parse_order("Preparar a gameplay gigante.")[0] == "gigante"
    assert parse_order("preparar a gameplay") == ("media", ("gameplay",), {})


def test_cli_validates_partes_and_alvo(cli_env) -> None:
    missing = _invoke("preparar a gameplay gigante")
    assert missing.exit_code != 0 and "--partes" in missing.output
    low = _invoke("preparar a gameplay gigante", "--partes", "x", "--alvo-min", "19")
    assert low.exit_code != 0 and "20 e 75" in low.output
    high = _invoke("preparar a gameplay gigante", "--partes", "x", "--alvo-min", "90")
    assert high.exit_code != 0 and "20 e 75" in high.output
    stray = _invoke("preparar a gameplay", "--partes", "x")
    assert stray.exit_code != 0 and "gigante" in stray.output


def test_cli_pending_part_warns_and_returns_aguardando_vod(cli_env, monkeypatch) -> None:
    _session(cli_env, "2026-12-04-1", LIVE_A, seconds=None)
    from src.application.services import daily_vod

    def unavailable(*_a, **_k):
        raise VodUnavailable("VOD ainda não disponível em HD: post_live")

    monkeypatch.setattr(daily_vod, "fetch_own_vod", unavailable)
    result = _invoke("preparar a gameplay gigante", "--partes", "2026-12-04-1")
    assert result.exit_code == 0, result.output
    assert "AGUARDANDO_VOD" in result.output and "ficou de fora" in result.output
    assert "post_live" in result.output


def test_order_never_calls_remote_write_methods(cli_env, monkeypatch) -> None:
    """CA-06: the whole order runs with every remote-write entry point booby-trapped."""
    from src.application.services import daily_publication
    from src.interfaces.cli import daily_commands

    _session(cli_env, "2026-12-04-1", LIVE_A, seconds=30)
    _session(cli_env, "2026-12-04-2", LIVE_B, seconds=None)  # needs a (read-only) VOD fetch
    reads: list[str] = []

    class SpyClient:
        def __getattr__(self, name):
            if not name.startswith(("get_", "list_")):
                raise AssertionError(f"remote write attempted: {name}")

            async def call(*_a, **_k):
                reads.append(name)
                if name == "get_authenticated_channel":
                    return type("Channel", (), {"youtube_channel_id": CHANNEL})()
                return [{"broadcast_id": LIVE_B}]

            return call

    async def read_client():
        return SpyClient()

    class Trap:
        def __init__(self, *_a, **_k):
            raise AssertionError("publication object created by the gigante order")

    monkeypatch.setattr(daily_commands, "_read_client", read_client)
    monkeypatch.setattr(daily_publication, "DailyPublication", Trap)
    monkeypatch.setattr(daily_commands, "_publication", Trap)
    from src.application.services import daily_vod

    def unavailable(live_id, session_dir, *, verify_owner, **_k):
        assert verify_owner(live_id)  # exercises the read-only ownership check
        raise VodUnavailable("truncado")

    monkeypatch.setattr(daily_vod, "fetch_own_vod", unavailable)

    def fake_render(segments, work_dir, **_k):
        work_dir.mkdir(parents=True, exist_ok=True)
        video = work_dir / "gigante-fake.mp4"
        video.write_bytes(b"x")
        return {
            "path": str(video),
            "sha256": "ab" * 32,
            "final_reused": False,
            "reused_units": 0,
            "rendered_units": 1,
            "probe": {"duration_seconds": 3000.0, "width": 320, "height": 240, "has_audio": True},
        }

    def rows(source, *_a, **_k):
        return [
            {
                "start": 10.0 + i * 100,
                "end": 10.0 + i * 100 + 20,
                "score": 0.5,
                "source_sha256": source["sha256"],
                "source_path": source["path"],
                "session_id": source["session_id"],
                "reason": "atividade de cena e áudio medida",
            }
            for i in range(25)
        ]

    monkeypatch.setattr(gig, "render_multi_source", fake_render)
    monkeypatch.setattr(gig, "score_part", rows)
    # the real CLI range is 2700 s; one 30 s source cannot reach it, so lift the floor only here
    original = gig.prepare_gameplay_gigante
    monkeypatch.setattr(
        gig,
        "prepare_gameplay_gigante",
        lambda *a, **k: original(*a, **{**k, "min_seconds": 10.0, "max_seconds": 9000.0}),
    )
    result = _invoke("preparar a gameplay gigante", "--partes", "2026-12-04-1,2026-12-04-2")
    assert result.exit_code == 0, result.output
    assert "READY_FOR_REVIEW" in result.output and "Parte 2" in result.output
    assert reads == ["get_authenticated_channel", "list_live_broadcasts"]


def test_gigante_module_has_no_publication_or_youtube_write_dependency() -> None:
    source = inspect.getsource(gig)
    for forbidden in (
        "daily_publication",
        "publication_schedule",
        "YouTubeClient",
        "videos().update",
        "set_thumbnail",
        "publish_candidate",
        "update_video",
    ):
        assert forbidden not in source


def test_combat_activity_prefers_impulsive_loud_windows_over_talk():
    from src.application.services.daily_gameplay_gigante import combat_activity

    shots = {"crest_db": 26.0, "peak_db": -5.0, "scene_score": 0.2}
    talk = {"crest_db": 14.0, "peak_db": -12.0, "scene_score": 0.0}
    quiet = {}
    assert combat_activity(shots) > combat_activity(talk) >= combat_activity(quiet) == 0.0
    assert 0.0 <= combat_activity(shots) <= 1.0


def test_acquire_source_blocks_below_floor_and_unverified_native(monkeypatch, tmp_path):
    source = {"width": 1280, "height": 720, "has_audio": True}
    monkeypatch.setattr(gig, "_local_source", lambda *_a: source)
    other = DailySessionStore(tmp_path / "other", CHANNEL)
    berto = DailySessionStore(tmp_path / "berto", "UC6nfEaEIdeBvJzt_jTfE0Dw")
    monkeypatch.setattr(DailySessionStore, "load", lambda *_a: {"live_id": LIVE_A})
    assert gig._acquire_source(other, "s1", None)[0] is None
    source.update(width=1920, height=1080)
    assert gig._acquire_source(other, "s1", None)[0] is not None
    source.pop("has_audio")
    assert gig._acquire_source(other, "s1", None)[0] is None

    def forbidden(*_a, **_kw):
        raise AssertionError("Berto must stop before acquiring any source")

    monkeypatch.setattr(gig, "_local_source", forbidden)
    result, reason = gig._acquire_source(berto, "s1", forbidden)
    assert result is None and "nativa" in reason
