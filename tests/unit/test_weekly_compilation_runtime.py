from datetime import UTC, datetime

import pytest

from src.application.services import daily_gameplay_gigante as gig
from src.application.services import weekly_compilation_runtime as weekly
from src.application.services.daily_session_store import DailySessionError, DailySessionStore


@pytest.fixture
def week(tmp_path, monkeypatch):
    store = DailySessionStore(tmp_path / "live_sessions", weekly.BERTO_CHANNEL)
    for sid, live_id, day in [("sunday", "aaaaaaaaaaa", 6), ("thursday", "bbbbbbbbbbb", 10)]:
        directory = store.directory(sid)
        directory.mkdir(parents=True)
        source = directory / "source.mp4"
        source.write_bytes(sid.encode())
        (directory / "export.txt").write_text("Original format receipt: 1920x1080, 60 fps")
        store.save(
            {
                "session_id": sid,
                "channel_id": store.channel_id,
                "live_id": live_id,
                "date": f"2026-12-{day:02}",
                "ended_at": f"2026-12-{day:02}T18:00:00+00:00",
                "phase": "LIVE_FINISHED",
                "status": "LIVE_FINISHED",
                "context": {"game": "Arma Reforger"},
                "source": {"path": str(source), "sha256": weekly._sha(source)},
            }
        )

    def media(path):
        return {
            "path": str(path),
            "sha256": weekly._sha(path),
            "width": 1920,
            "height": 1080,
            "fps": 60,
            "has_audio": True,
            "duration_seconds": 1000.0 if path.name == "source.mp4" else float(path.read_text()),
        }

    monkeypatch.setattr(weekly, "_actual_media", media)
    monkeypatch.setattr(
        weekly,
        "datetime",
        type("Clock", (), {"now": staticmethod(lambda *_: datetime(2026, 12, 13, 12, tzinfo=UTC))}),
    )
    return store


def review(store, sid, *, owner_confirmed=True):
    return weekly.record_weekly_source_review(
        store,
        sid,
        provenance_path=store.directory(sid) / "export.txt",
        capture_kind="official_export",
        format_reference="Export original format receipt",
        segments=[{"start": 0, "end": 900, "reason": "Reviewed sequence and audio"}],
        owner_confirmed=owner_confirmed,
    )


def fake_render(segments, work_dir, **kwargs):
    work_dir.mkdir(parents=True)
    file = work_dir / "master.mp4"
    file.write_text(str(sum(r["end"] - r["start"] for r in segments)))
    return {"path": str(file), "sha256": weekly._sha(file), "probe": weekly._actual_media(file)}


def test_entrypoint_missing_review_never_downloads_or_renders(week):
    def forbidden(*args, **kwargs):
        raise AssertionError("unsafe acquisition or render")

    result = gig.prepare_gameplay_gigante(week, ["sunday"], fetch_vod=forbidden, renderer=forbidden)
    assert result["status"] == "MISSING_SOURCE_REVIEW"
    assert not (week.root / ".weekly-compilations").exists()


def test_review_requires_explicit_owner_and_checks_bytes(week):
    with pytest.raises(DailySessionError):
        review(week, "sunday", owner_confirmed=False)
    review(week, "sunday")
    (week.directory("sunday") / "source.mp4").write_bytes(b"changed")
    assert gig.prepare_gameplay_gigante(week, ["sunday"])["status"] == "MISSING_SOURCE_REVIEW"


def test_actual_entrypoint_reserves_split_and_rerun_no_duplicate(week):
    review(week, "sunday")
    review(week, "thursday")
    first = gig.prepare_gameplay_gigante(
        week, ["sunday", "thursday"], weekly_mode="split", renderer=fake_render
    )
    assert first["status"] == "READY_FOR_REVIEW"
    ids = [row["session_id"] for row in first["results"]]
    assert len(set(ids)) == 2
    second = gig.prepare_gameplay_gigante(
        week, ["sunday"], weekly_mode="split", renderer=fake_render
    )
    assert [row["session_id"] for row in second["results"]] == ids
    assert all(row["reused"] for row in second["results"])
    assert len(list((week.root / ".weekly-compilations").glob("*.json"))) == 1
    assert len([s for s in week.all() if s.get("compilation")]) == 2
    conflict = gig.prepare_gameplay_gigante(
        week, ["thursday"], weekly_mode="single", renderer=fake_render
    )
    assert conflict["status"] == "RESERVATION_CONFLICT"


def test_week_open_no_reservation(week):
    result = weekly.execute_weekly(week, ["sunday"], now=datetime(2026, 12, 12, 20, tzinfo=UTC))
    assert result["status"] == "WAITING_WEEK_CLOSE"
    assert not (week.root / ".weekly-compilations").exists()


def test_missing_provenance_artifact_blocks(week):
    review(week, "sunday")
    (week.directory("sunday") / "export.txt").unlink()
    assert gig.prepare_gameplay_gigante(week, ["sunday"])["status"] == "MISSING_SOURCE_REVIEW"


def test_concurrent_entrypoint_creates_single_compilation(week):
    from concurrent.futures import ThreadPoolExecutor

    review(week, "sunday")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _: gig.prepare_gameplay_gigante(week, ["sunday"], renderer=fake_render),
                [0, 1],
            )
        )
    assert {r["status"] for r in results} == {"READY_FOR_REVIEW"}
    assert len({r["results"][0]["session_id"] for r in results}) == 1
    assert sum(bool(r["results"][0]["reused"]) for r in results) == 1


def test_untrusted_flags_are_not_a_source_review(week):
    from src.application.services.daily_session_store import write_json

    write_json(
        week.directory("sunday") / weekly.REVIEW_FILE,
        dict.fromkeys(
            (
                "owner_verified",
                "native_verified",
                "decode_verified",
                "audio_verified",
                "editorial_reviewed",
            ),
            True,
        ),
    )
    assert gig.prepare_gameplay_gigante(week, ["sunday"])["status"] == "MISSING_SOURCE_REVIEW"


def test_legacy_compilation_requires_manual_reconciliation(week):
    review(week, "sunday")
    week.save(
        {
            "session_id": "compilacao-old",
            "channel_id": week.channel_id,
            "phase": "POST_PROCESSING",
            "live_id": "aaaaaaaaaaa",
            "compilation": {"kind": "gameplay_gigante", "parts": ["sunday"]},
        }
    )
    result = gig.prepare_gameplay_gigante(week, ["sunday"], renderer=fake_render)
    assert result["status"] == "LEGACY_COMPILATION_RECONCILIATION_REQUIRED"
    assert not list((week.root / ".weekly-compilations").glob("*.json"))


def test_receipt_must_be_bound_to_session(week):
    review(week, "sunday")
    state = week.load("sunday")
    state.pop("weekly_source_review_sha256")
    week.save(state)
    assert gig.prepare_gameplay_gigante(week, ["sunday"])["status"] == "MISSING_SOURCE_REVIEW"


def test_cli_weekly_mode_no_legacy_60_min_default(week, monkeypatch):
    from click.testing import CliRunner

    from src.interfaces.cli.daily_commands import daily

    monkeypatch.setenv("STORAGE_PATH", str(week.root.parent))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", weekly.BERTO_CHANNEL)
    calls = []

    def fake_execute(store, ids, **kwargs):
        calls.append((store.channel_id, ids, kwargs))
        return {"status": "MISSING_SOURCE_REVIEW"}

    monkeypatch.setattr(weekly, "execute_weekly", fake_execute)
    result = CliRunner().invoke(
        daily, ["preparar a gameplay gigante", "--partes", "sunday", "--weekly-mode", "split"]
    )
    assert result.exit_code == 0, result.output
    assert calls[0][0:2] == (weekly.BERTO_CHANNEL, ["sunday"])
    assert calls[0][2]["weekly_mode"] == "split"
    assert calls[0][2]["target_minutes"] is None
    invalid = CliRunner().invoke(
        daily, ["preparar a gameplay gigante", "--partes", "sunday", "--alvo-min", "60"]
    )
    assert invalid.exit_code != 0 and "15 e 25" in invalid.output


def test_cli_weekly_mode_rejected_on_other_orders(week, monkeypatch):
    from click.testing import CliRunner

    from src.interfaces.cli.daily_commands import daily

    monkeypatch.setenv("STORAGE_PATH", str(week.root.parent))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", weekly.BERTO_CHANNEL)
    result = CliRunner().invoke(daily, ["status", "--weekly-mode", "split"])
    assert result.exit_code != 0 and "somente" in result.output


def test_review_cli_binds_exact_session_and_hash(week, monkeypatch):
    import json

    from click.testing import CliRunner

    from src.interfaces.cli.main import cli

    monkeypatch.setenv("STORAGE_PATH", str(week.root.parent))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", weekly.BERTO_CHANNEL)
    state = week.load("sunday")
    doc = week.directory("sunday") / "review-input.json"
    data = {
        "session_id": "sunday",
        "live_id": state["live_id"],
        "source_sha256": state["source"]["sha256"],
        "segments": [{"start": 0, "end": 120, "reason": "synthetic test selection"}],
    }
    doc.write_text(json.dumps(data))
    args = [
        "registrar-revisao-semanal",
        "sunday",
        "--review",
        str(doc),
        "--provenance",
        str(doc.parent / "export.txt"),
        "--capture-kind",
        "official_export",
        "--format-reference",
        "synthetic original format fixture",
    ]
    runner = CliRunner()
    assert runner.invoke(cli, args).exit_code != 0
    assert not (doc.parent / weekly.REVIEW_FILE).exists()
    data["source_sha256"] = "0" * 64
    doc.write_text(json.dumps(data))
    assert runner.invoke(cli, [*args, "--owner-confirmed"]).exit_code != 0
    assert not (doc.parent / weekly.REVIEW_FILE).exists()
    data["source_sha256"] = state["source"]["sha256"]
    doc.write_text(json.dumps(data))
    result = runner.invoke(cli, [*args, "--owner-confirmed"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["provenance"] == "owner_attested_not_independently_proven"
    assert week.load("sunday")["weekly_source_review_sha256"]
    assert (
        gig.prepare_gameplay_gigante(week, ["sunday"], renderer=fake_render)["status"]
        == "INSUFFICIENT_EVIDENCE"
    )
    with pytest.raises(DailySessionError, match="quality reason"):
        gig.prepare_gameplay_gigante(
            week, ["sunday"], minimum_reviewed_seconds=120, renderer=fake_render
        )
    result = gig.prepare_gameplay_gigante(
        week,
        ["sunday"],
        minimum_reviewed_seconds=120,
        quality_minimum_reason="Synthetic test: only reviewed material",
        renderer=fake_render,
    )
    assert result["status"] == "READY_FOR_REVIEW"
    reservation = next((week.root / ".weekly-compilations").glob("*.json"))
    assert (
        json.loads(reservation.read_text())["editorial_minimum"]["minimum_reviewed_seconds"] == 120
    )
    assert (
        gig.prepare_gameplay_gigante(
            week,
            ["sunday"],
            minimum_reviewed_seconds=100,
            quality_minimum_reason="Synthetic alternate decision",
            renderer=fake_render,
        )["status"]
        == "RESERVATION_CONFLICT"
    )


def test_cli_weekly_editorial_minimum_forwarding(week, monkeypatch):
    from click.testing import CliRunner

    from src.interfaces.cli.main import cli

    monkeypatch.setenv("STORAGE_PATH", str(week.root.parent))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", weekly.BERTO_CHANNEL)
    calls = []

    def fake_execute(store, ids, **kwargs):
        calls.append(kwargs)
        return {"status": "MISSING_SOURCE_REVIEW"}

    monkeypatch.setattr(weekly, "execute_weekly", fake_execute)
    args = [
        "daily",
        "preparar a gameplay gigante",
        "--partes",
        "sunday",
        "--minimum-reviewed-seconds",
        "120",
        "--quality-minimum-reason",
        "reviewed only",
    ]
    result = CliRunner().invoke(cli, args)
    assert result.exit_code == 0, result.output
    assert calls[0]["minimum_reviewed_seconds"] == 120
    assert calls[0]["quality_minimum_reason"] == "reviewed only"
    assert CliRunner().invoke(cli, [*args[:-4], "--minimum-reviewed-seconds", "0"]).exit_code != 0
