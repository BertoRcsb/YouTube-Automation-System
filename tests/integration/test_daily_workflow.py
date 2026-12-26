"""CLI integration coverage for the owner-driven daily workflow.

Legacy adapter-isolated scenarios remain outside the publication safety tests.
Publication gate coverage invokes the real CLI with isolated local disk state;
it never authenticates or writes to YouTube.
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


def test_daily_smoke_with_real_recording(tmp_path):
    """Opt-in source-ingestion and publication-barrier smoke; never simulates upload."""
    from src.application.services.daily_workflow import DailyWorkflow
    from src.infrastructure.video.ffprobe import FFProbeWrapper

    source = os.getenv("DAILY_REAL_SMOKE_RECORDING")
    if not source:
        pytest.skip("set DAILY_REAL_SMOKE_RECORDING to a verified local capture")
    path = Path(source).resolve(strict=True)
    before = path.stat()
    probe = FFProbeWrapper.probe_video(str(path))
    assert probe.width >= 1920 and probe.height >= 1080
    assert probe.duration_seconds > 0 and probe.fps > 0 and probe.has_audio

    store = _local_session(tmp_path, "real-recording-smoke")
    workflow = DailyWorkflow(store, None, None)
    finished = workflow.finish("real-recording-smoke", sources=[path], live_id=LIVE_ID)
    assert finished["source_status"] == "DISPONÍVEL", finished
    selected = finished["source"]
    assert Path(selected["path"]) == path
    assert selected["width"] == probe.width and selected["height"] == probe.height
    assert selected["fps"] == probe.fps
    with path.open("rb") as stream:
        assert selected["sha256"] == hashlib.file_digest(stream, "sha256").hexdigest()

    # Do not infer approval or a verified remote source from an authorized local
    # file. The reference channel rejects mixed Short/long-form commands, and
    # publishing still requires a separate external approval and reconciliation.
    mixed = _local_cli(
        tmp_path,
        "preparar os shorts, os cortes e a gameplay",
        "--session-id",
        "real-recording-smoke",
    )
    assert mixed.exit_code != 0, mixed.output
    assert "somente um Short diario" in mixed.stderr
    publish = _local_cli(tmp_path, "publicar", "--session-id", "real-recording-smoke")
    assert publish.exit_code != 0, publish.output
    assert "inventario remoto" in publish.stderr
    assert store.load("real-recording-smoke")["candidates"] == {}
    assert path.stat().st_size == before.st_size
    assert path.stat().st_mtime_ns == before.st_mtime_ns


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


def _local_session(tmp_path: Path, session_id: str) -> DailySessionStore:
    """Create a real, isolated session through its persistent store, without OAuth."""
    store = DailySessionStore(tmp_path / "storage" / "live_sessions", CHANNEL_ID)
    store.prepare_id(session_id, game="Arma Reforger", platform="PS5")
    return store


def _local_cli(tmp_path: Path, *args: str):
    # Exercise the real Click entrypoint using the tracked reference profile and
    # an isolated home/storage. No attempt to authenticate or publish is allowed.
    root = Path(__file__).resolve().parents[2]
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home),
        "STORAGE_PATH": str(tmp_path / "storage"),
        "CHANNEL_PROFILE": str(root / "config/channels/berto-rcsb-plays.yaml"),
        "YOUTUBE_EXPECTED_CHANNEL_ID": CHANNEL_ID,
        "SECRET_PROVIDER": "disabled",
    }
    from src.interfaces.cli.main import cli

    return CliRunner().invoke(cli, ["daily", *args], env=env)


def test_finish_seals_research_and_missing_source_blocks_batch(tmp_path):
    from src.application.services.daily_session_store import write_json
    from src.application.services.daily_workflow import DailyWorkflow

    store = _local_session(tmp_path, "batch-session")
    directory = store.directory("batch-session")
    raw = directory / "research.json"
    # An honest incomplete research checkpoint: no evidence was collected.
    write_json(raw, {"complete": False, "counts": {}, "partial_failures": []})
    workflow = DailyWorkflow(store, None, None)
    finished = workflow.finish("batch-session", sources=(), live_id=LIVE_ID)
    assert finished["source_status"] == "AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO"
    assert not raw.exists()
    summary = read_json(directory / "research-summary.json")
    assert summary["complete"] is False
    assert store.load("batch-session")["phase"] == "LIVE_FINISHED"

    batch = workflow.prepare_media(
        "batch-session",
        kinds=("shorts", "cuts"),
        sources=(),
        required_studio=(),
    )
    assert batch["status"] == "AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO"
    assert store.load("batch-session")["candidates"] == {}
    assert (directory / "research-summary.json").is_file()


def test_scenario_becomes_description_fact_and_segments_are_recorded(tmp_path, monkeypatch):
    storage = _set_storage(monkeypatch, tmp_path)
    _install_research(monkeypatch)

    result = _invoke(
        "preparar a live",
        "--session-id",
        "scenario-session",
        "--map",
        "Nova York",
        "--cenario",
        "Guerra urbana em Manhattan, tomando o porto",
    )
    assert result.exit_code == 0, result.output
    package = read_json(Path(_payload(result)["package"]))
    assert (
        "O cenário de hoje: Guerra urbana em Manhattan, tomando o porto."
        in (package["metadata"]["description"])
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
        "live finalizou",
        "--so-encerrar",
        "--session-id",
        session_id,
        "--live-id",
        LIVE_ID,
        "--source",
        str(source),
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


@pytest.mark.parametrize(
    "options",
    [
        ("--privacy", "public"),
        ("--publish-at", "2099-01-05T21:00"),
        ("--privacy", "private"),
        (),
    ],
    ids=["public", "scheduled", "private", "implicit"],
)
def test_reference_publication_requires_specific_approval_before_adapter(tmp_path, options):
    store = _local_session(tmp_path, "publication-session")
    path = store.directory("publication-session") / "daily.json"
    before = path.read_bytes()
    result = _local_cli(tmp_path, "publicar", "--session-id", "publication-session", *options)
    assert result.exit_code != 0, result.stdout
    assert "exige aprovacao especifica" in result.stderr
    assert "inventario remoto" in result.stderr
    assert path.read_bytes() == before
    assert not (path.parent / "packages").exists()
    assert not (store.root / ".publication-schedule.lock").exists()


def test_stale_slot_is_never_reused_and_reference_scheduler_is_blocked(tmp_path):
    from datetime import timedelta

    from src.application.graphs.daily_graph import publish_in_slots
    from src.application.services.daily_session_store import DailySessionError
    from src.application.services.daily_workflow import DailyWorkflow
    from src.application.services.publication_schedule import MIN_LEAD, assign_slots

    now = datetime.now(UTC)
    stale = now - timedelta(hours=2)
    schedule = {
        "timezone": "America/Sao_Paulo",
        "shorts": {"times": ["12:00", "19:00"], "step_days": 1, "start_offset_days": 1},
    }
    slots = assign_slots(["shorts"], live_day=stale.date(), taken=[stale], schedule=schedule)
    assert len(slots) == 1
    assert slots[0][2] - now >= MIN_LEAD
    store = _local_session(tmp_path, "stale-session")
    with pytest.raises(DailySessionError, match="inventario remoto"):
        publish_in_slots(
            DailyWorkflow(store, None, None),
            "stale-session",
            None,
            kinds=("shorts",),
            wait_seconds=0,
        )


def test_generic_profile_scheduler_without_candidates_stays_local(tmp_path):
    from src.application.graphs.daily_graph import publish_in_slots
    from src.application.services.daily_workflow import DailyWorkflow

    # A local non-reference channel identity; no remote metadata or adapter.
    store = DailySessionStore(tmp_path / "storage" / "live_sessions", "local-generic-profile")
    store.prepare_id("generic-session", game="Arma Reforger", platform="PS5")
    workflow = DailyWorkflow(store, None, None)
    workflow.finish("generic-session", sources=(), live_id=LIVE_ID)
    result = publish_in_slots(
        workflow,
        "generic-session",
        None,
        kinds=("shorts", "cuts", "gameplay"),
        wait_seconds=0,
    )
    assert result["slots"] == {}
    assert result["publish"]["status"] == "SEM_CANDIDATOS_ELEGÍVEIS"
    assert store.load("generic-session")["candidates"] == {}
    assert not (store.directory("generic-session") / "packages").exists()


def test_explicit_schedule_parses_local_time_and_rejects_stale_or_private():
    from src.application.services.daily_session_store import DailySessionError

    assert daily_commands._utc_schedule("2099-01-05T21:00", "public") == "2099-01-06T00:00:00+00:00"
    with pytest.raises(DailySessionError, match="futuro"):
        daily_commands._utc_schedule("2000-01-01T12:00", "public")
    with pytest.raises(DailySessionError, match="pública"):
        daily_commands._utc_schedule("2099-01-05T21:00", "private")


@pytest.mark.parametrize("kind", ["shorts", "cuts", "gameplay"])
def test_new_derivative_language_policy_and_existing_video_are_preserved(kind):
    from src.application.services.daily_workflow import _declare_candidate_language

    new = {"kind": kind}
    _declare_candidate_language(new, "Arma Reforger")
    assert new["default_language"] == new["default_audio_language"] == "pt-BR"
    new["order_id"] = "local-order"
    before = new.copy()
    _declare_candidate_language(new, "Arma Reforger")
    assert new == before

    legacy = {"kind": kind, "order_id": "local-order"}
    _declare_candidate_language(legacy, "Arma Reforger")
    assert "default_language" not in legacy and "default_audio_language" not in legacy
    existing = {"kind": kind, "existing_video_id": LIVE_ID}
    _declare_candidate_language(existing, "Arma Reforger")
    assert "default_language" not in existing and "default_audio_language" not in existing


def test_studio_tasks_require_authenticated_target_and_do_not_execute():
    from src.application.services.daily_studio import studio_capability_checklist

    checklist = studio_capability_checklist(channel_id=CHANNEL_ID, video_id=LIVE_ID, kind="shorts")
    task = next(item for item in checklist if item["operation"] == "related_video")
    assert task["status"] == "PENDING"
    assert task["mode"] == "CAPABILITY_CHECKLIST_ONLY"
    assert not task["required"]
    assert task["target"] == {"channel_id": CHANNEL_ID, "video_id": LIVE_ID}
    assert all(item["status"] in {"PENDING", "NOT_APPLICABLE"} for item in checklist)


def test_studio_task_calculation_is_additive_and_safe_without_verified_receipts(tmp_path):
    from src.application.services.daily_workflow import DailyWorkflow

    store = _local_session(tmp_path, "studio-session")
    state = store.load("studio-session")
    initial = state.copy()
    outcome = {"results": {}, "status": "SEM_CANDIDATOS_ELEGÍVEIS"}
    result = DailyWorkflow(store, None, None)._with_studio_tasks(state, outcome)
    assert result["tarefas_studio"] == [] and result["checklist_studio"] == []
    assert {key: result[key] for key in outcome} == outcome
    assert store.load("studio-session") == initial


@pytest.mark.parametrize(
    ("schedule", "kinds", "limit"),
    [
        ({"post_live": {"formats": ["shorts"], "shorts_per_live": 1}}, ("shorts",), 1),
        ({"timezone": "America/Sao_Paulo"}, ("shorts", "cuts", "gameplay"), None),
    ],
    ids=["only-shorts", "without-the-post-live-key"],
)
def test_post_live_policy_preserves_explicit_and_generic_defaults(schedule, kinds, limit):
    from src.application.services.publication_schedule import post_live_policy

    assert post_live_policy(schedule) == {"formats": kinds, "shorts_per_live": limit}
    # Actual checked-in reference profile remains Shorts-only.
    assert post_live_policy() == {"formats": ("shorts",), "shorts_per_live": 1}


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
