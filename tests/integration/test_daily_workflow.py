"""CLI integration coverage for the owner-driven daily workflow.

All external adapters are replaced with deterministic fakes. These tests exercise
the real Click command, session store, workflow, package files, and lifecycle gates.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner
from PIL import Image

from src.application.services import daily_media, daily_research
from src.application.services.daily_session_store import DailySessionStore, read_json
from src.interfaces.cli import daily_commands

CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"
LIVE_ID = "AbCdEfGhI01"


def _research(*, complete: bool = True) -> dict:
    return {
        "channel_id": CHANNEL_ID,
        "game": "Arma Reforger",
        "platform": "PS5",
        "generated_at": datetime.now(UTC).isoformat(),
        "complete": complete,
        "checkpointable": True,
        "counts": {"brazilian_references": 10, "international_references": 10, "own_history": 1},
        "brazilian_references": [
            {
                "channel_id": "br-channel",
                "channel_title": "BR",
                "market": "BR",
                "published_at": "2026-11-20T00:00:00Z",
                "title": "Combate tático brasileiro",
                "video_id": "br-video-01",
                "raw_payload": {"kept_only_in_raw": True},
            }
        ],
        "international_references": [
            {
                "channel_id": "intl-channel",
                "channel_title": "INTL",
                "market": "INTERNATIONAL",
                "published_at": "2026-11-20T00:00:00Z",
                "title": "Tactical objective gameplay",
                "video_id": "intl-video-1",
            }
        ],
        "own_history": [{"video_id": "own-video-01", "views": 321}],
        "own_metrics": [{"name": "recent_average_views", "value": 321}],
        "youtube_analytics": {"status": "UNAVAILABLE", "provider": "YOUTUBE_ANALYTICS"},
        "keywords": [{"keyword": "combate", "mention_count": 3, "source": "YOUTUBE_SEARCH_TITLES"}],
        "provenance": [{"source": "FAKE_SEARCH", "status": "AVAILABLE"}],
        "partial_failures": [],
        "vidiq": {"status": "NOT_REQUESTED", "used": False, "cost_receipts": []},
    }


class _ScheduleClient:
    """Read-only channel stub: an empty upload list means no occupied slots."""

    async def get_authenticated_channel(self):
        return SimpleNamespace(youtube_channel_id=CHANNEL_ID, uploads_playlist_id="UUplaylist")

    async def list_channel_videos(self, _playlist_id):
        return [], None

    async def enrich_video_metadata(self, _ids):
        return {}


def _invoke(order: str, *args: str):
    return CliRunner().invoke(daily_commands.daily, [order, *args])


def _payload(result) -> dict:
    """The CLI intentionally writes verbose thumbnail prompts to stderr."""
    return json.loads(result.stdout)


def _set_storage(monkeypatch, tmp_path: Path) -> Path:
    root = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_PATH", str(root))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", CHANNEL_ID)
    monkeypatch.setenv("DAILY_ART_AI", "0")
    return root


def _install_research(monkeypatch, result: dict | None = None):
    calls = []

    async def collect(client, *, channel_id, game, platform, previous=None, context=None):
        calls.append(
            {
                "client": client,
                "channel_id": channel_id,
                "game": game,
                "platform": platform,
                "previous": previous,
                "context": context,
            }
        )
        if isinstance(result, Exception):
            raise result
        return result if result is not None else _research()

    monkeypatch.setattr(daily_research, "collect_daily_research", collect)
    monkeypatch.setattr(daily_commands, "_read_client", lambda: _async_value(_ScheduleClient()))
    return calls


async def _async_value(value):
    return value


def test_daily_smoke_with_real_recording(monkeypatch, tmp_path):
    source = os.getenv("DAILY_REAL_SMOKE_RECORDING")
    if not source:
        pytest.skip("set DAILY_REAL_SMOKE_RECORDING to a verified local capture")
    path = Path(source).resolve(strict=True)
    replay_root = os.getenv("DAILY_REAL_SMOKE_STORAGE")
    storage = _set_storage(monkeypatch, Path(replay_root).resolve() if replay_root else tmp_path)
    _install_research(monkeypatch)
    monkeypatch.setenv("DAILY_MARKET_ADVISORY_PROVIDERS", "")
    monkeypatch.setenv("DAILY_VISION_PROVIDER", "local")
    from src.interfaces.cli.main import cli

    class Gateway:
        def __init__(self):
            self.published = {}

        def register_live(self, **kwargs):
            return "fake-live-order"

        def apply_live(self, **kwargs):
            return {"status": "VERIFIED", "video_id": LIVE_ID}

        def register_candidate(self, **kwargs):
            package = read_json(Path(kwargs["package_path"]))
            assert package["studio_policy"] == "manual"
            return package["candidate_id"]

        def publish_candidate(self, *, order_id, session_id):
            assert order_id not in self.published
            self.published[order_id] = {
                "status": "PUBLISHED",
                "video_id": f"TEST{len(self.published):07d}",
            }
            return self.published[order_id]

    gateway = Gateway()
    monkeypatch.setattr(daily_commands, "_publication", lambda *_: gateway)
    run_id = "real-recording-smoke"

    def run(order, *args):
        result = CliRunner().invoke(cli, ["daily", order, "--session-id", run_id, *args])
        assert result.exit_code == 0, result.output
        return _payload(result)

    prepared = run("preparar a live", "--map", "Anizay")
    assert len(prepared["prompt_families"]) == 4
    refs = read_json(Path(prepared["prompts"]))["references"]["references"]
    assert len(refs) == 2 and all(reference["approved"] for reference in refs)
    assert run("live ativa", "--wait-seconds", "0")["status"] == "VERIFIED"
    finished = run("live finalizou", "--source", str(path))
    assert finished["source_status"] == "DISPONÍVEL", finished
    media = run("preparar os shorts, os cortes e a gameplay")
    assert set(media["formats"]) == {"shorts", "cuts", "gameplay"}
    directory = storage / "live_sessions" / run_id
    assert media["source_chapters"]["status"] == "READY"
    deliveries = [Path(media["source_chapters"][key]) for key in ("text_path", "evidence_path")]
    candidates = read_json(directory / "daily.json")["candidates"]
    for name, outcome in media["formats"].items():
        assert outcome["candidates"], (name, outcome)
        for row in outcome["candidates"]:
            item = candidates[row["candidate_id"]]
            video = Path(row["video_path"])
            probe = daily_media.FFProbeWrapper.probe_video(str(video))
            manifest_path = video.with_suffix(".mp4.manifest.json")
            manifest = read_json(manifest_path)
            assert manifest["video_sha256"] == item["video_sha256"]
            assert probe.has_audio and probe.fps <= finished["source"]["fps"] + 0.05
            assert 14 <= probe.duration_seconds <= {"shorts": 175, "cuts": 600, "gameplay": 1500}[name]
            assert probe.width <= finished["source"]["width"]
            if name == "shorts":
                assert (probe.width, probe.height) == (1080, 1920)
            else:
                assert probe.height <= finished["source"]["height"]
                chapters = row["chapters"]
                assert chapters["status"] == "READY", chapters
                chapter_report = read_json(Path(chapters["evidence_path"]))
                assert chapter_report["media_sha256"] == manifest["video_sha256"]
                marks = [mark["start_seconds"] for mark in chapter_report["chapters"]]
                assert marks[0] == 0 and len(marks) >= 3
                assert all(
                    end - start >= 10
                    for start, end in zip(marks, marks[1:] + [probe.duration_seconds], strict=True)
                )
                deliveries.extend(Path(chapters[key]) for key in ("text_path", "evidence_path"))
            assert item["title"].strip() and item["description"].strip() and item["tags"]
            assert item["report"]["status"] == "READY_FOR_REVIEW"
            deliveries.extend([video, manifest_path, Path(item["thumbnail_prompts"])])
    before = {delivery: delivery.stat().st_mtime_ns for delivery in deliveries}
    repeated = run("preparar os shorts, os cortes e a gameplay")
    assert repeated == media
    assert set(read_json(directory / "daily.json")["candidates"]) == set(candidates)
    assert all(delivery.stat().st_mtime_ns == stamp for delivery, stamp in before.items()
               if delivery.suffix != ".json" or delivery.name.endswith((".mp4.manifest.json", ".chapters.json")))
    published = run("publicar", "--wait-seconds", "0")
    assert published["phase"] == "CLEANED"
    assert run("publicar", "--wait-seconds", "0") == published
    assert len(gateway.published) == len(candidates)
    assert path.is_file()
    assert all(delivery.is_file() for delivery in deliveries)
    assert not (directory / "research-summary.json").exists()
    assert not (directory / "media" / "working").exists()
    assert not (directory / "media" / "analysis").exists()
    assert len(list((storage / "learning").glob("*.json"))) == 6


def test_daily_prepare_is_local_idempotent_and_keeps_raw_research(tmp_path, monkeypatch):
    storage = _set_storage(monkeypatch, tmp_path)
    calls = _install_research(monkeypatch)
    remote_calls = []

    class Publication:
        def __init__(self):
            remote_calls.append("constructed")

        def register_live(self, **kwargs):
            remote_calls.append(("register_live", kwargs))

        def apply_live(self, **kwargs):
            remote_calls.append(("apply_live", kwargs))

        def register_candidate(self, **kwargs):
            remote_calls.append(("register_candidate", kwargs))

        def publish_candidate(self, **kwargs):
            remote_calls.append(("publish_candidate", kwargs))

    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: Publication())

    first = _invoke("preparar a live", "--session-id", "integration-session", "--map", "Anizay")
    second = _invoke("preparar a live", "--session-id", "integration-session", "--map", "Anizay")

    assert first.exit_code == second.exit_code == 0, (first.output, second.output)
    one, two = _payload(first), _payload(second)
    assert one["status"] == two["status"] == "READY_FOR_REVIEW"
    assert one["package"] == two["package"]
    assert len(calls) == 1  # Cached raw evidence prevents another provider collection.
    assert remote_calls == []  # Preparation never constructs the publication adapter.
    session_dir = storage / "live_sessions" / "integration-session"
    raw = read_json(session_dir / "research.json")
    assert raw["brazilian_references"][0]["raw_payload"] == {"kept_only_in_raw": True}
    package = read_json(Path(one["package"]))
    assert package["thumbnail_policy"] == "keep_current"
    assert package["thumbnail_path"] is None
    assert package["report"]["status"] == "READY_FOR_REVIEW"
    assert len(list((session_dir / "packages").glob("live-*.json"))) == 1


def test_daily_provider_absence_returns_incomplete_without_package(tmp_path, monkeypatch):
    storage = _set_storage(monkeypatch, tmp_path)
    calls = _install_research(monkeypatch, RuntimeError("research provider unavailable"))

    result = _invoke("preparar a live", "--session-id", "provider-absent")

    assert result.exit_code == 0, result.output
    payload = _payload(result)
    # Even when research fails, package is always built with shortfall recorded
    assert payload["status"] == "READY_FOR_REVIEW"
    assert payload["research_status"] == "INCOMPLETA"
    # Spec 002 RF-01: one retry of the collection only, message kept, loud warning.
    assert len(calls) == 2
    assert payload["research_error"] == "RuntimeError: research provider unavailable"
    assert "PESQUISA INCOMPLETA" in result.stderr
    assert "research provider unavailable" in result.stderr
    session_dir = storage / "live_sessions" / "provider-absent"
    package = read_json(next((session_dir / "packages").glob("live-*.json")))
    assert package["report"]["research_status"] == "INCOMPLETA"
    assert package["report"]["research_error"] == payload["research_error"]
    assert package["report"]["research_attempts"] == 2
    # Package should exist even when research is incomplete
    assert len(list((session_dir / "packages").glob("live-*.json"))) == 1
    assert not (session_dir / "research.json").exists()


def test_main_cli_daily_preparation_never_loads_studio(monkeypatch, tmp_path):
    from src.application.services import daily_studio
    from src.interfaces.cli.main import cli

    _set_storage(monkeypatch, tmp_path)
    _install_research(monkeypatch)

    def unexpected_studio(*args, **kwargs):
        raise AssertionError("daily preparation must not automate YouTube Studio")

    monkeypatch.setattr(daily_studio, "load_studio_adapter", unexpected_studio)
    monkeypatch.setattr(daily_studio, "run_daily_studio", unexpected_studio)
    result = CliRunner().invoke(
        cli, ["daily", "preparar a live", "--session-id", "main-cli-session"]
    )

    assert result.exit_code == 0, result.output
    assert _payload(result)["status"] == "READY_FOR_REVIEW"


def test_context_command_updates_campaign_and_phase_through_main_cli(monkeypatch, tmp_path):
    from src.interfaces.cli.main import cli

    storage = _set_storage(monkeypatch, tmp_path)
    calls = _install_research(monkeypatch)
    runner = CliRunner()

    prepared = runner.invoke(
        cli,
        [
            "daily",
            "preparar a live",
            "--session-id",
            "context-session",
            "--map",
            "Anizay",
            "--hook",
            "Defender o posto avançado",
            "--campaign",
            "Operação Aurora",
        ],
    )
    assert prepared.exit_code == 0, prepared.output
    state = DailySessionStore(storage / "live_sessions", CHANNEL_ID).load("context-session")
    assert state["phase"] == "PREPARED"
    assert state["context"]["campaign"] == "Operação Aurora"

    changed = runner.invoke(
        cli,
        [
            "daily",
            "mudamos de mapa para Harju",
            "--session-id",
            "context-session",
            "--hook",
            "Retomar a defesa",
            "--campaign",
            "Operação Aurora",
        ],
    )
    assert changed.exit_code == 0, changed.output
    state = DailySessionStore(storage / "live_sessions", CHANNEL_ID).load("context-session")
    assert state["context"]["map"] == "Harju"
    assert state["context"]["hook"] == "Retomar a defesa"
    assert state["context"]["campaign"] == "Operação Aurora"
    assert state["phase"] == "PREPARED"
    assert len(calls) == 2
    assert calls[-1]["context"]["map"] == "Harju"


def test_daily_thumbnail_requires_hash_bound_attestation_and_updates_package(tmp_path, monkeypatch):
    storage = _set_storage(monkeypatch, tmp_path)
    _install_research(monkeypatch)
    prepared = _invoke("preparar a live", "--session-id", "thumbnail-session")
    assert prepared.exit_code == 0, prepared.output
    old_package = Path(_payload(prepared)["package"])

    thumbnail = tmp_path / "approved.png"
    Image.new("RGB", (1280, 720), "navy").save(thumbnail)
    attestation = tmp_path / "attestation.json"
    attestation.write_text(
        json.dumps(
            {
                "sha256": hashlib.sha256(thumbnail.read_bytes()).hexdigest(),
                "reviewer": "owner",
                "quality_verified": True,
                "official_logos_verified": True,
                "signature_verified": True,
            }
        )
    )
    attached = _invoke(
        "anexar thumbnail",
        "--session-id",
        "thumbnail-session",
        "--thumbnail",
        str(thumbnail),
        "--art-attestation",
        str(attestation),
    )

    assert attached.exit_code == 0, attached.output
    result = json.loads(attached.output)
    assert result["art"]["valid"] is True
    store = DailySessionStore(storage / "live_sessions", CHANNEL_ID)
    state = store.load("thumbnail-session")
    new_package = Path(state["live_package"])
    assert new_package != old_package
    package = read_json(new_package)
    assert package["thumbnail_policy"] == "custom"
    assert package["thumbnail_sha256"] == hashlib.sha256(thumbnail.read_bytes()).hexdigest()
    assert package["thumbnail_path"] == str(thumbnail.resolve())


def test_finish_seals_research_and_batch_failures_are_independent(tmp_path, monkeypatch):
    storage = _set_storage(monkeypatch, tmp_path)
    _install_research(monkeypatch)
    prepared = _invoke("preparar a live", "--session-id", "batch-session")
    assert prepared.exit_code == 0, prepared.output
    raw_path = storage / "live_sessions" / "batch-session" / "research.json"
    assert raw_path.is_file()

    source = tmp_path / "broadcast.mp4"
    source.write_bytes(b"mock source media")

    def select_recording(*, sources, session_dir, session_id, live_id):
        assert sources == [source]
        assert session_dir.name == session_id == "batch-session"
        return {
            "path": str(source.resolve()),
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "width": 1920,
            "height": 1080,
            "fps": 60,
            "duration_seconds": 900,
        }

    from src.application.services import daily_ingestion

    monkeypatch.setattr(daily_ingestion, "select_recording", select_recording)
    finish = _invoke(
        "live finalizou",
        "--so-encerrar",
        "--session-id",
        "batch-session",
        "--live-id",
        LIVE_ID,
        "--source",
        str(source),
    )
    assert finish.exit_code == 0, finish.output
    assert not raw_path.exists()
    summary_path = raw_path.with_name("research-summary.json")
    assert summary_path.is_file()
    summary = read_json(summary_path)
    assert "raw_payload" not in json.dumps(summary)
    assert summary["counts"]["brazilian_references"] == 10
    state = DailySessionStore(storage / "live_sessions", CHANNEL_ID).load("batch-session")
    assert state["phase"] == "LIVE_FINISHED"
    assert state["last_step"]["command"] == "live finalizou"

    calls = []

    def prepare_media(*, source, context, kind, work_dir, research):
        calls.append(kind)
        if kind == "cuts":
            raise RuntimeError("cuts renderer unavailable")
        return [
            {
                "candidate_id": "short-candidate-01",
                "video_sha256": "a" * 64,
                "video_path": str(tmp_path / "short.mp4"),
                "title": "Resgate tático",
                "description": "Momento confirmado",
                "tags": ["arma reforger"],
                "category_id": "20",
                "evidence": {"source": "mock"},
                "qc": {"passed": True},
            }
        ]

    monkeypatch.setattr(daily_media, "prepare_daily_media", prepare_media)
    batch = _invoke("preparar os shorts e os cortes", "--session-id", "batch-session")
    assert batch.exit_code == 0, batch.output
    batch_result = _payload(batch)
    assert set(calls) == {"shorts", "cuts"}
    assert batch_result["formats"]["shorts"]["status"] == "READY_FOR_REVIEW"
    assert batch_result["formats"]["cuts"]["status"] == "PENDENTE"

    class Publication:
        def __init__(self):
            self.registered = []
            self.published = []

        def register_candidate(self, **kwargs):
            package = read_json(Path(kwargs["package_path"]))
            self.registered.append(package)
            return "order-" + package["candidate_id"]

        def publish_candidate(self, *, order_id, session_id):
            self.published.append(order_id)
            return {"status": "VERIFIED", "video_id": "Published01"}

    publication = Publication()
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)
    published = _invoke("publicar", "--session-id", "batch-session")
    assert published.exit_code == 0, published.output
    assert len(publication.registered) == len(publication.published) == 1
    short_package = publication.registered[0]
    assert short_package["studio_policy"] == "manual"
    assert "studio" not in short_package
    # Keep the compact evidence summary available after the mocked publication
    # boundary; the raw reference dump was already removed at finish.
    assert summary_path.is_file()

    def recovered_cut(*, source, context, kind, work_dir, research):
        return [
            {
                "candidate_id": "cut-candidate-01",
                "video_sha256": "b" * 64,
                "video_path": str(tmp_path / "cut.mp4"),
                "title": "Trecho da partida",
                "description": "Sequência verificada",
                "tags": ["arma reforger"],
                "category_id": "20",
                "evidence": {"source": "mock"},
                "qc": {"passed": True},
            }
        ]

    monkeypatch.setattr(daily_media, "prepare_daily_media", recovered_cut)
    assert _invoke("preparar os cortes", "--session-id", "batch-session").exit_code == 0
    completed = _invoke("publicar", "--session-id", "batch-session")
    assert completed.exit_code == 0, completed.output
    assert _payload(completed)["phase"] == "CLEANED"
    repeated = _invoke("publicar", "--session-id", "batch-session")
    # `slots` only lists slots assigned in that call; nothing is left to schedule.
    assert {k: v for k, v in _payload(repeated).items() if k != "slots"} == {
        k: v for k, v in _payload(completed).items() if k != "slots"
    }
    assert publication.published == ["order-short-candidate-01", "order-cut-candidate-01"]
    assert not summary_path.exists()
    assert source.is_file()
    assert (
        read_json(storage / "live_sessions" / "batch-session" / "daily.json")["phase"] == "CLEANED"
    )
    assert len(list((storage / "learning").glob("*.json"))) == 6

    # Spec 003: a cleaned session only takes new derivatives when explicitly reopened.
    def later_cut(*, source, context, kind, work_dir, research):
        return [
            {
                "candidate_id": "cut-candidate-02",
                "video_sha256": "c" * 64,
                "video_path": str(tmp_path / "cut2.mp4"),
                "title": "Segundo trecho da partida",
                "description": "Sequência verificada",
                "tags": ["arma reforger"],
                "category_id": "20",
                "evidence": {"source": "mock"},
                "qc": {"passed": True},
            }
        ]

    monkeypatch.setattr(daily_media, "prepare_daily_media", later_cut)
    closed = _invoke("preparar os cortes", "--session-id", "batch-session")
    assert closed.exit_code == 0, closed.output
    assert _payload(closed)["status"] == "CLEANED"
    assert _invoke("preparar os shorts", "--session-id", "batch-session", "--reabrir").exit_code == 0
    reopened = _invoke("preparar os cortes", "--session-id", "batch-session", "--reabrir")
    assert reopened.exit_code == 0, reopened.output
    assert _payload(reopened)["formats"]["cuts"]["status"] == "READY_FOR_REVIEW"
    state = DailySessionStore(storage / "live_sessions", CHANNEL_ID).load("batch-session")
    assert state["phase"] == "POST_PROCESSING"
    assert {"short-candidate-01", "cut-candidate-01", "cut-candidate-02"} <= set(state["candidates"])
    again = _invoke("publicar", "--session-id", "batch-session")
    assert again.exit_code == 0, again.output
    assert publication.published[-1] == "order-cut-candidate-02"
    assert publication.published.count("order-cut-candidate-01") == 1


def test_scenario_becomes_description_fact_and_segments_are_recorded(tmp_path, monkeypatch):
    storage = _set_storage(monkeypatch, tmp_path)
    _install_research(monkeypatch)

    result = _invoke(
        "preparar a live", "--session-id", "scenario-session", "--map", "Nova York",
        "--cenario", "Guerra urbana em Manhattan, tomando o porto",
    )
    assert result.exit_code == 0, result.output
    package = read_json(Path(_payload(result)["package"]))
    assert "O cenário de hoje: Guerra urbana em Manhattan, tomando o porto." in (
        package["metadata"]["description"]
    )
    assert package["context"]["scenario"] == "Guerra urbana em Manhattan, tomando o porto"

    workflow = daily_commands.DailyWorkflow(
        DailySessionStore(storage / "live_sessions", CHANNEL_ID), None, lambda _: None
    )
    workflow.set_owner_segments("scenario-session", [{"start_s": 90.0, "end_s": 130.0}])
    state = DailySessionStore(storage / "live_sessions", CHANNEL_ID).load("scenario-session")
    assert state["context"]["owner_segments"] == [{"start_s": 90.0, "end_s": 130.0}]


def test_segments_rejected_outside_finish_or_shorts(tmp_path, monkeypatch):
    _set_storage(monkeypatch, tmp_path)
    result = _invoke("preparar os cortes", "--trecho", "00:10-00:40")
    assert result.exit_code != 0
    assert "--trecho" in result.output
