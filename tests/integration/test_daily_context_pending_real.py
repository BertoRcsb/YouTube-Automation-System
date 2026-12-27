"""G12: explicit uncertainty must override stale continuity in real daily entry."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.application.services.daily_context import apply_context_updates
from src.application.services.daily_session_store import DailySessionStore

ROOT = Path(__file__).resolve().parents[2]
CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
SCENARIO = (
    "Nova sessão de Arma Reforger com o J4CKASS; gameplay cooperativa, desafios "
    "imprevisíveis, humor entre amigos e comunidade brasileira; "
    "mapa e missão do dia ainda não confirmados."
)
pytestmark = pytest.mark.integration


def _prior(storage: Path) -> tuple[DailySessionStore, bytes]:
    store = DailySessionStore(storage / "live_sessions", CHANNEL)
    store.save(
        {
            "session_id": "previous-everon",
            "channel_id": CHANNEL,
            "date": "2026-12-26",
            "created_at": "2026-12-26T12:00:00+00:00",
            "ended_at": "2026-12-26T13:00:00+00:00",
            "phase": "LIVE_FINISHED",
            "context": {
                "game": "Arma Reforger",
                "platform": "PS5",
                "map": "Everon",
                "map_pending": False,
                "server": "Servidor anterior",
                "campaign": "Última ofensiva",
                "campaign_pending": False,
                "mode": "PvE",
                "hook": "Avanço da última ofensiva",
                "description_details": ["Tomada do porto anterior"],
            },
            "candidates": {},
            "formats": {},
            "sources": [],
            "references": [],
        }
    )
    return store, (store.directory("previous-everon") / "daily.json").read_bytes()


def _daily(root: Path, *args: str) -> dict:
    home = root / "home"
    home.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "USERPROFILE": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "PYTHONPATH": str(ROOT),
        "STORAGE_PATH": str(root / "storage"),
        "CHANNEL_PROFILE": str(ROOT / "config/channels/berto-rcsb-plays.yaml"),
        "YOUTUBE_EXPECTED_CHANNEL_ID": CHANNEL,
        "PYTHONUTF8": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "SECRET_PROVIDER": "disabled",
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
        "DAILY_ART_AI": "0",
        "CODEX_CLI_BIN": "codex-disabled-in-tests",
        "CLAUDE_CLI_BIN": "claude-disabled-in-tests",
    }
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    result = subprocess.run(
        [sys.executable, "-m", "src.interfaces.cli.main", "daily", *args],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_daily_prepare_pending_map_and_mission_do_not_assert_previous_live(tmp_path):
    store, old_bytes = _prior(tmp_path / "storage")
    result = _daily(
        tmp_path, "preparar a live", "--session-id", "today-pending", "--cenario", SCENARIO
    )
    state = store.load("today-pending")
    context = state["context"]
    assert context.get("map") is None and context["map_pending"] is True
    assert context.get("campaign") is None and context["campaign_pending"] is True
    assert not context.get("mode")
    assert not context.get("server")
    assert not context.get("hook")
    assert not context.get("description_details")
    assert "gameplay cooperativa" in context["scenario"]
    assert context["scenario_uncertainty"] == "mapa e missão do dia ainda não confirmados."
    package = json.loads(Path(result["package"]).read_text(encoding="utf-8"))
    metadata = package["metadata"]
    description = metadata["description"].casefold()
    current, _, history = description.partition("transmissões anteriores do canal")
    visible = metadata["title"].casefold() + "\n" + current
    # Historical titles may name Everon only under their explicit historical
    # heading; never assert that it is today's map.
    if "everon" in description:
        assert "everon" in history
    prompts = json.loads(
        (store.directory("today-pending") / "prompts-live.json").read_text(encoding="utf-8")
    )["prompts"]
    for row in prompts:
        assert "Map: não informado" in row["prompt"]
        assert "Server: não informado" in row["prompt"]
        assert "Hook: não informado" in row["prompt"]

    assert "everon" not in visible
    assert "última ofensiva" not in visible
    assert "mapa confirmado:" not in visible
    assert "campanha desta sessão:" not in visible
    assert "modo confirmado:" not in visible
    assert "gameplay cooperativa" in visible
    assert result["research_status"] == "INCOMPLETA"
    assert (store.directory("previous-everon") / "daily.json").read_bytes() == old_bytes


def test_next_context_pending_survives_prepare_and_explicit_confirmation(tmp_path):
    store, old_bytes = _prior(tmp_path / "storage")
    queued = _daily(tmp_path, "o cenário de hoje é " + SCENARIO)
    assert queued["context"]["map_pending"] and queued["context"]["campaign_pending"]
    _daily(
        tmp_path,
        "preparar a live",
        "--session-id",
        "today-confirmed",
        "--cenario",
        SCENARIO,
        "--map",
        "Anizay",
        "--campaign",
        "Reconhecimento confirmado",
        "--mode",
        "PvP",
        "--hook",
        "Uma decisão muda o rumo",
    )
    context = store.load("today-confirmed")["context"]
    assert context["map"] == "Anizay" and context["map_pending"] is False
    assert context["campaign"] == "Reconhecimento confirmado"
    assert context["campaign_pending"] is False
    assert context["mode"] == "PvP"
    assert context["hook"] == "Uma decisão muda o rumo"
    assert (store.directory("previous-everon") / "daily.json").read_bytes() == old_bytes


def test_no_uncertainty_keeps_legacy_confirmed_continuity(tmp_path):
    store, old_bytes = _prior(tmp_path / "storage")
    session_id = store.prepare_id("today-continuity", game="Arma Reforger", platform="PS5")
    context = store.load(session_id)["context"]
    apply_context_updates(context, {"scenario": "O mapa continua; não perdemos tempo."})
    assert context["map"] == "Everon"
    assert context["campaign"] == "Última ofensiva"
    assert context["map_pending"] is False
    assert not context.get("scenario_uncertainty")
    assert (store.directory("previous-everon") / "daily.json").read_bytes() == old_bytes


def test_pending_update_clears_stale_free_text_but_preserves_explicit_owner_fields():
    context = {
        "game": "Arma Reforger",
        "map": "Everon",
        "campaign": "Última ofensiva",
        "mode": "PvE",
        "hook": "Gancho anterior",
        "scenario": "Porto de Everon",
        "description_details": ["Antigo porto"],
        "title": "Título escolhido pelo dono",
    }
    apply_context_updates(
        context,
        {"scenario": "Mapa, missão e modo ainda não definidos.", "map": "Anizay"},
    )
    assert context["map"] == "Anizay" and context["map_pending"] is False
    assert context["campaign"] is None and context["campaign_pending"] is True
    assert context["mode"] is None and context["mode_pending"] is True
    assert context["scenario"] is None
    assert context["hook"] is None and context["description_details"] is None
    assert context["title"] == "Título escolhido pelo dono"


@pytest.mark.parametrize(
    "scenario",
    [
        "Mapa de Everon confirmado, missão do dia ainda não definida.",
        "MAPA DE EVERON CONFIRMADO; MISSÃO NÃO CONFIRMADA.",
        "Mapa de Everon confirmado; objetivo a definir.",
        "Mapa de Everon confirmado e missão do dia não definida.",
        "Mapa de Everon confirmado mas a missão do dia não definida.",
    ],
)
def test_local_negation_does_not_clear_unrelated_confirmed_map(scenario):
    context = {"map": "Everon", "map_pending": False, "campaign": "Anterior"}
    apply_context_updates(context, {"scenario": scenario})
    assert context["map"] == "Everon"
    assert context["map_pending"] is False
    assert context["campaign"] is None and context["campaign_pending"] is True
    assert "Everon" in context["scenario"] or "EVERON" in context["scenario"]
    assert context["scenario_uncertainty"]


@pytest.mark.parametrize("scenario", ["MAPA A CONFIRMAR.", "Mapa ainda não foi confirmado."])
def test_explicit_pending_in_portuguese_is_case_and_accent_insensitive(scenario):
    context = {"map": "Everon", "map_pending": False, "hook": "Anterior"}
    apply_context_updates(context, {"scenario": scenario})
    assert context["map"] is None and context["map_pending"] is True
    assert context["hook"] is None


@pytest.mark.parametrize(
    "scenario",
    [
        "Missão definida e mapa não confirmado.",
        "Missão definida mas o mapa não confirmado.",
    ],
)
def test_pending_map_does_not_clear_separately_confirmed_mission(scenario):
    context = {"map": "Everon", "campaign": "Reconhecimento", "campaign_pending": False}
    apply_context_updates(context, {"scenario": scenario})
    assert context["map"] is None and context["map_pending"] is True
    assert context["campaign"] == "Reconhecimento" and context["campaign_pending"] is False
    assert context["scenario"] == "Missão definida"


@pytest.mark.parametrize("scenario", ["Mapa e missão não confirmados.", "Mapa e missão a definir."])
def test_shared_predicate_marks_both_subjects_pending(scenario):
    context = {"map": "Everon", "campaign": "Anterior"}
    apply_context_updates(context, {"scenario": scenario})
    assert context["map"] is None and context["map_pending"] is True
    assert context["campaign"] is None and context["campaign_pending"] is True


def test_textual_map_disagreement_fails_closed_at_daily_entrypoint(tmp_path):
    store, old_bytes = _prior(tmp_path / "storage")
    scenario = "Mapa Anizay confirmado; missão pendente."
    result = _daily(
        tmp_path, "preparar a live", "--session-id", "today-conflict", "--cenario", scenario
    )
    context = store.load("today-conflict")["context"]
    assert context["map"] is None and context["map_pending"] is True
    assert context["campaign"] is None and context["campaign_pending"] is True
    assert "Mapa Anizay confirmado" in context["scenario_uncertainty"]
    metadata = json.loads(Path(result["package"]).read_text(encoding="utf-8"))["metadata"]
    current = metadata["description"].casefold().partition("transmissões anteriores do canal")[0]
    assert "everon" not in metadata["title"].casefold() + current
    assert "mapa confirmado:" not in current
    assert (store.directory("previous-everon") / "daily.json").read_bytes() == old_bytes


def test_textual_map_with_matching_explicit_structured_confirmation():
    context = {"map": "Everon", "campaign": "Anterior"}
    apply_context_updates(
        context, {"scenario": "Mapa Anizay confirmado; missão pendente.", "map": "Anizay"}
    )
    assert context["map"] == "Anizay" and context["map_pending"] is False
    assert context["campaign"] is None and context["campaign_pending"] is True
    assert context["scenario"] == "Mapa Anizay confirmado"


def test_generic_confirmed_map_does_not_cancel_continuity():
    context = {"map": "Everon", "map_pending": False, "campaign": "Anterior"}
    apply_context_updates(context, {"scenario": "Mapa do dia confirmado; missão pendente."})
    assert context["map"] == "Everon" and context["map_pending"] is False
    assert context["campaign"] is None and context["campaign_pending"] is True
