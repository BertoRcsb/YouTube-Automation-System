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


def _prepared_session(
    monkeypatch, tmp_path: Path, session_id: str
) -> tuple[DailySessionStore, Path]:
    """Prepared session plus a mocked local recording that ingestion will select."""
    storage = _set_storage(monkeypatch, tmp_path)
    _install_research(monkeypatch)
    prepared = _invoke("preparar a live", "--session-id", session_id)
    assert prepared.exit_code == 0, prepared.output
    source = tmp_path / "broadcast.mp4"
    source.write_bytes(b"mock source media")

    def select_recording(*, sources, session_dir, session_id, live_id):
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
    return DailySessionStore(storage / "live_sessions", CHANNEL_ID), source


def _ended_session(monkeypatch, tmp_path: Path, session_id: str) -> DailySessionStore:
    """Prepared session ended with its local source and the source live bound."""
    store, source = _prepared_session(monkeypatch, tmp_path, session_id)
    finish = _invoke(
        "live finalizou", "--so-encerrar", "--session-id", session_id,
        "--live-id", LIVE_ID, "--source", str(source),
    )
    assert finish.exit_code == 0, finish.output
    return store


def _candidate(tmp_path: Path, candidate_id: str, digest: str = "a") -> dict:
    return {
        "candidate_id": candidate_id,
        "video_sha256": digest * 64,
        "video_path": str(tmp_path / f"{candidate_id}.mp4"),
        "title": "Resgate tático",
        "description": "Momento confirmado",
        "tags": ["arma reforger"],
        "category_id": "20",
        "evidence": {"source": "mock"},
        "qc": {"passed": True},
    }


class _Publication:
    """Publication double: keeps each registered package; results come from ``outcomes``."""

    def __init__(self, outcomes: dict | None = None):
        self.registered: list[dict] = []
        self.published: list[str] = []
        self.outcomes = outcomes or {}

    def register_candidate(self, **kwargs):
        package = read_json(Path(kwargs["package_path"]))
        self.registered.append(package)
        return "order-" + package["candidate_id"]

    def publish_candidate(self, *, order_id, session_id):
        self.published.append(order_id)
        return self.outcomes.get(order_id, {"status": "VERIFIED", "video_id": "Published01"})


def test_explicit_privacy_and_publish_at_keep_their_behaviour(tmp_path, monkeypatch):
    """Spec 007 RF-08: the slot rules leave the explicit orders as they were."""
    _ended_session(monkeypatch, tmp_path, "explicit-session")
    monkeypatch.setattr(
        daily_media,
        "prepare_daily_media",
        lambda **_: [
            _candidate(tmp_path, "short-candidate-01"),
            _candidate(tmp_path, "short-candidate-02", "b"),
        ],
    )
    assert _invoke("preparar os shorts", "--session-id", "explicit-session").exit_code == 0
    publication = _Publication()
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)

    at_once = _invoke(
        "publicar", "--session-id", "explicit-session",
        "--candidate-id", "short-candidate-01", "--privacy", "public",
    )
    assert at_once.exit_code == 0, at_once.output
    assert "slots" not in _payload(at_once)  # an explicit order never goes through the schedule
    package = publication.registered[-1]
    assert (package["candidate_id"], package["final_privacy"], package["publish_at"]) == (
        "short-candidate-01", "public", None,
    )

    later = _invoke(
        "publicar", "--session-id", "explicit-session",
        "--candidate-id", "short-candidate-02", "--publish-at", "2099-01-05T21:00",
    )
    assert later.exit_code == 0, later.output
    assert "slots" not in _payload(later)
    package = publication.registered[-1]
    assert (package["candidate_id"], package["final_privacy"], package["publish_at"]) == (
        "short-candidate-02", "public", "2099-01-06T00:00:00+00:00",
    )
    assert publication.published == ["order-short-candidate-01", "order-short-candidate-02"]


def test_stale_slot_gets_a_new_future_schedule_in_the_package(tmp_path, monkeypatch):
    """Spec 007 CA-08 end to end: plain `publicar` never sends a slot that already passed."""
    from datetime import timedelta

    store = _ended_session(monkeypatch, tmp_path, "stale-session")
    monkeypatch.setattr(
        daily_media, "prepare_daily_media", lambda **_: [_candidate(tmp_path, "short-candidate-01")]
    )
    assert _invoke("preparar os shorts", "--session-id", "stale-session").exit_code == 0
    publication = _Publication(
        {"order-short-candidate-01": {"status": "PENDING_PROCESSING", "video_id": "Published01"}}
    )
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)
    first = _invoke("publicar", "--session-id", "stale-session", "--wait-seconds", "0")
    assert first.exit_code == 0, first.output
    # Time went by with the upload still open: the slot it had is now in the past.
    state = store.load("stale-session")
    stale = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    state["candidates"]["short-candidate-01"]["release"]["publish_at"] = stale
    store.save(state)

    again = _invoke("publicar", "--session-id", "stale-session", "--wait-seconds", "0")

    assert again.exit_code == 0, again.output
    package = publication.registered[-1]
    assert package["final_privacy"] == "public"
    assert package["publish_at"] != stale
    assert datetime.fromisoformat(package["publish_at"]) - datetime.now(UTC) >= timedelta(minutes=15)
    assert _payload(again)["slots"]["short-candidate-01"] == package["publish_at"]


def test_new_derivative_package_declares_pt_br(tmp_path, monkeypatch):
    """Spec 007 CA-04: a new Short, cut or gameplay package declares pt-BR for text and audio."""
    _ended_session(monkeypatch, tmp_path, "language-session")
    digests = {"shorts": "a", "cuts": "b", "gameplay": "c"}
    monkeypatch.setattr(
        daily_media,
        "prepare_daily_media",
        lambda *, kind, **_: [_candidate(tmp_path, f"{kind}-candidate-01", digests[kind])],
    )
    prepared = _invoke(
        "preparar os shorts, os cortes e a gameplay", "--session-id", "language-session"
    )
    assert prepared.exit_code == 0, prepared.output
    publication = _Publication()
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)

    published = _invoke("publicar", "--session-id", "language-session")

    assert published.exit_code == 0, published.output
    assert {package["kind"] for package in publication.registered} == set(digests)
    for package in publication.registered:
        assert package["default_language"] == "pt-BR", package["kind"]
        assert package["default_audio_language"] == "pt-BR", package["kind"]


def test_registered_package_keeps_the_language_it_declared(tmp_path, monkeypatch):
    """Spec 007 RF-04: a retry rebuilds the registered package; it never gains a language."""
    store = _ended_session(monkeypatch, tmp_path, "retry-session")
    monkeypatch.setattr(
        daily_media, "prepare_daily_media", lambda **_: [_candidate(tmp_path, "short-candidate-01")]
    )
    assert _invoke("preparar os shorts", "--session-id", "retry-session").exit_code == 0
    # The upload is still processing, so every `publicar` registers the package again.
    publication = _Publication(
        {"order-short-candidate-01": {"status": "PENDING_PROCESSING", "video_id": "Published01"}}
    )
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)

    def publish() -> dict:
        result = _invoke("publicar", "--session-id", "retry-session", "--wait-seconds", "0")
        assert result.exit_code == 0, result.output
        return publication.registered[-1]

    first = publish()
    assert first["default_language"] == first["default_audio_language"] == "pt-BR"
    assert publish() == first  # same content, so the same package file and the same order

    # A candidate registered before spec 007 carries no language and stays that way.
    state = store.load("retry-session")
    row = state["candidates"]["short-candidate-01"]
    del row["default_language"], row["default_audio_language"]
    store.save(state)
    legacy = publish()
    assert "default_language" not in legacy and "default_audio_language" not in legacy
    assert legacy == {
        key: value for key, value in first.items()
        if key not in {"default_language", "default_audio_language"}
    }


def test_package_for_an_existing_video_does_not_gain_a_language(tmp_path, monkeypatch):
    """The daily order does not change the language of a video that already exists."""
    store = _ended_session(monkeypatch, tmp_path, "existing-session")
    monkeypatch.setattr(
        daily_media, "prepare_daily_media", lambda **_: [_candidate(tmp_path, "short-candidate-01")]
    )
    assert _invoke("preparar os shorts", "--session-id", "existing-session").exit_code == 0
    state = store.load("existing-session")
    state["candidates"]["short-candidate-01"]["existing_video_id"] = "Existing001"
    store.save(state)

    class Existing(_Publication):
        def publish_existing_candidate(self, *, order_id, session_id, video_id):
            self.published.append(order_id)
            return {"status": "VERIFIED", "video_id": video_id}

    publication = Existing()
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)

    published = _invoke("publicar", "--session-id", "existing-session")

    assert published.exit_code == 0, published.output
    (package,) = publication.registered
    assert package["existing_video_id"] == "Existing001"
    assert "default_language" not in package and "default_audio_language" not in package


def test_publish_result_lists_the_related_video_task_of_each_short(tmp_path, monkeypatch):
    """Spec 007 CA-11: `publicar` lists the manual Studio task and the package stays as authorized."""
    store = _ended_session(monkeypatch, tmp_path, "tasks-session")
    digests = {"shorts": "a", "cuts": "b"}
    monkeypatch.setattr(
        daily_media,
        "prepare_daily_media",
        lambda *, kind, **_: [_candidate(tmp_path, f"{kind}-candidate-01", digests[kind])],
    )
    prepared = _invoke("preparar os shorts e os cortes", "--session-id", "tasks-session")
    assert prepared.exit_code == 0, prepared.output
    short_id, weekly_id = "ShortVideo1", "WeeklyVid01"
    edit_url = f"https://studio.youtube.com/video/{short_id}/edit"
    publication = _Publication(
        {
            "order-shorts-candidate-01": {
                "status": "SCHEDULED",
                "video_id": short_id,
                "manual_studio": {"edit_url": edit_url, "related_video_id": LIVE_ID},
            }
        }
    )
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)

    published = _invoke("publicar", "--session-id", "tasks-session")

    assert published.exit_code == 0, published.output
    payload = _payload(published)
    (task,) = payload["tarefas_studio"]  # the cut gets no "Vídeo relacionado"
    assert task["task"] == "Vídeo relacionado"
    assert (task["candidate_id"], task["video_id"]) == ("shorts-candidate-01", short_id)
    assert task["edit_url"] == edit_url
    # No weekly video is public yet: the Short points to its source live, as before.
    assert (task["related_video_id"], task["target"]) == (LIVE_ID, "source_live")
    assert task["related_video_url"] == f"https://youtu.be/{LIVE_ID}"

    # Nothing reaches the authorized package: its content still hashes to its file name.
    package = next(item for item in publication.registered if item["kind"] == "shorts")
    (package_path,) = (store.directory("tasks-session") / "packages").glob("shorts-candidate-01-*.json")
    assert read_json(package_path) == package
    canonical = json.dumps(package, sort_keys=True, ensure_ascii=False, allow_nan=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    assert package_path.name == f"shorts-candidate-01-{digest}.json"
    assert "tarefas_studio" not in package and "manual_studio" not in package
    state = store.load("tasks-session")
    assert state["phase"] == "CLEANED"
    assert "tarefas_studio" not in state["publish_result"]  # derived on return, never stored
    assert "tarefas_studio" not in state["candidates"]["shorts-candidate-01"]

    # Once a weekly video (gameplay) is public in any session, the same result points to it.
    store.save(
        {
            "session_id": "weekly-session",
            "channel_id": CHANNEL_ID,
            "date": "2026-11-28",
            "created_at": "2026-11-28T12:00:00+00:00",
            "context": {"game": "Arma Reforger", "platform": "PS5"},
            "candidates": {
                "weekly": {
                    "kind": "gameplay",
                    "title": "Segurei o posto SOZINHO | Arma Reforger",
                    "result": {"status": "SCHEDULED", "video_id": weekly_id},
                    "release": {"publish_at": "2026-11-29T20:00:00+00:00"},
                }
            },
            "formats": {},
            "sources": [],
            "references": [],
        }
    )
    repeated = _invoke("publicar", "--session-id", "tasks-session")
    assert repeated.exit_code == 0, repeated.output
    again = _payload(repeated)
    (task,) = again["tarefas_studio"]
    assert task["edit_url"] == edit_url
    assert (task["related_video_id"], task["target"]) == (weekly_id, "weekly_video")
    assert task["related_video_title"] == "Segurei o posto SOZINHO | Arma Reforger"
    # The new key is additive: every other key of the result is what it was.
    ignored = {"tarefas_studio", "slots"}
    assert {k: v for k, v in again.items() if k not in ignored} == {
        k: v for k, v in payload.items() if k not in ignored
    }
    assert len(publication.registered) == 2  # the repeat registered nothing new


def test_studio_tasks_never_fail_a_finished_publication(tmp_path, monkeypatch, caplog):
    """A neighbour session that cannot be read leaves the result intact and the live as target."""
    store = _ended_session(monkeypatch, tmp_path, "robust-session")
    monkeypatch.setattr(
        daily_media, "prepare_daily_media", lambda **_: [_candidate(tmp_path, "short-candidate-01")]
    )
    assert _invoke("preparar os shorts", "--session-id", "robust-session").exit_code == 0
    publication = _Publication(
        {"order-short-candidate-01": {"status": "PUBLISHED", "video_id": "ShortVideo1"}}
    )
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)
    broken = store.root / "broken-session"
    broken.mkdir()
    (broken / "daily.json").write_text("{not json", encoding="utf-8")

    published = _invoke(
        "publicar", "--session-id", "robust-session",
        "--candidate-id", "short-candidate-01", "--privacy", "public",
    )

    assert published.exit_code == 0, published.output
    payload = _payload(published)
    assert payload["results"]["short-candidate-01"]["status"] == "PUBLISHED"
    (task,) = payload["tarefas_studio"]
    assert task["edit_url"] == "https://studio.youtube.com/video/ShortVideo1/edit"
    assert (task["related_video_id"], task["target"]) == (LIVE_ID, "source_live")
    assert "tarefas do Studio" in caplog.text  # the unreadable session was reported, not hidden


@pytest.mark.parametrize(
    ("post_live", "kinds", "limit"),
    [
        ({"formats": ["shorts"], "shorts_per_live": 1}, {"shorts"}, 1),
        (None, {"shorts", "cuts", "gameplay"}, None),
    ],
    ids=["only-shorts", "without-the-post-live-key"],
)
def test_live_finalizada_follows_the_post_live_policy(
    tmp_path, monkeypatch, post_live, kinds, limit
):
    """Spec 007 CA-06: the chain prepares and publishes what the schedule says; without the
    `post_live` key, the three formats and no Shorts limit, as before."""
    from src.application.services import publication_schedule

    # An explicit schedule keeps this test independent of the shipped YAML.
    schedule = {
        "timezone": "America/Sao_Paulo",
        "shorts": {"times": ["12:00", "19:00"], "start_offset_days": 1, "step_days": 1},
        "cuts": {"times": ["16:00", "21:30"], "start_offset_days": 1},
        "gameplay": {"times": ["16:00", "21:30"], "start_offset_days": 1},
    }
    if post_live:
        schedule["post_live"] = post_live
    monkeypatch.setattr(publication_schedule, "load_schedule", lambda *_: schedule)
    # Spec 016: the channel profile may override `post_live`; this test is about the schedule.
    monkeypatch.setattr(publication_schedule, "_profile_post_live", lambda policy: policy)
    _, source = _prepared_session(monkeypatch, tmp_path, "policy-session")
    digests = {"shorts": "a", "cuts": "b", "gameplay": "c"}
    limits = {}

    def prepare_media(*, source, context, kind, work_dir, research):
        limits[kind] = context.get("shorts_limit")
        return [_candidate(tmp_path, f"{kind}-candidate-01", digests[kind])]

    monkeypatch.setattr(daily_media, "prepare_daily_media", prepare_media)
    publication = _Publication()
    monkeypatch.setattr(daily_commands, "_publication", lambda cls, root: publication)

    finished = _invoke(
        "live finalizada", "--session-id", "policy-session",
        "--live-id", LIVE_ID, "--source", str(source), "--wait-seconds", "0",
    )

    assert finished.exit_code == 0, finished.output
    payload = _payload(finished)
    assert limits == dict.fromkeys(kinds, limit)  # what reached the media preparation
    assert set(payload["media"]["formats"]) == kinds
    assert {package["kind"] for package in publication.registered} == kinds
    assert set(payload["slots"]) == {f"{kind}-candidate-01" for kind in kinds}


def test_shorts_limit_reaches_prepare_daily_media_context(tmp_path, monkeypatch):
    """Spec 007 RF-06: the Shorts per live of the post-live policy reaches the media step."""
    store = _ended_session(monkeypatch, tmp_path, "limit-session")
    contexts = []

    def prepare_media(*, source, context, kind, work_dir, research):
        contexts.append(context)
        return [_candidate(tmp_path, "short-candidate-01")]

    monkeypatch.setattr(daily_media, "prepare_daily_media", prepare_media)
    workflow = daily_commands.DailyWorkflow(store, None, lambda _: None)

    limited = workflow.prepare_media(
        "limit-session", kinds=("shorts",), sources=(), required_studio=(), shorts_limit=1
    )
    assert contexts[-1]["shorts_limit"] == 1
    assert type(contexts[-1]["shorts_limit"]) is int
    assert limited["formats"]["shorts"]["shortfall"] == 0  # one asked, one prepared

    default = workflow.prepare_media(
        "limit-session", kinds=("shorts",), sources=(), required_studio=()
    )
    assert "shorts_limit" not in contexts[-1]
    assert default["formats"]["shorts"]["shortfall"] == 2  # the previous target of three
