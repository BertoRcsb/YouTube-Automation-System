"""Testes das ordens de melhoria contínua da CLI (spec 017).

Tudo roda em ``tmp_path``. Nada chama YouTube, Codex, Gemini ou OpenAI: a publicação
é um fake e as etapas da rotina são substituídas por funções que só registram a chamada.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from src.application.services.daily_session_store import DailySessionError
from src.application.services.learning import reach
from src.application.services.market_study import VIDIQ_TOOL_COSTS
from src.application.services.standing_order import StandingOrderStore
from src.infrastructure.youtube.youtube_reporting_client import ReportingApiDisabled
from src.interfaces.cli import daily_commands, improvement_commands
from src.interfaces.cli.daily_commands import parse_order
from src.interfaces.cli.improvement_commands import (
    apply_prepared_covers,
    cover_prepare,
    improve,
    standing_authorize,
    standing_pause,
)

SP = ZoneInfo("America/Sao_Paulo")
CHANNEL = "UC_improvement_test_channel"


# --- helpers ----------------------------------------------------------------------


@pytest.fixture
def no_tty(monkeypatch):
    """pytest já não dá um terminal; garante stdin não interativo mesmo sob -s."""
    monkeypatch.setattr(improvement_commands.sys, "stdin", io.StringIO())


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_PATH", str(storage))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", CHANNEL)
    return storage


def _write_covers(storage, videos: dict) -> None:
    inventory = storage / "channel_inventory"
    inventory.mkdir(parents=True, exist_ok=True)
    document = {"version": 1, "audited_at": "2026-12-11T10:00:00+00:00", "videos": videos}
    (inventory / "covers.json").write_text(json.dumps(document), encoding="utf-8")


def _write_videos(storage, rows: list[dict]) -> None:
    inventory = storage / "channel_inventory"
    inventory.mkdir(parents=True, exist_ok=True)
    (inventory / "videos.json").write_text(json.dumps(rows), encoding="utf-8")


def _days_ago(days: int) -> str:
    return (datetime.now(SP) - timedelta(days=days)).isoformat()


def _write_package(storage, video_id: str) -> None:
    folder = storage / "cover_packages" / video_id
    folder.mkdir(parents=True, exist_ok=True)
    cover = folder / "cover.jpg"
    Image.new("RGB", (64, 36), (200, 30, 30)).save(cover, "JPEG")
    package = {
        "kind": "cover",
        "existing_video_id": video_id,
        "channel_id": CHANNEL,
        "session_id": f"cover-{video_id}",
        "run_id": f"cover-{video_id}",
        "local_date": datetime.now(SP).date().isoformat(),
        "thumbnail_path": str(cover),
        "thumbnail_sha256": hashlib.sha256(cover.read_bytes()).hexdigest(),
        "report": {"status": "READY_FOR_REVIEW"},
    }
    (folder / "package-1.json").write_text(json.dumps(package), encoding="utf-8")


class FakePublication:
    """Substitui o DailyPublication: registra as chamadas e nunca escreve no canal."""

    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.registered: list[str] = []
        self.applied: list[tuple[str, str]] = []

    def register_cover(self, *, state, package_path):
        self.registered.append(package_path)
        return "order-1"

    def apply_cover(self, *, order_id, state, video_id):
        self.applied.append((order_id, video_id))
        if self.error is not None:
            raise self.error
        return {"status": "VERIFIED"}


@pytest.fixture
def steps(monkeypatch):
    """Troca as etapas da rotina por funções falsas que registram a chamada."""
    calls: dict[str, list] = {"audit": [], "prepare": [], "apply": []}

    def fake_audit(storage, channel, read_client):
        calls["audit"].append(channel)
        return {"status": "AUDITADO"}

    def fake_prepare(storage, channel, quantity):
        calls["prepare"].append(quantity)
        return {"status": "PREPARADO", "pacotes": []}

    def fake_apply(storage, publication, *, allow=None, on_applied=None):
        calls["apply"].append(
            {"allow": allow, "on_applied": on_applied, "publication": publication}
        )
        return {"status": "NADA_A_APLICAR", "aplicadas": [], "falhas": [], "recusadas": []}

    monkeypatch.setattr(improvement_commands, "cover_audit", fake_audit)
    monkeypatch.setattr(improvement_commands, "cover_prepare", fake_prepare)
    monkeypatch.setattr(improvement_commands, "apply_prepared_covers", fake_apply)
    return calls


def _improve(storage, *, shadow=False, measure=None):
    return improve(
        storage,
        CHANNEL,
        shadow=shadow,
        read_client=lambda: None,
        publication=lambda: None,
        measure=measure or (lambda _storage, _channel: {"status": "MEDIDO"}),
    )


def _authorize_directly(storage, **kwargs):
    return StandingOrderStore(base=storage / "authority" / "standing").authorize(**kwargs)


# --- 1. parser --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("phrase", "action"),
    [
        ("auditar as capas", "cover_audit"),
        ("preparar capas", "cover_prepare"),
        ("receber capas", "cover_receive"),
        ("aplicar capas", "cover_apply"),
        ("autorizar melhoria contínua", "standing_authorize"),
        ("autorizar melhoria continua", "standing_authorize"),
        ("pausar melhoria contínua", "standing_pause"),
        ("pausar melhoria continua", "standing_pause"),
        ("melhorar o canal", "improve"),
        ("Melhorar o canal.", "improve"),
    ],
)
def test_parse_order_reconhece_as_frases_de_melhoria(phrase, action):
    assert parse_order(phrase)[0] == action


# --- 2. CLI: flags -----------------------------------------------------------------


def test_cli_sombra_com_outra_ordem_da_erro(cli_env):
    from click.testing import CliRunner

    out = CliRunner().invoke(daily_commands.daily, ["status", "--sombra"])
    assert out.exit_code != 0
    assert "Use --sombra somente com `melhorar o canal`" in out.output


def test_cli_confirmo_limites_com_outra_ordem_da_erro(cli_env):
    from click.testing import CliRunner

    out = CliRunner().invoke(daily_commands.daily, ["status", "--confirmo-limites"])
    assert out.exit_code != 0
    assert "Use --confirmo-limites somente com" in out.output


def test_cli_quantidade_aceita_em_preparar_capas(cli_env, monkeypatch):
    from click.testing import CliRunner

    received: list[tuple[str, dict]] = []

    def fake_run(action, **kwargs):
        received.append((action, kwargs))
        return {"ok": True}

    monkeypatch.setattr(improvement_commands, "run", fake_run)
    out = CliRunner().invoke(daily_commands.daily, ["preparar capas", "--quantidade", "3"])

    assert out.exit_code == 0, out.output
    assert len(received) == 1
    action, kwargs = received[0]
    assert action == "cover_prepare"
    assert kwargs["quantity"] == 3
    assert kwargs["channel"] == CHANNEL


def test_cli_quantidade_recusada_em_aplicar_capas(cli_env, monkeypatch):
    from click.testing import CliRunner

    calls: list = []
    monkeypatch.setattr(improvement_commands, "run", lambda *a, **k: calls.append((a, k)))
    out = CliRunner().invoke(daily_commands.daily, ["aplicar capas", "--quantidade", "3"])

    assert out.exit_code != 0
    assert "Use --quantidade somente com" in out.output
    assert calls == []


# --- 3. ordem permanente -----------------------------------------------------------


def test_autorizar_sem_terminal_e_sem_flag_recusa(tmp_path, no_tty):
    storage = tmp_path / "storage"
    with pytest.raises(DailySessionError, match="Sem terminal interativo"):
        standing_authorize(storage, confirm_limits=False)
    assert not list((storage / "authority" / "standing").glob("*.json"))


def test_autorizar_com_confirmacao_grava_ordem_com_sombra_no_futuro(tmp_path, no_tty):
    storage = tmp_path / "storage"
    out = standing_authorize(storage, confirm_limits=True)

    assert out["status"] == "AUTORIZADA"
    files = list((storage / "authority" / "standing").glob("*.json"))
    assert len(files) == 1
    record = json.loads(files[0].read_text(encoding="utf-8"))
    assert record["id"] == out["id"] == files[0].stem
    assert datetime.fromisoformat(record["shadow_until"]) > datetime.now(SP)
    assert datetime.fromisoformat(out["shadow_until"]) > datetime.now(SP)


def test_pausar_sem_ordem_informa_sem_ordem_ativa(tmp_path):
    out = standing_pause(tmp_path / "storage")
    assert out["status"] == "SEM_ORDEM_ATIVA"


def test_pausar_depois_de_autorizar_desliga_a_ordem(tmp_path, no_tty):
    storage = tmp_path / "storage"
    standing_authorize(storage, confirm_limits=True)
    assert StandingOrderStore(base=storage / "authority" / "standing").active() is not None

    out = standing_pause(storage)

    assert out["status"] == "PAUSADA"
    assert StandingOrderStore(base=storage / "authority" / "standing").active() is None


# --- 4. preparar capas -------------------------------------------------------------


def test_preparar_capas_sem_auditoria_pede_a_auditoria(tmp_path):
    with pytest.raises(DailySessionError, match=re.escape("Rode `auditar as capas`")):
        cover_prepare(tmp_path / "storage", CHANNEL, None)


def test_preparar_capas_sem_provider_ainda_usa_a_caixa_do_gemini(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    _write_covers(storage, {"VID00000001": {"format": "live", "style": "manual_out30"}})

    async def no_providers(self):
        return []

    monkeypatch.setattr(
        "src.infrastructure.ai.registry.ProviderRegistry.image_providers", no_providers
    )
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: None)
    monkeypatch.setattr(
        improvement_commands,
        "load_channel_profile",
        lambda: SimpleNamespace(platform="PS5", game="Arma Reforger"),
    )

    calls = {}

    async def fake_prepare(storage_arg, **kwargs):
        calls.update(kwargs)
        return {"status": "FALHOU", "pacotes": [], "falhas": []}

    monkeypatch.setattr("src.application.services.daily_cover_flow.prepare_covers", fake_prepare)

    out = cover_prepare(storage, CHANNEL, 2)

    assert calls["providers"] == []  # the inbox lane runs even without an automatic generator
    assert "app do Gemini" in out["aviso"]
    assert out["caixa_gemini"].endswith("cover_inbox")


# --- 5. aplicar capas --------------------------------------------------------------


def test_aplicar_capas_sem_pacotes_nada_a_aplicar(tmp_path):
    publication = FakePublication()
    out = apply_prepared_covers(tmp_path / "storage", lambda: publication)
    assert out == {"status": "NADA_A_APLICAR", "aplicadas": [], "falhas": [], "recusadas": []}
    assert publication.registered == [] and publication.applied == []


def test_aplicar_capa_pronta_grava_applied_e_marca_spec014(tmp_path):
    storage = tmp_path / "storage"
    video_id = "VID00000001"
    _write_covers(storage, {video_id: {"format": "live", "style": "manual_out30"}})
    _write_package(storage, video_id)
    publication = FakePublication()

    out = apply_prepared_covers(storage, lambda: publication)

    assert out["status"] == "APLICADO"
    assert out["aplicadas"][0]["video_id"] == video_id
    assert out["aplicadas"][0]["order_id"] == "order-1"
    assert out["falhas"] == [] and out["recusadas"] == []
    assert publication.applied == [("order-1", video_id)]

    applied = json.loads((storage / "cover_packages" / video_id / "applied.json").read_text())
    assert applied["package"] == "package-1.json"
    assert applied["result"]["status"] == "VERIFIED"

    covers = json.loads((storage / "channel_inventory" / "covers.json").read_text())
    assert covers["videos"][video_id]["style"] == "spec014"

    again = apply_prepared_covers(storage, lambda: publication)
    assert again["status"] == "NADA_A_APLICAR"
    assert publication.applied == [("order-1", video_id)]


def test_aplicar_capa_com_erro_no_readback_nao_grava_applied(tmp_path):
    storage = tmp_path / "storage"
    video_id = "VID00000002"
    _write_covers(storage, {video_id: {"format": "video", "style": "manual_out30"}})
    _write_package(storage, video_id)
    publication = FakePublication(error=RuntimeError("readback falhou"))

    out = apply_prepared_covers(storage, lambda: publication)

    assert out["status"] == "NADA_APLICADO"
    assert out["aplicadas"] == []
    assert len(out["falhas"]) == 1
    assert out["falhas"][0]["video_id"] == video_id
    assert out["falhas"][0]["motivo"].startswith("RuntimeError")
    assert not (storage / "cover_packages" / video_id / "applied.json").exists()


def test_aplicar_capa_recusada_pelo_allow_nao_chama_o_canal(tmp_path):
    storage = tmp_path / "storage"
    video_id = "VID00000003"
    _write_package(storage, video_id)
    publication = FakePublication()

    out = apply_prepared_covers(
        storage,
        lambda: publication,
        allow=lambda package: (False, "fora da janela de aplicação"),
    )

    assert out["status"] == "NADA_APLICADO"
    assert out["recusadas"] == [{"video_id": video_id, "motivo": "fora da janela de aplicação"}]
    assert publication.registered == []
    assert publication.applied == []


# --- 6. melhorar o canal -----------------------------------------------------------


def test_melhorar_sem_ordem_fica_em_sombra_e_grava_relatorio(tmp_path, steps):
    storage = tmp_path / "storage"
    report = _improve(storage)

    assert report["modo"] == "SOMBRA"
    assert report["motivo_sombra"] == "sem ordem permanente ativa"
    assert steps["apply"] == []
    assert report["passos"]["aplicar_capas"]["status"] == "SOMBRA"

    path = storage / "improvement" / "reports" / f"{report['date']}.md"
    assert path.is_file()
    assert "SOMBRA" in path.read_text(encoding="utf-8")
    assert str(path) == report["relatorio"]


def test_melhorar_com_flag_sombra_motivo_do_pedido(tmp_path, steps):
    storage = tmp_path / "storage"
    _authorize_directly(storage, shadow_days=0)

    report = _improve(storage, shadow=True)

    assert report["modo"] == "SOMBRA"
    assert report["motivo_sombra"] == "pedido --sombra"
    assert steps["apply"] == []


def test_melhorar_nos_primeiros_dias_da_ordem_fica_em_sombra(tmp_path, steps):
    storage = tmp_path / "storage"
    _authorize_directly(storage)  # shadow_days padrão (3 dias)

    report = _improve(storage)

    assert report["modo"] == "SOMBRA"
    assert report["motivo_sombra"] == "primeiros dias da ordem"
    assert steps["apply"] == []


def test_melhorar_fora_da_sombra_aplica_com_allow_e_on_applied(tmp_path, steps):
    storage = tmp_path / "storage"
    order = _authorize_directly(storage, shadow_days=0)
    _write_videos(
        storage,
        [
            {"id": "OLD0000001", "published_at": _days_ago(30)},
            {"id": "HOLD000001", "published_at": _days_ago(30)},
            {"id": "NEW0000001", "published_at": _days_ago(2)},
        ],
    )
    inventory = storage / "channel_inventory"
    (inventory / "hold.json").write_text(
        json.dumps({"video_ids": ["HOLD000001"]}), encoding="utf-8"
    )
    publication = object()

    report = improve(
        storage,
        CHANNEL,
        shadow=False,
        read_client=lambda: None,
        publication=lambda: publication,
        measure=lambda _storage, _channel: {"status": "MEDIDO"},
    )

    assert report["modo"] == "APLICAR"
    assert report["ordem_permanente"] == order["id"]
    assert steps["prepare"] == [5]
    assert len(steps["apply"]) == 1
    call = steps["apply"][0]
    assert call["publication"]() is publication
    allow = call["allow"]
    on_applied = call["on_applied"]
    assert allow is not None and on_applied is not None

    ok_hold, motivo_hold = allow({"existing_video_id": "HOLD000001"})
    assert "intocável" in motivo_hold and not ok_hold

    ok_new, motivo_new = allow({"existing_video_id": "NEW0000001"})
    assert ok_new is False and "mínimo" in motivo_new

    ok_unknown, motivo_unknown = allow({"existing_video_id": "SEMIDADE001"})
    assert ok_unknown is False and "idade desconhecida" in motivo_unknown

    assert allow({"existing_video_id": "OLD0000001"}) == (True, "ok")

    on_applied({"existing_video_id": "OLD0000001"}, {"video_id": "OLD0000001"})
    usage = StandingOrderStore(base=storage / "authority" / "standing").usage_today()
    assert usage["covers"] == 1


def test_melhorar_com_teto_diario_de_capas_nao_prepara(tmp_path, steps):
    storage = tmp_path / "storage"
    _authorize_directly(storage, shadow_days=0)
    store = StandingOrderStore(base=storage / "authority" / "standing")
    for index in range(1, 6):
        store.record_use("cover", video_id=f"USED{index:07d}")

    report = _improve(storage)

    assert report["modo"] == "APLICAR"
    assert report["passos"]["preparar_capas"]["status"] == "TETO_DIARIO"
    assert steps["prepare"] == []


def test_melhorar_etapa_com_excecao_vira_falhou_sem_parar_as_outras(tmp_path, steps, monkeypatch):
    storage = tmp_path / "storage"

    def broken_audit(storage, channel, read_client):
        raise RuntimeError("auditoria indisponível")

    monkeypatch.setattr(improvement_commands, "cover_audit", broken_audit)

    report = _improve(storage)

    assert report["passos"]["auditar_capas"]["status"] == "FALHOU"
    assert "RuntimeError" in report["passos"]["auditar_capas"]["motivo"]
    assert steps["prepare"] == [5]
    assert report["passos"]["metadados"]["status"] == "MANUAL"
    path = storage / "improvement" / "reports" / f"{report['date']}.md"
    assert path.is_file()


# --- 7. receber capas --------------------------------------------------------------


def test_receber_capas_sem_imagem_na_caixa_nada_na_caixa(tmp_path, monkeypatch):
    monkeypatch.setattr(improvement_commands, "_image_providers", lambda: [])

    out = improvement_commands.run(
        "cover_receive",
        store=None,
        storage=tmp_path / "storage",
        channel=CHANNEL,
        quantity=None,
        shadow=False,
        read_client=lambda: None,
        publication=lambda: None,
    )

    assert out == {"status": "NADA_NA_CAIXA", "pacotes": [], "falhas": []}


# --- 8. desfazer capa (spec 018, T5) -------------------------------------------------

UNDO_VIDEO = "UNDO0000001"


def _write_undo_folder(storage) -> Path:
    """Pasta de um vídeo com capa antiga, capa nova e um pacote anterior (live, estilo manual_out30)."""
    folder = storage / "cover_packages" / UNDO_VIDEO
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 36), (10, 10, 200)).save(folder / "previous-cover.jpg", "JPEG")
    Image.new("RGB", (64, 36), (200, 200, 10)).save(folder / "cover-new.jpg", "JPEG")
    package = {
        "kind": "cover",
        "existing_video_id": UNDO_VIDEO,
        "channel_id": CHANNEL,
        "session_id": f"cover-{UNDO_VIDEO}",
        "run_id": f"cover-{UNDO_VIDEO}",
        "local_date": datetime.now(SP).date().isoformat(),
        "thumbnail_path": str(folder / "cover-new.jpg"),
        "thumbnail_sha256": hashlib.sha256((folder / "cover-new.jpg").read_bytes()).hexdigest(),
        "style_version": "spec014",
        "report": {
            "status": "READY_FOR_REVIEW",
            "before_style": "manual_out30",
            "video_title": "Live de teste",
        },
    }
    (folder / "package-1.json").write_text(json.dumps(package), encoding="utf-8")
    return folder


def _no_experiments(*_args, **_kwargs):
    raise AssertionError("desfazer capa não abre experimento")


@pytest.mark.parametrize(
    "phrase",
    [
        f"desfazer capa {UNDO_VIDEO}",
        f"Desfazer capa https://www.youtube.com/watch?v={UNDO_VIDEO}",
        f"desfazer capa https://youtu.be/{UNDO_VIDEO}",
    ],
)
def test_parse_order_desfazer_capa_aceita_id_ou_link(phrase):
    assert daily_commands.parse_order(phrase) == ("cover_undo", (), {"video_id": UNDO_VIDEO})


def test_parse_order_desfazer_capa_rejeita_alvo_invalido():
    with pytest.raises(DailySessionError, match="ID"):
        daily_commands.parse_order("desfazer capa abc")


def test_desfazer_capa_restaura_a_antiga_sem_abrir_experimento(cli_env, monkeypatch):
    _write_covers(cli_env, {UNDO_VIDEO: {"format": "live", "style": "spec014"}})
    _write_videos(cli_env, [{"id": UNDO_VIDEO, "title": "Live de teste", "format": "live"}])
    folder = _write_undo_folder(cli_env)
    old_bytes = (folder / "previous-cover.jpg").read_bytes()
    monkeypatch.setattr(improvement_commands, "open_cover_experiments", _no_experiments)
    publication = FakePublication()

    out = improvement_commands.cover_undo(cli_env, UNDO_VIDEO, lambda: publication)

    assert out == {"status": "VERIFIED", "video_id": UNDO_VIDEO, "order_id": "order-1"}
    assert publication.applied == [("order-1", UNDO_VIDEO)]
    restored = json.loads(Path(publication.registered[0]).read_text(encoding="utf-8"))
    assert restored["style_version"] == "restauracao" and restored["restauracao"] is True
    assert restored["provider"] == "restauracao"
    assert restored["thumbnail_path"] == str(folder / "cover-restore.jpg")
    assert (folder / "cover-restore.jpg").read_bytes() == old_bytes
    assert (
        restored["previous_cover_sha256"]
        == hashlib.sha256((folder / "cover-new.jpg").read_bytes()).hexdigest()
    )
    applied = json.loads((folder / "applied.json").read_text(encoding="utf-8"))
    assert applied["result"]["status"] == "VERIFIED"
    covers = json.loads((cli_env / "channel_inventory" / "covers.json").read_text(encoding="utf-8"))
    assert covers["videos"][UNDO_VIDEO]["style"] == "manual_out30"
    assert "applied" not in covers["videos"][UNDO_VIDEO]


def test_desfazer_capa_sem_capa_antiga_da_erro(cli_env):
    (cli_env / "cover_packages" / UNDO_VIDEO).mkdir(parents=True)
    publication = FakePublication()

    with pytest.raises(DailySessionError, match="sem capa antiga guardada para este vídeo"):
        improvement_commands.cover_undo(cli_env, UNDO_VIDEO, lambda: publication)
    assert publication.registered == [] and publication.applied == []


def test_desfazer_capa_com_readback_ruim_nao_marca_aplicada(cli_env, monkeypatch):
    _write_covers(cli_env, {UNDO_VIDEO: {"format": "live", "style": "spec014"}})
    folder = _write_undo_folder(cli_env)
    publication = FakePublication(error=RuntimeError("readback falhou"))
    monkeypatch.setattr(improvement_commands, "open_cover_experiments", _no_experiments)

    out = improvement_commands.cover_undo(cli_env, UNDO_VIDEO, lambda: publication)

    assert out["status"] == "FALHOU"
    assert out["motivo"].startswith("RuntimeError")
    assert not (folder / "applied.json").exists()


def test_cli_desfazer_capa_passa_o_video_ao_run(cli_env, monkeypatch):
    from click.testing import CliRunner

    received: list[tuple[str, dict]] = []

    def fake_run(action, **kwargs):
        received.append((action, kwargs))
        return {"status": "VERIFIED"}

    monkeypatch.setattr(improvement_commands, "run", fake_run)
    out = CliRunner().invoke(daily_commands.daily, [f"desfazer capa https://youtu.be/{UNDO_VIDEO}"])

    assert out.exit_code == 0, out.output
    action, kwargs = received[0]
    assert action == "cover_undo"
    assert kwargs["video_id"] == UNDO_VIDEO


# --- 9. medir alcance (spec 018, T7) -------------------------------------------------

REACH_CSV = (
    "date,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
    f"20261201,{UNDO_VIDEO},1000,0.05\n"
)


class FakeReporting:
    """Substitui o YouTubeReportingClient: registra as chamadas e nunca toca a API."""

    def __init__(self, *, reports=None, disabled=None):
        self.reports = (
            [{"id": "rep-1", "downloadUrl": "https://example.invalid/r1"}]
            if reports is None
            else reports
        )
        self.disabled = disabled
        self.jobs = 0
        self.downloads: list[str] = []

    async def ensure_job(self, report_type="channel_reach_basic_a1"):
        if self.disabled is not None:
            raise self.disabled
        self.jobs += 1
        return "job-1"

    async def list_reports(self, job_id, created_after=None):
        return list(self.reports)

    async def download(self, report):
        self.downloads.append(report["id"])
        return REACH_CSV


def _use_reporting(monkeypatch, fake: FakeReporting) -> None:
    async def factory():
        return fake

    monkeypatch.setattr(improvement_commands, "REPORTING_CLIENT_FACTORY", factory)


def test_medir_alcance_grava_no_ledger_e_nao_repete(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    fake = FakeReporting()
    _use_reporting(monkeypatch, fake)

    out = improvement_commands.reach_measure(storage)

    assert out["status"] == "OK"
    assert out["job_id"] == "job-1"
    assert out["relatorios_novos"] == 1
    assert out["ativar"] is None
    ctr = reach.ctr_by_video(storage / "learning", "2026-12-01", "2026-12-01")
    assert ctr[UNDO_VIDEO]["impressions"] == 1000
    done = json.loads((storage / "learning" / "reach_reports_done.json").read_text("utf-8"))
    assert done["ids"] == ["rep-1"]

    again = improvement_commands.reach_measure(storage)

    assert again["status"] == "OK"
    assert again["relatorios_novos"] == 0
    assert fake.downloads == ["rep-1"]  # o relatório já processado não é baixado de novo


def test_medir_alcance_com_api_desativada_nao_levanta(tmp_path, monkeypatch):
    url = "https://console.example.invalid/ativar"
    _use_reporting(
        monkeypatch,
        FakeReporting(disabled=ReportingApiDisabled("desativada", activation_url=url)),
    )

    out = improvement_commands.reach_measure(tmp_path / "storage")

    assert out["status"] == "API_DESATIVADA"
    assert out["ativar"] == url
    assert out["relatorios_novos"] == 0


def test_medir_alcance_sem_relatorios_ainda(tmp_path, monkeypatch):
    _use_reporting(monkeypatch, FakeReporting(reports=[]))

    out = improvement_commands.reach_measure(tmp_path / "storage")

    assert out["status"] == "SEM_RELATORIOS"
    assert out["job_id"] == "job-1"
    assert out["relatorios_novos"] == 0


def test_parse_order_medir_alcance():
    assert daily_commands.parse_order("medir alcance") == ("reach_measure", (), {})


def test_melhorar_roda_o_passo_alcance_depois_de_medir(tmp_path, steps, monkeypatch):
    monkeypatch.setattr(improvement_commands, "reach_measure", lambda storage: {"status": "OK"})

    report = _improve(tmp_path / "storage")

    assert list(report["passos"])[:3] == ["medir", "alcance", "experimentos"]
    assert report["passos"]["alcance"] == {"status": "OK"}


# --- 10. vidIQ real (spec 018) -------------------------------------------------------


class FakeVidIQClient:
    """Cliente do vidIQ falso: registra as chamadas com o nome real da tool."""

    names = {
        "outliers": "tool_outliers",
        "trending_videos": "tool_trending",
        "keyword_research": "tool_keywords",
    }

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return None

    async def list_tools(self):
        return self.discovered_tools()

    def discovered_tools(self):
        return [SimpleNamespace(name=name, input_schema=None) for name in self.names.values()]

    def capabilities(self):
        return SimpleNamespace(resolve=lambda capability: self.names.get(capability))

    async def call_tool(self, name, arguments=None):
        self.calls.append((name, dict(arguments or {})))
        return SimpleNamespace(
            is_error=False, text="", as_dict=lambda: {"tool": name, "is_error": False, "data": {}}
        )


def test_vidiq_tools_chama_as_tres_tools_reais_com_os_custos_do_estudo(monkeypatch):
    client = FakeVidIQClient()
    monkeypatch.setattr(improvement_commands, "VIDIQ_CLIENT_FACTORY", lambda: client)

    tools = improvement_commands.vidiq_tools("Arma Reforger", "PS5")

    assert set(tools) == set(VIDIQ_TOOL_COSTS)  # as chaves são as que o estudo cobra
    for call in tools.values():
        asyncio.run(call())
    assert [name for name, _ in client.calls] == ["tool_outliers", "tool_trending", "tool_keywords"]
    assert client.calls[0][1]["keyword"] == "Arma Reforger PS5"
    assert client.calls[0][1]["contentType"] == "long"


def test_vidiq_sem_credits_no_ambiente_nao_monta_cliente(monkeypatch):
    monkeypatch.delenv("VIDIQ_CREDITS", raising=False)

    with pytest.raises(RuntimeError, match="VIDIQ_CREDITS"):
        improvement_commands._vidiq_client()


# --- preparar capas com --videos e --estilo (spec 018, T15) -------------------------


def test_cover_prepare_repassa_ids_e_estilo(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    _write_covers(storage, {"VID00000001": {"format": "live", "style": "manual_out30"}})

    async def no_providers(self):
        return []

    monkeypatch.setattr(
        "src.infrastructure.ai.registry.ProviderRegistry.image_providers", no_providers
    )
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: None)
    monkeypatch.setattr(
        improvement_commands,
        "load_channel_profile",
        lambda: SimpleNamespace(platform="PS5", game="Arma Reforger"),
    )
    calls = {}

    async def fake_prepare(storage_arg, **kwargs):
        calls.update(kwargs)
        return {"status": "FALHOU", "pacotes": [], "falhas": []}

    monkeypatch.setattr("src.application.services.daily_cover_flow.prepare_covers", fake_prepare)

    cover_prepare(storage, CHANNEL, None, video_ids=["VID00000001"], style="estudo_018")

    assert calls["video_ids"] == ["VID00000001"]
    assert calls["style"] == "estudo_018"


def test_cli_videos_e_estilo_em_preparar_capas(cli_env, monkeypatch):
    from click.testing import CliRunner

    received: list[tuple[str, dict]] = []

    def fake_run(action, **kwargs):
        received.append((action, kwargs))
        return {"ok": True}

    monkeypatch.setattr(improvement_commands, "run", fake_run)
    out = CliRunner().invoke(
        daily_commands.daily,
        ["preparar capas", "--videos", "VID00000001, VID00000002", "--estilo", "estudo_018"],
    )

    assert out.exit_code == 0, out.output
    action, kwargs = received[0]
    assert action == "cover_prepare"
    assert kwargs["video_ids"] == ["VID00000001", "VID00000002"]
    assert kwargs["style"] == "estudo_018"


def test_cli_sem_videos_nem_estilo_repassa_none(cli_env, monkeypatch):
    from click.testing import CliRunner

    received: list[dict] = []
    monkeypatch.setattr(
        improvement_commands, "run", lambda action, **kwargs: received.append(kwargs) or {"ok": 1}
    )
    out = CliRunner().invoke(daily_commands.daily, ["preparar capas"])

    assert out.exit_code == 0, out.output
    assert received[0]["video_ids"] is None and received[0]["style"] is None


def test_cli_videos_com_id_invalido_da_erro(cli_env):
    from click.testing import CliRunner

    out = CliRunner().invoke(
        daily_commands.daily, ["preparar capas", "--videos", "curto,VID00000001"]
    )

    assert out.exit_code != 0
    assert "ids de vídeo do YouTube (11 caracteres)" in out.output


def test_cli_videos_e_estilo_so_com_preparar_capas(cli_env):
    from click.testing import CliRunner

    out = CliRunner().invoke(daily_commands.daily, ["status", "--estilo", "estudo_018"])
    assert out.exit_code != 0
    assert "Use --videos e --estilo somente com `preparar capas`" in out.output

    out = CliRunner().invoke(daily_commands.daily, ["status", "--videos", "VID00000001"])
    assert out.exit_code != 0
    assert "Use --videos e --estilo somente com `preparar capas`" in out.output


def test_cli_estilo_desconhecido_da_erro(cli_env):
    from click.testing import CliRunner

    out = CliRunner().invoke(daily_commands.daily, ["preparar capas", "--estilo", "outro"])
    assert out.exit_code != 0
    assert "outro" in out.output


# --- diagnosticar ia (T19: só leitura, sem rede) ----------------------------------

FAKE_KEY = "sk-proj-ABCDEFGHIJKLMNOPQRSTUVWX"
FAKE_GOOGLE_KEY = "AIzaSyD1234567890abcdefghijklmnopqrs"


class _FakeTextProvider:
    def __init__(self, name, *, error=None, delay=0.0):
        self.name = name
        self.error = error
        self.delay = delay
        self.prompts = []

    async def generate(self, prompt, *, metadata=None):
        self.prompts.append((prompt, metadata))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return {"text": "OK", "provider": self.name, "model": "fake", "usage": {}}


class _FakeImageProvider:
    def __init__(self, name):
        self.name = name

    async def generate(self, *args, **kwargs):  # pragma: no cover - não pode ser chamado
        raise AssertionError("diagnosticar ia não gera imagem")


class _FakeRegistry:
    def __init__(self, env, texts=(), images=()):
        self.env = env
        self._texts = list(texts)
        self._images = list(images)

    async def text_providers(self):
        return list(self._texts)

    async def image_providers(self):
        return list(self._images)


def _use_registry(monkeypatch, registry):
    async def factory():
        return registry

    monkeypatch.setattr(improvement_commands, "AI_DIAGNOSE_REGISTRY_FACTORY", factory)


@pytest.mark.parametrize(
    "phrase", ["diagnosticar ia", "diagnosticar as ias", "Diagnosticar IA.", "diagnosticar as IAs"]
)
def test_parse_order_diagnosticar_ia(phrase):
    assert parse_order(phrase) == ("ai_diagnose", (), {})


def test_ai_diagnose_status_atencao_e_mascara_chaves(cli_env, monkeypatch):
    leaky = RuntimeError(f"401 invalid key {FAKE_KEY} em {FAKE_GOOGLE_KEY} Bearer tok_123")
    anthropic = _FakeTextProvider("anthropic")
    gemini = _FakeTextProvider("gemini", error=leaky)
    registry = _FakeRegistry(
        {
            "AI_TEXT_PROVIDERS": "anthropic,gemini,openai,claude-cli",
            "THUMBNAIL_IMAGE_PROVIDERS": "codex,gemini",
        },
        texts=[anthropic, gemini],
        images=[_FakeImageProvider("gemini")],
    )
    _use_registry(monkeypatch, registry)

    result = improvement_commands.ai_diagnose(cli_env)

    assert result["status"] == "ATENCAO"
    by_name = {row["provider"]: row for row in result["texto"]}
    assert by_name["anthropic"]["status"] == "OK"
    assert by_name["anthropic"]["motivo"] == "respondeu"
    assert by_name["gemini"]["status"] == "FALHOU"
    assert by_name["gemini"]["motivo"].startswith("RuntimeError: ")
    assert by_name["openai"]["status"] == "SEM_CHAVE"
    assert by_name["claude-cli"]["status"] == "FORA_DO_AR"
    assert all(isinstance(row["segundos"], float) for row in result["texto"])
    assert anthropic.prompts == [("Responda apenas OK.", {"max_tokens": 16})]

    image = {row["provider"]: row["status"] for row in result["imagem"]}
    assert image == {"codex": "FORA_DO_AR", "gemini": "DISPONIVEL"}

    assert result["resumo"].startswith("ATENCAO: texto 1 de 4 OK")
    dumped = json.dumps(result, ensure_ascii=False)
    for secret in (FAKE_KEY, FAKE_GOOGLE_KEY, "tok_123"):
        assert secret not in dumped
    assert "…" in by_name["gemini"]["motivo"]


def test_ai_diagnose_ok_e_falhou(cli_env, monkeypatch):
    env = {"AI_TEXT_PROVIDERS": "anthropic,gemini", "THUMBNAIL_IMAGE_PROVIDERS": "gemini"}

    _use_registry(
        monkeypatch,
        _FakeRegistry(env, texts=[_FakeTextProvider("anthropic"), _FakeTextProvider("gemini")]),
    )
    assert improvement_commands.ai_diagnose(cli_env)["status"] == "OK"

    _use_registry(
        monkeypatch,
        _FakeRegistry(env, texts=[_FakeTextProvider("gemini", error=ValueError("boom"))]),
    )
    result = improvement_commands.ai_diagnose(cli_env)
    assert result["status"] == "FALHOU"
    assert {row["provider"]: row["status"] for row in result["texto"]} == {
        "anthropic": "SEM_CHAVE",
        "gemini": "FALHOU",
    }
    assert result["imagem"] == [{"provider": "gemini", "status": "SEM_CHAVE"}]


def test_ai_diagnose_timeout_vira_falhou(cli_env, monkeypatch):
    monkeypatch.setattr(improvement_commands, "AI_DIAGNOSE_TIMEOUT_SECONDS", 0.05)
    slow = _FakeTextProvider("anthropic", delay=5.0)
    _use_registry(
        monkeypatch,
        _FakeRegistry({"AI_TEXT_PROVIDERS": "anthropic"}, texts=[slow]),
    )

    result = improvement_commands.ai_diagnose(cli_env)

    assert result["status"] == "FALHOU"
    assert result["texto"][0]["status"] == "FALHOU"
    assert result["texto"][0]["motivo"].startswith("TimeoutError")


def test_ai_diagnose_grava_arquivo_do_dia(cli_env, monkeypatch):
    _use_registry(
        monkeypatch,
        _FakeRegistry(
            {"AI_TEXT_PROVIDERS": "anthropic"},
            texts=[_FakeTextProvider("anthropic")],
        ),
    )

    result = improvement_commands.ai_diagnose(cli_env)

    today = improvement_commands._now().date().isoformat()
    path = cli_env / "improvement" / "health" / f"{today}-ia.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["status"] == result["status"] == "OK"
    assert saved["texto"] == result["texto"]
    assert "gerado_em" in saved


def test_ai_diagnose_falha_ao_montar_registry_nao_derruba(cli_env, monkeypatch):
    async def broken():
        raise RuntimeError(f"cofre fora do ar, chave {FAKE_KEY}")

    monkeypatch.setattr(improvement_commands, "AI_DIAGNOSE_REGISTRY_FACTORY", broken)

    result = improvement_commands.ai_diagnose(cli_env)

    assert result["status"] == "FALHOU"
    assert result["texto"] == [] and result["imagem"] == []
    assert FAKE_KEY not in result["resumo"]


def test_run_ai_diagnose_despacha_para_a_funcao(cli_env, monkeypatch):
    _use_registry(
        monkeypatch,
        _FakeRegistry({"AI_TEXT_PROVIDERS": "anthropic"}, texts=[_FakeTextProvider("anthropic")]),
    )

    result = improvement_commands.run(
        "ai_diagnose",
        store=None,
        storage=cli_env,
        channel=CHANNEL,
        quantity=None,
        shadow=False,
        read_client=None,
        publication=None,
    )

    assert result["status"] == "OK"


# --- spec 018 T22: formato das chaves e aviso do ChatGPT Plus ---------------------


class _FakeSecrets:
    """Provedor de segredos falso: guarda os valores só em memória do teste."""

    def __init__(self, values: dict[str, str], *, broken: str | None = None):
        self.values = values
        self.broken = broken

    async def exists(self, key: str) -> bool:
        return key in self.values

    async def get(self, key: str) -> str:
        if key == self.broken:
            raise RuntimeError(f"cofre fora do ar {FAKE_KEY}")
        return self.values[key]

    async def set(self, key: str, value: str) -> None:
        self.values[key] = value


def _registry_with_secrets(env, values, *, texts=(), broken=None):
    registry = _FakeRegistry(env, texts=texts)
    registry.secret_provider = _FakeSecrets(values, broken=broken)
    return registry


def _agora(ano: int, mes: int, dia: int) -> datetime:
    return datetime(ano, mes, dia, 9, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


def test_ai_diagnose_chave_cortada_nunca_mostra_o_valor(cli_env, monkeypatch):
    cortada = "sk-ant-" + "x" * 40  # 47 caracteres: abaixo de 80
    _use_registry(
        monkeypatch,
        _registry_with_secrets(
            {"AI_TEXT_PROVIDERS": "anthropic"},
            {"anthropic_api_key": cortada, "openai_api_key": "sk-" + "y" * 60},
            texts=[_FakeTextProvider("anthropic")],
        ),
    )

    result = improvement_commands.ai_diagnose(cli_env, agora=_agora(2026, 12, 11))

    by_name = {row["nome"]: row for row in result["chaves"]}
    assert by_name["anthropic_api_key"] == {
        "nome": "anthropic_api_key",
        "status": "CHAVE_TRUNCADA",
        "tamanho": len(cortada),
        "prefixo": "sk-ant",
    }
    assert by_name["openai_api_key"]["status"] == "OK"
    assert by_name["gemini_api_key"] == {"nome": "gemini_api_key", "status": "SEM_CHAVE"}
    assert "CHAVE_TRUNCADA: anthropic_api_key tem 47 caracteres" in result["resumo"]

    saved_text = (cli_env / "improvement" / "health" / "2026-12-11-ia.json").read_text(
        encoding="utf-8"
    )
    assert json.loads(saved_text)["chaves"] == result["chaves"]
    assert cortada not in saved_text
    assert cortada not in json.dumps(result, ensure_ascii=False)


def test_ai_diagnose_erro_do_cofre_vira_falhou_mascarado(cli_env, monkeypatch):
    _use_registry(
        monkeypatch,
        _registry_with_secrets(
            {"AI_TEXT_PROVIDERS": "anthropic"},
            {"gemini_api_key": "A" * 40},
            broken="gemini_api_key",
        ),
    )

    result = improvement_commands.ai_diagnose(cli_env, agora=_agora(2026, 12, 11))

    gemini = next(row for row in result["chaves"] if row["nome"] == "gemini_api_key")
    assert gemini["status"] == "FALHOU"
    assert gemini["motivo"].startswith("RuntimeError: ")
    assert FAKE_KEY not in json.dumps(result, ensure_ascii=False)


def test_ai_diagnose_sem_secret_provider_nao_inventa_chaves(cli_env, monkeypatch):
    _use_registry(
        monkeypatch,
        _FakeRegistry({"AI_TEXT_PROVIDERS": "anthropic"}, texts=[_FakeTextProvider("anthropic")]),
    )

    result = improvement_commands.ai_diagnose(cli_env, agora=_agora(2026, 12, 11))

    assert result["chaves"] == []
    assert "plano_codex" not in result


@pytest.mark.parametrize(
    ("hoje", "fim", "vence", "aviso_em"),
    [
        ((2026, 12, 11), "2026-12-17", 6, None),  # 6 dias: ainda sem aviso
        ((2026, 12, 14), "2026-12-17", 3, "vence em 3 dias"),  # 3 dias antes: aviso
        ((2026, 12, 17), "2026-12-17", 0, "vence em 0 dias"),  # no dia: ainda não venceu
        ((2026, 12, 18), "2026-12-17", -1, "VENCIDO"),  # depois da data
    ],
)
def test_ai_diagnose_plano_codex_avisa_perto_do_fim(
    cli_env, monkeypatch, hoje, fim, vence, aviso_em
):
    monkeypatch.setenv("CODEX_PLAN_ENDS", fim)
    _use_registry(monkeypatch, _registry_with_secrets({}, {}, texts=[]))

    result = improvement_commands.ai_diagnose(cli_env, agora=_agora(*hoje))

    assert result["plano_codex"]["vence_em_dias"] == vence
    if aviso_em is None:
        assert result["plano_codex"]["aviso"] is None
        assert "ChatGPT Plus" not in result["resumo"]
    else:
        aviso = result["plano_codex"]["aviso"]
        assert aviso_em in aviso
        assert "caixa do Gemini" in aviso
        assert aviso in result["resumo"]


def test_ai_diagnose_plano_codex_ignora_data_invalida_ou_ausente(cli_env, monkeypatch):
    _use_registry(monkeypatch, _registry_with_secrets({}, {}, texts=[]))

    monkeypatch.setenv("CODEX_PLAN_ENDS", "17/12/2026")
    assert "plano_codex" not in improvement_commands.ai_diagnose(
        cli_env, agora=_agora(2026, 12, 11)
    )

    monkeypatch.delenv("CODEX_PLAN_ENDS")
    assert "plano_codex" not in improvement_commands.ai_diagnose(
        cli_env, agora=_agora(2026, 12, 11)
    )


# --- estudar o vidiq (spec 018, T26a): cliente falso, ledger em tmp_path -------------


class _FakeVidIQ:
    def __init__(self):
        self.chamadas: list[str] = []

    async def call_tool(self, nome, argumentos=None):
        self.chamadas.append(nome)
        if nome == "vidiq_balance":
            return SimpleNamespace(data={"balance": 500}, text=None, is_error=False)
        return SimpleNamespace(
            data={"items": [{"title": "Video", "channelTitle": "Canal", "views": 10}]},
            text=None,
            is_error=False,
        )


class _FakeContext:
    def __init__(self, client):
        self.client = client

    async def __aenter__(self):
        return self.client

    async def __aexit__(self, *exc_info):
        return None


def test_parse_order_reconhece_estudar_o_vidiq():
    assert parse_order("estudar o vidIQ") == ("vidiq_study", (), {})
    assert parse_order("estudar o vidiq.") == ("vidiq_study", (), {})


def test_estudar_o_vidiq_sem_credits_nao_monta_cliente(cli_env, monkeypatch):
    monkeypatch.delenv("VIDIQ_CREDITS", raising=False)
    monkeypatch.delenv("VIDIQ_ALLOW_CREDIT_USAGE", raising=False)
    chamadas = []

    def fabrica():
        chamadas.append(1)
        raise AssertionError("não deveria montar o cliente")

    monkeypatch.setattr(improvement_commands, "VIDIQ_STUDY_CLIENT_FACTORY", fabrica)

    result = improvement_commands.run(
        "vidiq_study",
        store=None,
        storage=cli_env,
        channel="canal",
        quantity=None,
        shadow=False,
        read_client=None,
        publication=None,
    )

    assert result["status"] == "SEM_CREDITO_OU_DESLIGADO"
    assert result["creditos_gastos"] == 0.0
    assert chamadas == []
    assert not (cli_env / "market").exists()


def test_estudar_o_vidiq_com_credits_roda_pelo_run_e_grava_no_storage(
    cli_env, monkeypatch, tmp_path
):
    from src.infrastructure.vidiq import credit_ledger

    monkeypatch.setenv("VIDIQ_CREDITS", "1")
    # O ledger persistente vai para a raiz falsa, nunca para o storage real do projeto.
    monkeypatch.setattr(credit_ledger, "_project_root", lambda: tmp_path / "raiz")
    cliente = _FakeVidIQ()
    monkeypatch.setattr(
        improvement_commands, "VIDIQ_STUDY_CLIENT_FACTORY", lambda: _FakeContext(cliente)
    )

    result = improvement_commands.run(
        "vidiq_study",
        store=None,
        storage=cli_env,
        channel="canal",
        quantity=None,
        shadow=False,
        read_client=None,
        publication=None,
    )

    # O ledger diário de 70 créditos manda: a rodada para em 14 chamadas, sem estourar.
    assert result["status"] == "PARCIAL"
    assert "teto diário" in result["motivo_parada"]
    assert result["creditos_gastos"] == 70.0
    assert result["saldo_antes"] == 500
    assert len(cliente.chamadas) == 1 + 14 + 1  # saldo antes + 14 pagas + saldo depois
    assert Path(result["arquivo"]).is_file()
    assert Path(result["arquivo"]).parent == cli_env / "market"
    assert (tmp_path / "raiz" / "storage" / "vidiq" / "credits.json").is_file()


# --- 4. variar texto (spec 018, T28) ----------------------------------------------


class _FakeTextLLM:
    """Provedor de texto falso: devolve as variantes dadas e guarda os prompts recebidos."""

    def __init__(self, variantes: list[str]) -> None:
        self.variantes = variantes
        self.prompts: list[str] = []

    async def generate(self, prompt, *, metadata=None):
        self.prompts.append(prompt)
        return {"json": {"variantes": self.variantes}}


def _factory_de(llm):
    async def factory():
        return llm

    return factory


def _write_inventario_shorts(storage) -> None:
    rows = [
        {
            "id": f"s{i:02d}",
            "format": "short",
            "published_at": f"2026-12-{i:02d}T19:00:00Z",
            "title": f"Titulo do short {i:02d} #armareforger #ps5",
        }
        for i in range(1, 11)
    ]
    rows.append(
        {
            "id": "longo",
            "format": "video",
            "published_at": "2026-12-11T19:00:00Z",
            "title": "Video longo que nao deve entrar",
        }
    )
    inventory = storage / "channel_inventory"
    inventory.mkdir(parents=True, exist_ok=True)
    (inventory / "videos.json").write_text(json.dumps(rows), encoding="utf-8")


@pytest.fixture
def perfil_arma(monkeypatch):
    monkeypatch.setattr(
        improvement_commands, "load_channel_profile", lambda: SimpleNamespace(game="Arma Reforger")
    )


def test_variar_texto_e_reconhecida_pelo_parse_order():
    assert parse_order("variar texto") == ("text_variants", (), {})
    assert parse_order("Variar texto.")[0] == "text_variants"


def test_variar_texto_ia_aprova_e_recusa(cli_env, monkeypatch, perfil_arma):
    llm = _FakeTextLLM(
        ["Explosão no saco de areia", "Granada resolve?", "Essa explosão estourou do meu lado!"]
    )
    monkeypatch.setattr(improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", _factory_de(llm))

    result = improvement_commands.run(
        "text_variants",
        store=None,
        storage=cli_env,
        channel=CHANNEL,
        quantity=None,
        shadow=False,
        read_client=None,
        publication=None,
        evento="EXPLOSION",
        descricao="granada caindo perto do muro",
        tipo_texto="titulo_short",
    )

    assert result["status"] == "OK"
    assert result["tipo"] == "titulo_short"
    assert result["fonte"] == "llm"
    assert result["escolhido"] == "Granada resolve?"
    assert result["alternativas"] == ["Essa explosão estourou do meu lado!"]
    recusadas = [d["texto"] for d in result["descartadas"]]
    assert "Explosão no saco de areia" in recusadas


def test_variar_texto_sem_ia_cai_no_banco(cli_env, perfil_arma):
    # O fixture _improvement_offline deixa o provedor de texto desligado (levanta).
    result = improvement_commands.text_variants(
        cli_env, evento="EXPLOSION", descricao="granada no muro", tipo="titulo_short"
    )

    assert result["status"] == "BANCO"
    assert result["fonte"] == "banco"
    from src.application.services.natural_text import HUMAN_BANK

    assert result["escolhido"] in HUMAN_BANK["EXPLOSION"]


def test_variar_texto_avoid_usa_shorts_recentes_sem_hashtag(cli_env, monkeypatch, perfil_arma):
    _write_inventario_shorts(cli_env)
    llm = _FakeTextLLM(["Granada resolve?"])
    monkeypatch.setattr(improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", _factory_de(llm))

    improvement_commands.text_variants(
        cli_env, evento="HUMOR", descricao="soldado escorregando na neve", tipo="titulo_short"
    )

    prompt = llm.prompts[0]
    assert "- Titulo do short 10\n" in prompt  # o mais recente entra
    assert "- Titulo do short 03\n" in prompt  # o 8º mais recente ainda entra
    assert "- Titulo do short 02\n" not in prompt  # só os 8 mais recentes
    assert "#armareforger" not in prompt
    assert "Video longo que nao deve entrar" not in prompt


def test_variar_texto_legenda_de_reel_e_capa(cli_env, monkeypatch, perfil_arma):
    llm = _FakeTextLLM(["Granada resolve?"])
    monkeypatch.setattr(improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", _factory_de(llm))

    legenda = improvement_commands.text_variants(
        cli_env, evento="EXPLOSION", descricao="granada no muro", tipo="legenda_reel"
    )
    capa = improvement_commands.text_variants(
        cli_env, evento="COMBAT", descricao="tiroteio na rua", tipo="capa"
    )

    assert legenda["tipo"] == "legenda_reel"
    assert legenda["status"] == "OK"
    assert capa["tipo"] == "capa"
    assert capa["status"] == "OK"
    assert len(llm.prompts) == 2


def test_variar_texto_nao_grava_nada(cli_env, monkeypatch, perfil_arma):
    _write_inventario_shorts(cli_env)
    llm = _FakeTextLLM(["Granada resolve?"])
    monkeypatch.setattr(improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", _factory_de(llm))

    def arquivos() -> set[str]:
        return {str(p.relative_to(cli_env)) for p in cli_env.rglob("*") if p.is_file()}

    antes = arquivos()

    # A publicação falha se for chamada: a ordem é só leitura.
    def publicacao_proibida():
        raise AssertionError("variar texto não pode escrever no canal")

    result = improvement_commands.run(
        "text_variants",
        store=None,
        storage=cli_env,
        channel=CHANNEL,
        quantity=None,
        shadow=False,
        read_client=None,
        publication=publicacao_proibida,
        evento="RESCUE",
        descricao="colega levado numa maca",
        tipo_texto="titulo_short",
    )

    assert result["status"] == "OK"
    assert arquivos() == antes


def test_variar_texto_exige_evento_e_descricao(cli_env, perfil_arma):
    with pytest.raises(DailySessionError, match="--evento e --descricao"):
        improvement_commands.text_variants(cli_env, evento=None, descricao="algo")
    with pytest.raises(DailySessionError, match="--evento e --descricao"):
        improvement_commands.text_variants(cli_env, evento="COMBAT", descricao="   ")


def test_cli_variar_texto_despacha_com_opcoes(cli_env, monkeypatch):
    from click.testing import CliRunner

    received: list[tuple[str, dict]] = []

    def fake_run(action, **kwargs):
        received.append((action, kwargs))
        return {"ok": True}

    monkeypatch.setattr(improvement_commands, "run", fake_run)
    out = CliRunner().invoke(
        daily_commands.daily,
        [
            "variar texto",
            "--evento",
            "COMBAT",
            "--descricao",
            "tiros na rua",
            "--cenario",
            "fronteira do Texas",
            "--tipo",
            "capa",
        ],
    )

    assert out.exit_code == 0, out.output
    action, kwargs = received[0]
    assert action == "text_variants"
    assert kwargs["evento"] == "COMBAT"
    assert kwargs["descricao"] == "tiros na rua"
    assert kwargs["cenario"] == "fronteira do Texas"
    assert kwargs["tipo_texto"] == "capa"


def test_cli_opcoes_de_variar_texto_recusadas_em_outra_ordem(cli_env):
    from click.testing import CliRunner

    out = CliRunner().invoke(daily_commands.daily, ["status", "--evento", "COMBAT"])
    assert out.exit_code != 0
    assert "Use --evento, --descricao e --tipo somente com `variar texto`" in out.output


# --- preparar capas: IA de texto do letreiro do estudo (spec 018, T32) --------------


def _patch_cover_prepare_env(monkeypatch, fake_prepare):
    async def no_providers(self):
        return []

    monkeypatch.setattr(
        "src.infrastructure.ai.registry.ProviderRegistry.image_providers", no_providers
    )
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: None)
    monkeypatch.setattr(
        improvement_commands,
        "load_channel_profile",
        lambda: SimpleNamespace(platform="PS5", game="Arma Reforger"),
    )
    monkeypatch.setattr("src.application.services.daily_cover_flow.prepare_covers", fake_prepare)


def test_cover_prepare_estudo_passa_a_ia_de_texto_da_fabrica(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    _write_covers(storage, {"VID00000001": {"format": "live", "style": "manual_out30"}})
    calls = {}

    async def fake_prepare(storage_arg, **kwargs):
        calls.update(kwargs)
        return {"status": "FALHOU", "pacotes": [], "falhas": []}

    _patch_cover_prepare_env(monkeypatch, fake_prepare)
    llm_sentinela = object()

    async def fabrica():
        return llm_sentinela

    monkeypatch.setattr(improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", fabrica)

    cover_prepare(storage, CHANNEL, None, video_ids=["VID00000001"], style="estudo_018")

    assert calls["text_llm"] is llm_sentinela
    assert calls["style"] == "estudo_018"


def test_cover_prepare_estudo_segue_sem_ia_se_a_fabrica_falhar(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    _write_covers(storage, {"VID00000001": {"format": "live", "style": "manual_out30"}})
    calls = {}

    async def fake_prepare(storage_arg, **kwargs):
        calls.update(kwargs)
        return {"status": "FALHOU", "pacotes": [], "falhas": []}

    _patch_cover_prepare_env(monkeypatch, fake_prepare)

    async def fabrica_quebrada():
        raise RuntimeError("chave ausente")

    monkeypatch.setattr(improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", fabrica_quebrada)

    result = cover_prepare(storage, CHANNEL, None, video_ids=["VID00000001"], style="estudo_018")

    assert calls["text_llm"] is None
    assert result["status"] == "FALHOU"


def test_cover_prepare_sem_estilo_nao_chama_a_fabrica_de_texto(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    _write_covers(storage, {"VID00000001": {"format": "live", "style": "manual_out30"}})
    calls = {}

    async def fake_prepare(storage_arg, **kwargs):
        calls.update(kwargs)
        return {"status": "FALHOU", "pacotes": [], "falhas": []}

    _patch_cover_prepare_env(monkeypatch, fake_prepare)

    async def fabrica_nao_pode_ser_chamada():
        raise AssertionError("estilo antigo não deve pedir IA de texto")

    monkeypatch.setattr(
        improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", fabrica_nao_pode_ser_chamada
    )

    cover_prepare(storage, CHANNEL, None, video_ids=["VID00000001"])

    assert calls["text_llm"] is None
    assert "style" in calls


# --- T30: `variar texto --tipo titulo_longo` ----------------------------------------


def test_cli_tipo_titulo_longo_repassa_o_tipo(cli_env, monkeypatch):
    from click.testing import CliRunner

    received: list[tuple[str, dict]] = []

    def fake_run(action, **kwargs):
        received.append((action, kwargs))
        return {"ok": True}

    monkeypatch.setattr(improvement_commands, "run", fake_run)
    out = CliRunner().invoke(
        daily_commands.daily,
        [
            "variar texto",
            "--evento",
            "COMBAT",
            "--descricao",
            "travessia da ponte sob fogo",
            "--tipo",
            "titulo_longo",
        ],
    )

    assert out.exit_code == 0, out.output
    action, kwargs = received[0]
    assert action == "text_variants"
    assert kwargs["tipo_texto"] == "titulo_longo"


def test_variar_texto_titulo_longo_usa_o_llm(cli_env, monkeypatch, perfil_arma):
    llm = _FakeTextLLM(["A travessia da ponte que quase acabou mal"])
    monkeypatch.setattr(improvement_commands, "TEXT_VARIANTS_LLM_FACTORY", _factory_de(llm))

    result = improvement_commands.text_variants(
        cli_env, evento="COMBAT", descricao="travessia da ponte sob fogo", tipo="titulo_longo"
    )

    assert result["tipo"] == "titulo_longo"
    assert result["status"] == "OK" and result["fonte"] == "llm"
    assert result["escolhido"] == "A travessia da ponte que quase acabou mal"
