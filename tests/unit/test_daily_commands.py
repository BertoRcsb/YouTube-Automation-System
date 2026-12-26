import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.application.services.daily_session_store import DailySessionError
from src.interfaces.cli.daily_commands import parse_order

VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "phrase",
    [
        "live finalizada",
        "Live finalizada.",
        "a live finalizada",
        "live finalizou",
        "finalizei a live",
    ],
)
def test_finish_synonyms(phrase):
    assert parse_order(phrase)[0] == "finish"


@pytest.mark.parametrize(
    "phrase",
    [
        f"otimizar o video {VID}",
        f"otimizar o vídeo https://www.youtube.com/watch?v={VID}&t=5s",
        f"otimizar o vídeo https://youtu.be/{VID}?si=abc",
        f"Otimizar o vídeo https://youtube.com/shorts/{VID}",
        f"otimizar o vídeo https://www.youtube.com/live/{VID}?feature=share",
        f"otimizacao maxima do video {VID}",
    ],
)
def test_optimize_extracts_video_id(phrase):
    action, _, updates = parse_order(phrase)
    assert action == "optimize"
    assert updates["video_id"] == VID


@pytest.mark.parametrize(
    "phrase",
    [
        "otimizar o vídeo",
        "otimizar o vídeo curto",
        "otimizar o vídeo https://example.com/watch?v=" + VID,
    ],
)
def test_optimize_rejects_invalid_target(phrase):
    with pytest.raises(DailySessionError):
        parse_order(phrase)


def test_existing_orders_unchanged():
    assert parse_order("preparar a live")[0] == "prepare"
    assert parse_order("live ativa")[0] == "activate"
    assert parse_order("publicar")[0] == "publish"
    assert parse_order("preparar os shorts e os cortes")[:2] == ("media", ("shorts", "cuts"))


@pytest.mark.parametrize(
    "phrase",
    [
        "o cenário de hoje é Guerra urbana em Manhattan, tomando o porto.",
        "O cenario de hoje e Guerra urbana em Manhattan, tomando o porto",
        "cenário de hoje é Guerra urbana em Manhattan, tomando o porto",
    ],
)
def test_scenario_order_keeps_original_text(phrase):
    action, _, updates = parse_order(phrase)
    assert action == "context"
    assert updates == {"scenario": "Guerra urbana em Manhattan, tomando o porto"}


def test_owner_segments_parse_and_validate():
    from src.interfaces.cli.daily_commands import parse_segments

    assert parse_segments(("01:12:30-01:13:20", "5:00-5:45", "90-130")) == [
        {"start_s": 4350.0, "end_s": 4400.0},
        {"start_s": 300.0, "end_s": 345.0},
        {"start_s": 90.0, "end_s": 130.0},
    ]
    for bad in ("01:00-00:59", "10-12", "00:00-03:01", "1:2:3:4-5", "abc"):
        with pytest.raises(DailySessionError):
            parse_segments((bad,))


def test_owner_cuts_parse_montages_and_enforce_bounds():
    from src.interfaces.cli.daily_commands import parse_cuts

    assert parse_cuts(("10:00-16:00", "20:00-22:00,30:00-32:00")) == [
        [{"start_s": 600.0, "end_s": 960.0}],
        [{"start_s": 1200.0, "end_s": 1320.0}, {"start_s": 1800.0, "end_s": 1920.0}],
    ]
    for bad in ("10:00-12:00", "10:00-30:00", "10:00-16:00,12:00-18:00", "16:00-10:00", ",", "abc"):
        with pytest.raises(DailySessionError):
            parse_cuts((bad,))


def test_owner_gameplay_montage_needs_twenty_to_thirty_five_minutes():
    from src.application.services.daily_media_limits import GAMEPLAY_MAX, GAMEPLAY_MIN
    from src.interfaces.cli.daily_commands import parse_cuts

    ok = "10:00-20:00,30:00-42:00"  # 22 minutes
    assert (
        len(parse_cuts((ok,), minimum=GAMEPLAY_MIN, maximum=GAMEPLAY_MAX, label="gameplay")[0]) == 2
    )
    thirty = "10:00-25:00,30:00-45:00"  # 30 minutes
    assert (
        len(parse_cuts((thirty,), minimum=GAMEPLAY_MIN, maximum=GAMEPLAY_MAX, label="gameplay")[0])
        == 2
    )
    for bad in ("10:00-20:00", "10:00-46:00"):  # 10 and 36 minutes
        with pytest.raises(DailySessionError):
            parse_cuts((bad,), minimum=GAMEPLAY_MIN, maximum=GAMEPLAY_MAX, label="gameplay")


_ARC = "00:12:10-00:19:40,00:23:05-00:38:20"  # 1365 s
_ARC_PARSED = [[{"start_s": 730.0, "end_s": 1180.0}, {"start_s": 1385.0, "end_s": 2300.0}]]


def test_gameplay_opening_parses_and_needs_eight_to_fifteen_seconds():
    """Spec 007 RF-10: `--abertura` may repeat a moment of the arc; only its length is bound."""
    from src.interfaces.cli.daily_commands import parse_opening

    # 31:02 sits inside the second arc interval: overlap is allowed.
    assert parse_opening("00:31:02-00:31:14", _ARC_PARSED) == {"start_s": 1862.0, "end_s": 1874.0}
    assert parse_opening("31:02-31:10", _ARC_PARSED) == {"start_s": 1862.0, "end_s": 1870.0}
    assert parse_opening("31:02-31:17", _ARC_PARSED) == {"start_s": 1862.0, "end_s": 1877.0}
    assert parse_opening(None, _ARC_PARSED) is None
    for bad in ("31:02-31:09", "31:02-31:18", "31:14-31:02"):
        with pytest.raises(DailySessionError, match="precisa ter de 8 a 15 s"):
            parse_opening(bad, _ARC_PARSED)
    for bad in ("31:02", "31:02-31:10-31:14", "abc-def"):
        with pytest.raises(DailySessionError, match="inválid"):
            parse_opening(bad, _ARC_PARSED)


@pytest.mark.parametrize(
    ("montages", "reason"),
    [
        ([], "junto de --gameplay"),
        ([*_ARC_PARSED, *_ARC_PARSED], "uma única gameplay"),
        # 2090 s alone fit the format; the 12 s opening takes it over the maximum.
        ([[{"start_s": 600.0, "end_s": 2690.0}]], "soma 2102s; o máximo é 2100s"),
    ],
)
def test_gameplay_opening_needs_one_montage_that_still_fits_with_it(montages, reason):
    from src.interfaces.cli.daily_commands import parse_opening

    with pytest.raises(DailySessionError, match=reason):
        parse_opening("00:31:02-00:31:14", montages)


def test_gameplay_montage_up_to_the_maximum_is_accepted_with_opening():
    from src.interfaces.cli.daily_commands import parse_opening

    montage = [[{"start_s": 0.0, "end_s": 2090.0}]]  # 2090 s + 10 s opening = 2100 s
    assert parse_opening("00:31:02-00:31:12", montage) == {"start_s": 1862.0, "end_s": 1872.0}
    with pytest.raises(DailySessionError, match="o máximo é 2100s"):
        parse_opening("00:31:02-00:31:12", [[{"start_s": 0.0, "end_s": 2091.0}]])


def _recording_daily(monkeypatch, tmp_path) -> list:
    """Run the real Click command against a recording workflow; no session store is touched."""
    from src.interfaces.cli import daily_commands, live_priority_commands

    calls: list = []

    class Store:
        def __init__(self, *_args):
            pass

        def select(self, session_id, *, purpose):
            return session_id or "sessao-1"

    class Workflow:
        def __init__(self, *_args):
            pass

        def set_owner_cuts(self, session_id, cuts, *, key="owner_cuts"):
            calls.append((session_id, key, cuts))

        def prepare_media(self, session_id, *, kinds, **_kwargs):
            calls.append((session_id, "prepare_media", tuple(kinds)))
            return {"status": "READY_FOR_REVIEW"}

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr(daily_commands, "DailySessionStore", Store)
    monkeypatch.setattr(daily_commands, "DailyWorkflow", Workflow)
    monkeypatch.setattr(
        live_priority_commands, "snapshot", lambda *_args: {"status": "NOT_TRACKED"}
    )
    return calls


def _daily(*args: str):
    from click.testing import CliRunner

    from src.interfaces.cli import daily_commands

    return CliRunner().invoke(daily_commands.daily, list(args))


def test_abertura_is_recorded_in_the_session_with_the_gameplay(monkeypatch, tmp_path):
    calls = _recording_daily(monkeypatch, tmp_path)
    result = _daily("preparar a gameplay", "--gameplay", _ARC, "--abertura", "00:31:02-00:31:14")
    assert result.exit_code == 0, result.output
    assert calls == [
        ("sessao-1", "owner_gameplay", _ARC_PARSED),
        ("sessao-1", "owner_gameplay_opening", [[{"start_s": 1862.0, "end_s": 1874.0}]]),
        ("sessao-1", "prepare_media", ("gameplay",)),
    ]


def test_new_gameplay_without_abertura_drops_the_previous_opening(monkeypatch, tmp_path):
    calls = _recording_daily(monkeypatch, tmp_path)
    result = _daily("preparar a gameplay", "--gameplay", _ARC)
    assert result.exit_code == 0, result.output
    assert ("sessao-1", "owner_gameplay_opening", []) in calls


@pytest.mark.parametrize(
    "args",
    [
        ("preparar a gameplay", "--abertura", "00:31:02-00:31:14"),
        ("preparar os cortes", "--corte", "10:00-16:00", "--abertura", "00:31:02-00:31:14"),
        ("live finalizada", "--abertura", "00:31:02-00:31:14"),
    ],
)
def test_abertura_is_refused_without_gameplay(monkeypatch, tmp_path, args):
    calls = _recording_daily(monkeypatch, tmp_path)
    result = _daily(*args)
    assert result.exit_code != 0
    assert "Use --abertura somente junto de --gameplay" in result.output
    assert calls == []


def test_abertura_out_of_bounds_is_refused_before_touching_the_session(monkeypatch, tmp_path):
    calls = _recording_daily(monkeypatch, tmp_path)
    result = _daily("preparar a gameplay", "--gameplay", _ARC, "--abertura", "00:31:02-00:31:22")
    assert result.exit_code != 0
    assert "precisa ter de 8 a 15 s" in result.output
    assert calls == []


@pytest.mark.parametrize("phrase", ["medir o canal", "Medir o canal.", "  medir  o  canal "])
def test_measure_order_is_recognized(phrase):
    """Spec 007 RF-12."""
    assert parse_order(phrase) == ("measure", (), {})


def test_measure_order_does_not_shadow_the_social_metrics_order():
    assert parse_order("medir redes")[0] == "social_metrics"
    with pytest.raises(DailySessionError):
        parse_order("medir")


def _measuring_daily(monkeypatch, tmp_path, measure=None) -> tuple[list, dict]:
    """`_recording_daily` plus stand-ins for the YouTube client, Analytics and the service."""
    from src.application.services.learning import age_metrics
    from src.infrastructure.youtube import youtube_analytics_client
    from src.interfaces.cli import daily_commands

    calls = _recording_daily(monkeypatch, tmp_path)
    seen: dict = {}

    async def read_client():
        return SimpleNamespace(credentials="credenciais")

    class Analytics:
        def __init__(self, credentials):
            seen["credentials"] = credentials

    async def recorded(client, analytics, *, channel_id, base_dir):
        seen.update(client=client, analytics=analytics, channel_id=channel_id, base_dir=base_dir)
        return {"status": "MEDIDO", "avisos": [], "placar": {"faltando": []}}

    monkeypatch.delenv("YOUTUBE_EXPECTED_CHANNEL_ID", raising=False)
    monkeypatch.setattr(daily_commands, "_read_client", read_client)
    monkeypatch.setattr(youtube_analytics_client, "YouTubeAnalyticsClient", Analytics)
    monkeypatch.setattr(age_metrics, "measure_channel", measure or recorded)
    seen["analytics_class"] = Analytics
    return calls, seen


def test_medir_o_canal_measures_into_the_learning_folder_without_touching_a_session(
    monkeypatch, tmp_path
):

    calls, seen = _measuring_daily(monkeypatch, tmp_path)

    result = _daily("medir o canal")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "MEDIDO"
    assert seen["channel_id"] == "UC6nfEaEIdeBvJzt_jTfE0Dw"
    assert seen["base_dir"] == tmp_path.resolve() / "learning"
    assert isinstance(seen["analytics"], seen["analytics_class"])
    assert seen["credentials"] == "credenciais"
    # No session is selected and nothing is prepared or published.
    assert calls == []


def test_medir_o_canal_records_numbers_and_a_second_order_adds_nothing(monkeypatch, tmp_path):
    """Spec 007 CA-12 through the order itself: the real service with stand-in clients."""
    from datetime import date
    from functools import partial

    from src.application.ports.youtube_gateway import YouTubeChannelData, YouTubeVideoData
    from src.application.services.learning import age_metrics
    from src.application.services.learning.ledger_store import load_ledger
    from src.infrastructure.youtube import youtube_analytics_client
    from src.interfaces.cli import daily_commands

    calls = _recording_daily(monkeypatch, tmp_path)
    monkeypatch.delenv("YOUTUBE_EXPECTED_CHANNEL_ID", raising=False)
    videos = {
        video_id: YouTubeVideoData(
            video_id,
            f"Título de {video_id}",
            published_at="2026-12-08T20:00:00Z",
            duration_seconds=26.0,
            privacy_status=privacy,
        )
        for video_id, privacy in (("short-12d", "public"), ("privado", "private"))
    }

    class Client:  # read calls only: any write would be an AttributeError
        credentials = "credenciais"

        async def get_authenticated_channel(self):
            return YouTubeChannelData(
                "UC6nfEaEIdeBvJzt_jTfE0Dw", "Canal", uploads_playlist_id="UU_envios"
            )

        async def list_channel_videos(self, _uploads):
            return list(videos.values()), 1

        async def enrich_video_metadata(self, video_ids):
            return {video_id: videos[video_id] for video_id in video_ids}

        async def list_live_broadcasts(self, **_options):
            return []

    class Analytics:
        def __init__(self, _credentials):
            pass

        async def get_video_metrics(self, video_ids, start, end):
            assert video_ids == ["short-12d"]
            views = 60 * (end - start).days
            return [{"video": "short-12d", "views": views, "estimatedMinutesWatched": 9}]

        async def get_channel_totals(self, _start, _end):
            return {
                "views": 1800,
                "estimatedMinutesWatched": 2010,
                "subscribersGained": 5,
                "subscribersLost": 1,
            }

    async def read_client():
        return Client()

    monkeypatch.setattr(daily_commands, "_read_client", read_client)
    monkeypatch.setattr(youtube_analytics_client, "YouTubeAnalyticsClient", Analytics)
    # Only the clock is fixed: twelve days after the publication, in the Analytics calendar.
    monkeypatch.setattr(
        age_metrics,
        "measure_channel",
        partial(age_metrics.measure_channel, today=date(2026, 12, 20)),
    )

    first = _daily("medir o canal")

    assert first.exit_code == 0, first.output
    payload = json.loads(first.stdout)
    assert payload["status"] == "MEDIDO"
    assert payload["placar"]["canal"]["semana"]["horas"] == 33.5
    learning = tmp_path / "learning"
    views = load_ledger("shorts_performance", base_dir=learning)["short-12d:views"]["observations"]
    assert [(row["dimensions"]["age_days"], row["value"]) for row in views] == [(2, 120), (7, 420)]
    before = {path.name: path.read_bytes() for path in learning.glob("*.json")}
    assert len(before) == 6
    assert not any("privado" in content.decode() for content in before.values())

    second = _daily("medir o canal")

    assert second.exit_code == 0, second.output
    assert json.loads(second.stdout)["coleta"]["observacoes_gravadas"] == 0
    assert {path.name: path.read_bytes() for path in learning.glob("*.json")} == before
    assert calls == []


def test_medir_o_canal_with_analytics_down_is_partial_and_never_an_error(monkeypatch, tmp_path):
    from src.infrastructure.youtube import youtube_analytics_client
    from src.interfaces.cli import daily_commands

    # The real service runs here; only the remote clients are stand-ins.
    _recording_daily(monkeypatch, tmp_path)
    monkeypatch.delenv("YOUTUBE_EXPECTED_CHANNEL_ID", raising=False)

    class Client:
        credentials = "credenciais"

        async def get_authenticated_channel(self):
            return SimpleNamespace(
                youtube_channel_id="UC6nfEaEIdeBvJzt_jTfE0Dw", uploads_playlist_id="UU_envios"
            )

    async def read_client():
        return Client()

    def unavailable(_credentials):
        raise RuntimeError("discovery do Analytics indisponível")

    monkeypatch.setattr(daily_commands, "_read_client", read_client)
    monkeypatch.setattr(youtube_analytics_client, "YouTubeAnalyticsClient", unavailable)

    result = _daily("medir o canal")

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["status"] == "PARCIAL"
    assert [row["etapa"] for row in payload["falhas"]] == ["analytics"]
    assert payload["placar"]["canal"]["semana"]["views"] is None
    assert "⚠" in result.stderr


def test_medir_o_canal_with_the_login_down_is_partial_and_never_an_error(monkeypatch, tmp_path):
    from src.infrastructure.youtube import youtube_analytics_client
    from src.interfaces.cli import daily_commands

    _recording_daily(monkeypatch, tmp_path)
    monkeypatch.delenv("YOUTUBE_EXPECTED_CHANNEL_ID", raising=False)

    async def read_client():
        # What an expired refresh token looks like when the client is built.
        raise RuntimeError("OAuth authentication failed: invalid_grant")

    analytics_built: list = []
    monkeypatch.setattr(daily_commands, "_read_client", read_client)
    monkeypatch.setattr(youtube_analytics_client, "YouTubeAnalyticsClient", analytics_built.append)

    result = _daily("medir o canal")

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["status"] == "PARCIAL"
    assert payload["falhas"] == [
        {"etapa": "canal", "erro": "RuntimeError: OAuth authentication failed: invalid_grant"}
    ]
    # The scoreboard still comes out of what is recorded; nothing is asked or written.
    assert payload["placar"]["canal"]["semana"]["views"] is None
    assert analytics_built == []
    assert not (tmp_path / "learning").exists()
    assert "⚠" in result.stderr


def test_medir_o_canal_refuses_options_of_other_orders(monkeypatch, tmp_path):
    async def unexpected(*_args, **_kwargs):
        raise AssertionError("a medição não deveria rodar")

    calls, _seen = _measuring_daily(monkeypatch, tmp_path, measure=unexpected)

    result = _daily("medir o canal", "--no-publish")

    assert result.exit_code != 0
    assert "Use --no-publish somente com `live finalizada`" in result.output
    assert calls == []


def test_measurement_is_wired_only_to_its_own_order():
    """Spec 007 RF-12: only the explicit measurement order runs ledger collection."""
    import ast
    import io
    import tokenize

    source = Path(__file__).resolve().parents[2] / "src"

    def references_age_metrics(path):
        tokens = tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline)
        # Keep code and string literals (including dynamic import paths), but not
        # comments describing compatible conventions, as in spec 030.
        return any(
            token.type != tokenize.COMMENT and re.search(r"\bage_metrics\b", token.string)
            for token in tokens
        )

    users = sorted(
        path.relative_to(source).as_posix()
        for path in source.rglob("*.py")
        if path.name != "age_metrics.py" and references_age_metrics(path)
    )
    assert users == ["interfaces/cli/daily_commands.py"]

    # Verify dispatch as well as the module dependency. A second call from
    # preparar a live or another daily action would violate the isolation.
    module = ast.parse((source / users[0]).read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(module)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_measure"
    ]
    assert len(calls) == 1
    guarded = [
        node
        for node in ast.walk(module)
        if isinstance(node, ast.If)
        and ast.unparse(node.test) == "action == 'measure'"
        and any(calls[0] is child for statement in node.body for child in ast.walk(statement))
    ]
    assert len(guarded) == 1


# --- ajustar texto do short (spec 018, T33) -----------------------------------------

SHORT_ID = "149cec22b54b23b0e3c8"


def test_parse_order_ajustar_texto_do_short_usa_o_id_do_candidato():
    assert parse_order(f"ajustar texto do short {SHORT_ID}") == (
        "short_text",
        (),
        {"candidate_id": SHORT_ID},
    )


@pytest.mark.parametrize(
    "phrase",
    ["ajustar texto do short", "ajustar texto do short abc", "ajustar texto do short 149cec22"],
)
def test_parse_order_ajustar_texto_do_short_pede_o_id(phrase):
    with pytest.raises(DailySessionError, match="ID de 20 caracteres"):
        parse_order(phrase)


def _short_text_daily(monkeypatch, tmp_path) -> list:
    """Real Click command over fake store and workflow: records what reaches the workflow."""
    from src.interfaces.cli import daily_commands

    calls: list = []

    class Store:
        def __init__(self, *_args):
            pass

        def select(self, session_id, *, purpose):
            calls.append(("select", purpose))
            return session_id or "sessao-1"

        def load(self, session_id):
            return {"phase": "PREPARED", "status": "PREPARED"}

    class Workflow:
        def __init__(self, *_args):
            pass

        def set_candidate_text(self, session_id, candidate_id, *, title_hook, description):
            calls.append((session_id, candidate_id, title_hook, description))
            return {
                "session_id": session_id,
                "candidate_id": candidate_id,
                "title": f"{title_hook} #armareforger",
                "description": description,
                "text_source": "dono",
            }

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr(daily_commands, "DailySessionStore", Store)
    monkeypatch.setattr(daily_commands, "DailyWorkflow", Workflow)
    return calls


def test_cli_ajustar_texto_do_short_chega_ao_workflow(monkeypatch, tmp_path):
    calls = _short_text_daily(monkeypatch, tmp_path)
    result = _daily(
        f"ajustar texto do short {SHORT_ID}",
        "--titulo-short",
        "Essa explosão estourou do meu lado!",
        "--descricao",
        "Nesta cena o squad segurou a ponte.",
        "--session-id",
        "sessao-2",
    )
    assert result.exit_code == 0, result.output
    assert calls == [
        ("select", "short_text"),
        (
            "sessao-2",
            SHORT_ID,
            "Essa explosão estourou do meu lado!",
            "Nesta cena o squad segurou a ponte.",
        ),
    ]
    assert '"text_source": "dono"' in result.output


@pytest.mark.parametrize(
    "extra",
    [
        ["--titulo-short", "Gancho bom"],
        ["--descricao", "Texto bom"],
    ],
)
def test_cli_ajustar_texto_do_short_exige_gancho_e_descricao(monkeypatch, tmp_path, extra):
    calls = _short_text_daily(monkeypatch, tmp_path)
    result = _daily(f"ajustar texto do short {SHORT_ID}", *extra)
    assert result.exit_code != 0
    assert "Informe --titulo-short e --descricao" in result.output
    assert all(call[0] == "select" for call in calls)  # the workflow was never reached


def test_cli_titulo_short_sem_trecho_continua_recusado_nas_outras_ordens(monkeypatch, tmp_path):
    _short_text_daily(monkeypatch, tmp_path)
    result = _daily("preparar os shorts", "--titulo-short", "Gancho bom")
    assert result.exit_code != 0
    assert "Use --titulo-short junto com --trecho ou --gameplay." in result.output


def test_cli_descricao_recusado_fora_de_variar_texto_e_ajustar_short(monkeypatch, tmp_path):
    _short_text_daily(monkeypatch, tmp_path)
    result = _daily("status", "--descricao", "Texto")
    assert result.exit_code != 0
    assert "Use --evento, --descricao e --tipo somente com `variar texto`" in result.output


# --- spec 018, T36: `iniciar` e `finalizar` ---------------------------------------------


@pytest.mark.parametrize("phrase", ["iniciar", "Iniciar a live.", "  iniciar   a live "])
def test_iniciar_synonyms_map_to_start(phrase):
    assert parse_order(phrase) == ("start", (), {})


@pytest.mark.parametrize("phrase", ["finalizar", "Finalizar a live.", "finalizar  a live"])
def test_finalizar_synonyms_map_to_finish_with_summary(phrase):
    assert parse_order(phrase) == ("finish", (), {"resumo": True})


def test_live_ativa_and_live_finalizada_keep_their_old_parse():
    assert parse_order("live ativa") == ("activate", (), {})
    assert parse_order("live iniciada") == ("activate", (), {})
    assert parse_order("A live iniciada.") == ("activate", (), {})
    assert parse_order("live finalizada") == ("finish", (), {})


def _iniciar_fakes(monkeypatch, tmp_path, *, state, preflight=None, publication=None):
    """Real Click command over fake store and workflow; records what would touch the YouTube."""
    import copy

    from src.interfaces.cli import daily_commands, live_priority_commands

    calls: list = []

    class Store:
        def __init__(self, *_args):
            pass

        def select(self, session_id, *, purpose):
            calls.append(("select", purpose))
            return session_id or "sessao-1"

        def load(self, session_id):
            return {**copy.deepcopy(state), "session_id": session_id}

        def directory(self, session_id):
            path = tmp_path / session_id
            path.mkdir(parents=True, exist_ok=True)
            return path

    class Workflow:
        def __init__(self, *_args):
            pass

        def activate(self, session_id, *, publication, wait_seconds):
            calls.append(("activate", session_id))
            return {"session_id": session_id, "status": "VERIFIED", "live_id": "LIVE123"}

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr(daily_commands, "DailySessionStore", Store)
    monkeypatch.setattr(daily_commands, "DailyWorkflow", Workflow)
    if preflight is not None:
        monkeypatch.setattr(daily_commands, "start_preflight", preflight)
    monkeypatch.setattr(
        daily_commands,
        "_publication",
        lambda *_: calls.append(("publication",)) or publication or "PUB",
    )

    async def verified_clock(*_args):
        return {"status": "CLOCK_CONFIRMED", "clock_confirmed": True}

    monkeypatch.setattr(live_priority_commands, "bind_start", verified_clock)
    return calls


def _today() -> str:
    from datetime import datetime

    from src.application.services.daily_session_store import SAO_PAULO

    return datetime.now(SAO_PAULO).date().isoformat()


def _state_ready_for_live() -> dict:
    return {
        "session_id": "sessao-1",
        "channel_id": "canal",
        "date": _today(),
        "phase": "PREPARED",
        "status": "PREPARED",
        "live_package": None,
        "art": {},
    }


def _ok_preflight(state, *, today, storage, **_kwargs):
    return {"status": "OK", "checks": [{"nome": "sessao", "status": "OK", "detalhe": "ok"}]}


def test_iniciar_uses_the_activate_purpose_when_choosing_the_session(monkeypatch, tmp_path):
    calls = _iniciar_fakes(
        monkeypatch, tmp_path, state=_state_ready_for_live(), preflight=_ok_preflight
    )
    result = _daily("iniciar")
    assert result.exit_code == 0, result.output
    assert ("select", "activate") in calls


def test_iniciar_so_checar_never_activates_nor_builds_the_publication(monkeypatch, tmp_path):
    calls = _iniciar_fakes(
        monkeypatch, tmp_path, state=_state_ready_for_live(), preflight=_ok_preflight
    )
    result = _daily("iniciar", "--so-checar")
    assert result.exit_code == 0, result.output
    assert not [call for call in calls if call[0] in {"activate", "publication"}]
    payload = json.loads(result.stdout)
    assert payload["status"] == "CONFERENCIA"
    assert payload["preflight"]["status"] == "OK"


def test_iniciar_blocked_preflight_does_not_activate(monkeypatch, tmp_path):
    # No live package and no cover: the real preflight blocks before any write.
    calls = _iniciar_fakes(monkeypatch, tmp_path, state=_state_ready_for_live())
    result = _daily("iniciar")
    assert result.exit_code != 0
    assert "Live não iniciada" in result.output
    assert "pacote da live não foi preparado" in result.output
    assert not [call for call in calls if call[0] in {"activate", "publication"}]
    assert '"NAO_INICIADA"' in result.stdout


def test_iniciar_ok_preflight_activates_and_reports_the_preflight(monkeypatch, tmp_path):
    calls = _iniciar_fakes(
        monkeypatch, tmp_path, state=_state_ready_for_live(), preflight=_ok_preflight
    )
    result = _daily("iniciar")
    assert result.exit_code == 0, result.output
    assert ("activate", "sessao-1") in calls
    payload = json.loads(result.stdout)
    assert payload["status"] == "VERIFIED"
    assert payload["preflight"]["status"] == "OK"


@pytest.mark.parametrize("phrase", ["live ativa", "live finalizada", "publicar"])
def test_so_checar_is_refused_outside_iniciar(monkeypatch, tmp_path, phrase):
    calls = _iniciar_fakes(monkeypatch, tmp_path, state=_state_ready_for_live())
    result = _daily(phrase, "--so-checar")
    assert result.exit_code != 0
    assert "Use --so-checar somente com `iniciar`." in result.output
    assert not [call for call in calls if call[0] in {"activate", "publication"}]


def _finalizar_fakes(monkeypatch, tmp_path, *, summary_error=None):
    from src.application.graphs import daily_graph
    from src.interfaces.cli import daily_commands

    calls: list = []
    state = {
        "session_id": "sessao-1",
        "channel_id": "canal",
        "date": _today(),
        "phase": "POST_PROCESSING",
        "status": "POST_PROCESSING",
        "candidates": {},
        "formats": {"shorts": "READY_FOR_REVIEW"},
        "finish_result": {
            "live_id": "LIVE123",
            "source_status": "DISPONÍVEL",
            "source": {"duration_seconds": 5400, "height": 1080},
        },
    }

    class Store:
        def __init__(self, *_args):
            pass

        def select(self, session_id, *, purpose):
            calls.append(("select", purpose))
            return session_id or "sessao-1"

        def load(self, session_id):
            return {**state, "session_id": session_id}

        def directory(self, session_id):
            path = tmp_path / session_id
            path.mkdir(parents=True, exist_ok=True)
            return path

    def run_post_live(workflow, *, session_id, **_kwargs):
        calls.append(("post_live", session_id))
        return {"session_id": session_id, "status": "READY_FOR_REVIEW"}

    class Workflow:
        def __init__(self, *_args):
            pass

        def finish(self, session_id, *, sources, live_id):
            calls.append(("finish", session_id))
            return {"session_id": session_id, "status": "ENCERRADA"}

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr(daily_commands, "DailySessionStore", Store)
    monkeypatch.setattr(daily_commands, "DailyWorkflow", Workflow)
    monkeypatch.setattr(daily_commands, "_reader_available", lambda: True)
    monkeypatch.setattr(daily_graph, "run_post_live", run_post_live)
    if summary_error is not None:

        def broken(*_args, **_kwargs):
            raise summary_error

        monkeypatch.setattr(daily_commands, "finish_summary", broken)
    return calls


def test_finalizar_returns_the_summary_and_writes_resumo_md(monkeypatch, tmp_path):
    calls = _finalizar_fakes(monkeypatch, tmp_path)
    result = _daily("finalizar")
    assert result.exit_code == 0, result.output
    assert ("post_live", "sessao-1") in calls
    payload = json.loads(result.stdout)
    assert payload["resumo"]["sessao"] == "sessao-1"
    assert payload["resumo"]["live_id"] == "LIVE123"
    assert "resumo_erro" not in payload
    text = (tmp_path / "sessao-1" / "resumo.md").read_text(encoding="utf-8")
    assert text.startswith("# Resumo da live LIVE123")


def test_finalizar_so_encerrar_has_no_summary(monkeypatch, tmp_path):
    calls = _finalizar_fakes(monkeypatch, tmp_path)
    result = _daily("finalizar", "--so-encerrar")
    assert result.exit_code == 0, result.output
    assert ("finish", "sessao-1") in calls
    assert not [call for call in calls if call[0] == "post_live"]
    payload = json.loads(result.stdout)
    assert "resumo" not in payload
    assert not (tmp_path / "sessao-1" / "resumo.md").exists()


def test_finalizar_survives_a_summary_failure(monkeypatch, tmp_path):
    calls = _finalizar_fakes(monkeypatch, tmp_path, summary_error=RuntimeError("falha de teste"))
    result = _daily("finalizar")
    assert result.exit_code == 0, result.output
    assert ("post_live", "sessao-1") in calls
    payload = json.loads(result.stdout)
    assert payload["status"] == "READY_FOR_REVIEW"
    assert payload["resumo_erro"] == "RuntimeError: falha de teste"
    assert "resumo" not in payload
    assert not (tmp_path / "sessao-1" / "resumo.md").exists()
