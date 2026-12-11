"""Testes das ordens de melhoria contínua da CLI (spec 017).

Tudo roda em ``tmp_path``. Nada chama YouTube, Codex, Gemini ou OpenAI: a publicação
é um fake e as etapas da rotina são substituídas por funções que só registram a chamada.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from src.application.services.daily_session_store import DailySessionError
from src.application.services.standing_order import StandingOrderStore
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
