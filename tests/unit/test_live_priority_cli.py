from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from click.testing import CliRunner

from src.application.services.daily_session_store import DailySessionStore
from src.interfaces.cli import daily_commands, live_priority_commands

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
LIVE = "abcdefghijk"


def setup(tmp_path, monkeypatch, *, row=None):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr(daily_commands, "expected_channel_id", lambda: CHANNEL)
    store = DailySessionStore(tmp_path / "live_sessions", CHANNEL)
    session_id = store.prepare_id(None, game="Arma Reforger", platform="PS5")
    start = datetime.now(UTC) - timedelta(minutes=3)
    live_priority_commands.arm(store, session_id)
    calls = []
    default = {
        "broadcast_id": LIVE,
        "channel_id": CHANNEL,
        "life_cycle_status": "live",
        "actual_start": start.isoformat(),
    }

    class Reader:
        async def get_authenticated_channel(self):
            return SimpleNamespace(youtube_channel_id=CHANNEL)

        async def list_live_broadcasts(self, **kwargs):
            calls.append(kwargs)
            return [row if row is not None else default]

    async def reader():
        return Reader()

    monkeypatch.setattr(daily_commands, "_read_client", reader)
    monkeypatch.setattr(daily_commands, "_publication", lambda *args: object())
    monkeypatch.setattr(
        daily_commands.DailyWorkflow,
        "activate",
        lambda self, sid, **kwargs: {"session_id": sid, "status": "VERIFIED"},
    )
    return store, session_id, calls


def test_cli_starts_clock_with_actual_readback_then_marks(tmp_path, monkeypatch):
    import json

    store, sid, calls = setup(tmp_path, monkeypatch)
    run = CliRunner()
    result = run.invoke(
        daily_commands.daily, ["live iniciada", "--session-id", sid, "--live-id", LIVE]
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["priority_clock"]["clock_confirmed"]
    assert calls[-1]["broadcast_id"] == LIVE
    result = run.invoke(
        daily_commands.daily, ["ultimos 5 minutos bons para short", "--session-id", sid]
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["marker"]["start_seconds"] == 0
    assert payload["marker"]["formats"] == ["shorts"]
    assert payload["clock"]["since_last_marker_seconds"] == 0
    result = run.invoke(daily_commands.daily, ["status", "--session-id", sid])
    assert result.exit_code == 0, result.output
    assert len(json.loads(result.output)["priority_clock"]["priority_review_manifest"]) == 1


def test_cli_refuses_unverified_start(tmp_path, monkeypatch):
    import json

    _, sid, _ = setup(
        tmp_path,
        monkeypatch,
        row={"broadcast_id": LIVE, "channel_id": CHANNEL, "life_cycle_status": "live"},
    )
    result = CliRunner().invoke(
        daily_commands.daily, ["live iniciada", "--session-id", sid, "--live-id", LIVE]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["status"] == "REVIEW_REQUIRED"
    result = CliRunner().invoke(daily_commands.daily, ["ultimos 5 minutos", "--session-id", sid])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["status"] == "REVIEW_REQUIRED"


def test_aliases():
    assert daily_commands.parse_order("preparar live de hoje")[0] == "prepare"
    assert (
        daily_commands.parse_order("ultimos 15 minutos bons para gameplay")[0] == "priority_marker"
    )
