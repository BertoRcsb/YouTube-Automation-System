"""Spec 017, Lote 7 (T7.6): experimentos, mercado e SEO ligados à rotina.

Nada sai para a rede: a fonte de métricas, a pesquisa pública e o download de capas
são falsos. O arquivo de padrões aprendidos fica em tmp_path.
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from src.application.services.learning.experiments import experiments_for
from src.application.services.learning.ledger_store import record_observation
from src.application.services.seo_candidates import seo_candidates
from src.interfaces.cli import improvement_commands
from src.interfaces.cli.daily_commands import parse_order

SP = ZoneInfo("America/Sao_Paulo")
CHANNEL = "UC_learning_test_channel"
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=SP)


class FakeSource:
    def __init__(self, video_views=100.0, channel_views=1000.0):
        self.video_views = video_views
        self.channel_views = channel_views

    async def video_window(self, video_id, start, end):
        return {"views": self.video_views, "minutes_watched": 50.0}

    async def channel_window(self, start, end):
        return {"views": self.channel_views, "minutes_watched": 500.0}


@pytest.fixture
def clock(monkeypatch):
    moment = {"now": NOW}
    monkeypatch.setattr(improvement_commands, "_now", lambda: moment["now"])
    return moment


def _use_source(monkeypatch, source):
    async def factory():
        return source

    monkeypatch.setattr(improvement_commands, "METRICS_SOURCE_FACTORY", factory)


def _package(video_id="vid00000001"):
    return {
        "existing_video_id": video_id,
        "previous_cover_sha256": "a" * 64,
        "style_version": "spec014",
    }


# --- parser -------------------------------------------------------------------------


def test_estudar_o_mercado_e_ordem_reconhecida():
    assert parse_order("estudar o mercado")[0] == "market_study"


# --- experimentos -------------------------------------------------------------------


def test_capa_aplicada_abre_experimento_com_padrao_do_estilo(tmp_path, monkeypatch, clock):
    _use_source(monkeypatch, FakeSource())
    result = improvement_commands.open_cover_experiments(
        tmp_path, [(_package(), {"video_id": "vid00000001", "sha256": "b" * 64})]
    )
    assert result["status"] == "ABERTO"
    opened = experiments_for(tmp_path / "learning", "vid00000001")
    assert len(opened) == 1
    assert opened[0]["kind"] == "cover"
    assert opened[0]["pattern_id"] == "cover:spec014"


def test_linha_de_base_sem_views_nao_abre(tmp_path, monkeypatch, clock):
    _use_source(monkeypatch, FakeSource(video_views=0.0))
    result = improvement_commands.open_cover_experiments(
        tmp_path, [(_package(), {"video_id": "vid00000001", "sha256": "b" * 64})]
    )
    assert result["status"] == "SEM_ABRIR"
    assert experiments_for(tmp_path / "learning", "vid00000001") == []


def test_fonte_fora_do_ar_nao_derruba_a_aplicacao(tmp_path, clock):
    # conftest: METRICS_SOURCE_FACTORY levanta (rede desligada)
    result = improvement_commands.open_cover_experiments(
        tmp_path, [(_package(), {"video_id": "vid00000001", "sha256": "b" * 64})]
    )
    assert result["status"] == "FALHOU"


def test_fecha_experimento_vencido_e_promove_candidato(tmp_path, monkeypatch, clock):
    _use_source(monkeypatch, FakeSource(video_views=100.0, channel_views=1000.0))
    improvement_commands.open_cover_experiments(
        tmp_path, [(_package(), {"video_id": "vid00000001", "sha256": "b" * 64})]
    )
    clock["now"] = NOW + timedelta(days=9)
    _use_source(monkeypatch, FakeSource(video_views=150.0, channel_views=1000.0))
    report = improvement_commands.close_experiments(tmp_path)
    assert report["status"] == "OK"
    assert [row["verdict"] for row in report["fechados"]] == ["promote"]
    assert report["rollback"] == []


def test_piora_critica_so_e_relatada(tmp_path, monkeypatch, clock):
    _use_source(monkeypatch, FakeSource(video_views=100.0, channel_views=1000.0))
    improvement_commands.open_cover_experiments(
        tmp_path, [(_package(), {"video_id": "vid00000001", "sha256": "b" * 64})]
    )
    clock["now"] = NOW + timedelta(days=9)
    _use_source(monkeypatch, FakeSource(video_views=50.0, channel_views=1000.0))
    report = improvement_commands.close_experiments(tmp_path)
    assert report["rollback"] == ["vid00000001"]
    assert "ordem do dono" in report["aviso"]


def test_aplicar_capas_abre_experimento_da_capa_verificada(tmp_path, monkeypatch, clock):
    calls = []

    def fake_apply(storage, publication, *, allow=None, on_applied=None):
        on_applied(_package(), {"video_id": "vid00000001", "sha256": "b" * 64})
        return {"status": "APLICADO", "aplicadas": [{"video_id": "vid00000001"}]}

    def fake_open(storage, applied):
        calls.append(applied)
        return {"status": "ABERTO"}

    monkeypatch.setattr(improvement_commands, "apply_prepared_covers", fake_apply)
    monkeypatch.setattr(improvement_commands, "open_cover_experiments", fake_open)
    result = improvement_commands.run(
        "cover_apply",
        store=None,
        storage=tmp_path,
        channel=CHANNEL,
        quantity=None,
        shadow=False,
        read_client=lambda: None,
        publication=lambda: None,
    )
    assert result["experimentos"] == {"status": "ABERTO"}
    assert calls[0][0][1]["video_id"] == "vid00000001"


# --- rotina -------------------------------------------------------------------------


def test_rotina_em_sombra_roda_experimentos_mercado_e_seo(tmp_path, monkeypatch, clock):
    monkeypatch.setattr(improvement_commands, "cover_audit", lambda *a: {"status": "AUDITADO"})
    monkeypatch.setattr(improvement_commands, "cover_prepare", lambda *a: {"status": "OK"})
    report = improvement_commands.improve(
        tmp_path,
        CHANNEL,
        shadow=True,
        read_client=lambda: None,
        publication=lambda: None,
        measure=lambda *_: {"status": "MEDIDO"},
    )
    passos = report["passos"]
    for name in ("experimentos", "mercado", "seo_candidatos"):
        assert name in passos
    assert "abrir_experimentos" not in passos  # em sombra nada é aplicado
    assert passos["aplicar_capas"]["status"] == "SOMBRA"
    # a rede está desligada: o mercado falha sem derrubar a rotina
    assert passos["mercado"]["status"] == "FALHOU"
    assert passos["seo_candidatos"]["status"] == "SEM_CANDIDATOS"


# --- mercado ------------------------------------------------------------------------


def _png(color):
    buffer = io.BytesIO()
    Image.new("RGB", (320, 180), color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_estudar_o_mercado_grava_estudo_e_capas(tmp_path, monkeypatch, clock):
    generated = NOW.astimezone(ZoneInfo("UTC"))
    refs = []
    for index in range(20):
        hot = index < 6
        refs.append(
            {
                "video_id": f"ref{index:08d}",
                "title": f"ARMA REFORGER: emboscada {index}?" if hot else f"gameplay {index}",
                "channel_id": f"UCother{index}",
                "channel_title": f"canal {index}",
                "published_at": (generated - timedelta(hours=48)).isoformat(),
                "metrics": {"views": 50000 if hot else 1000},
                "tags": ["arma reforger"],
            }
        )

    async def fake_research(channel, game, platform):
        return {
            "generated_at": generated.isoformat(),
            "channel_id": channel,
            "brazilian_references": refs[:10],
            "international_references": refs[10:],
        }

    fetched = []

    def fake_fetch(url):
        fetched.append(url)
        return _png((240, 120, 30) if len(fetched) <= 6 else (30, 30, 30))

    monkeypatch.setattr(improvement_commands, "RESEARCH_COLLECTOR", fake_research)
    monkeypatch.setattr(improvement_commands, "THUMB_FETCHER", fake_fetch)
    result = improvement_commands.market_study(tmp_path, CHANNEL)
    assert result["status"] == "ESTUDADO"
    assert result["jogos"]["arma_reforger"]["status"] == "ESTUDADO"
    assert result["jogos"]["arma_reforger"]["outliers"] == 6
    assert all(url.startswith("https://i.ytimg.com/vi/") for url in fetched)
    assert result["capas"]["status"] == "OK"
    assert (tmp_path / "market" / "2026-12-11-arma_reforger.json").exists()


class _Exec:
    def __init__(self, fn, kwargs):
        self._fn, self._kwargs = fn, kwargs

    def execute(self):
        return self._fn(**self._kwargs)


class _Api:
    def __init__(self, fn):
        self._fn = fn

    def list(self, **kwargs):
        return _Exec(self._fn, kwargs)


class _FakeYouTube:
    """Service falso da YouTube Data API: playlistItems e videos, sem rede."""

    def __init__(self, uploads, details):
        self.uploads = uploads  # playlistId -> [video_id]
        self.details = details  # video_id -> item cru da API

    def playlistItems(self):  # noqa: N802 - nome fixado pela API do Google
        return _Api(self._playlist)

    def videos(self):
        return _Api(self._videos)

    def _playlist(self, **kwargs):
        ids = self.uploads.get(kwargs["playlistId"], [])
        return {"items": [{"contentDetails": {"videoId": vid}} for vid in ids]}

    def _videos(self, **kwargs):
        ids = kwargs["id"].split(",")
        return {"items": [self.details[i] for i in ids if i in self.details]}


def _api_video(video_id, channel_id, views, *, days=30):
    published = (NOW - timedelta(days=days)).astimezone(ZoneInfo("UTC"))
    return {
        "id": video_id,
        "snippet": {
            "publishedAt": published.isoformat().replace("+00:00", "Z"),
            "channelId": channel_id,
            "channelTitle": f"Canal {channel_id}",
            "title": f"video {video_id}",
        },
        "statistics": {"viewCount": str(views)},
        "contentDetails": {"duration": "PT8M"},
    }


def test_estudo_por_jogo_usa_canais_do_channels_json(tmp_path, monkeypatch, clock):
    market = tmp_path / "market"
    market.mkdir()
    (market / "channels.json").write_text(
        json.dumps(
            {
                "grupos": {
                    "arma_br": [{"channel_id": "UC_arma", "uploads": "UU_arma"}],
                    "gt7_br": [{"channel_id": "UC_gt7", "uploads": "UU_gt7"}],
                    "ps5_br": [{"channel_id": "UC_ps5", "uploads": "UU_ps5"}],
                }
            }
        ),
        encoding="utf-8",
    )
    arma_ids = [f"arma{i}" for i in range(6)]
    gt7_ids = [f"gt7{i}" for i in range(6)]
    details = {}
    for i, vid in enumerate(arma_ids):
        details[vid] = _api_video(vid, "UC_arma", 9000 if i == 0 else 1000)
    for vid in gt7_ids:
        details[vid] = _api_video(vid, "UC_gt7", 500)
    service = _FakeYouTube({"UU_arma": arma_ids, "UU_gt7": gt7_ids, "UU_ps5": ["ps51"]}, details)

    async def factory():
        return service

    generated = NOW.astimezone(ZoneInfo("UTC"))
    refs = [
        {
            "video_id": f"ref{i:08d}",
            "title": f"gameplay {i}",
            "channel_id": f"UCother{i}",
            "channel_title": f"canal {i}",
            "published_at": (generated - timedelta(hours=48)).isoformat(),
            "metrics": {"views": 1000},
        }
        for i in range(20)
    ]

    async def fake_research(channel, game, platform):
        return {
            "generated_at": generated.isoformat(),
            "channel_id": channel,
            "brazilian_references": refs,
            "international_references": [],
        }

    monkeypatch.setattr(improvement_commands, "RESEARCH_COLLECTOR", fake_research)
    monkeypatch.setattr(improvement_commands, "CHANNEL_SERVICE_FACTORY", factory)
    monkeypatch.setattr(improvement_commands, "THUMB_FETCHER", lambda url: None)
    monkeypatch.delenv("VIDIQ_CREDITS", raising=False)
    monkeypatch.delenv("VIDIQ_ALLOW_CREDIT_USAGE", raising=False)

    result = improvement_commands.market_study(tmp_path, CHANNEL)

    assert set(result["jogos"]) == {"arma_reforger", "gran_turismo_7"}
    arma = result["jogos"]["arma_reforger"]
    gt7 = result["jogos"]["gran_turismo_7"]
    assert arma["canais"] == {"status": "OK", "canais": 1, "videos": 6, "erros": 0, "outliers": 1}
    assert gt7["canais"]["videos"] == 6
    assert (
        json.loads((market / "2026-12-11-arma_reforger.json").read_text(encoding="utf-8"))[
            "n_referencias"
        ]
        == 26
    )  # 20 do research + 6 do canal de arma; o ps5 não entra
    assert (market / "2026-12-11-gran_turismo_7.json").exists()
    assert not (market / "2026-12-11.json").exists()  # o arquivo por jogo substitui o antigo
    saved_arma = json.loads((market / "2026-12-11-arma_reforger.json").read_text(encoding="utf-8"))
    assert saved_arma["vidiq"]["status"] == "SEM_CREDITO_OU_DESLIGADO"


def test_vidiq_sem_verificador_de_creditos_nao_roda(tmp_path, monkeypatch, clock):
    calls = []

    async def fake_tool():
        calls.append(1)
        return {"ok": True}

    async def no_research(channel, game, platform):
        return {
            "generated_at": NOW.isoformat(),
            "channel_id": channel,
            "brazilian_references": [],
            "international_references": [],
        }

    monkeypatch.setattr(improvement_commands, "RESEARCH_COLLECTOR", no_research)
    monkeypatch.setattr(
        improvement_commands, "vidiq_tools", lambda game, platform: {"outliers": fake_tool}
    )
    monkeypatch.delenv("VIDIQ_CREDITS", raising=False)
    monkeypatch.delenv("VIDIQ_ALLOW_CREDIT_USAGE", raising=False)

    improvement_commands.market_study(tmp_path, CHANNEL)

    assert calls == []
    saved = json.loads(
        (tmp_path / "market" / "2026-12-11-arma_reforger.json").read_text(encoding="utf-8")
    )
    assert saved["vidiq"]["status"] == "SEM_CREDITO_OU_DESLIGADO"


# --- SEO ----------------------------------------------------------------------------


def _metric(learning, ledger, video_id, metric, value, published):
    record_observation(
        ledger,
        f"{video_id}:{metric}",
        value=value,
        source="youtube_analytics_age",
        evidence_id=f"t:{video_id}:{metric}",
        observed_at=NOW,
        dimensions={"age_days": 7, "format": "live", "published_at": published},
        base_dir=learning,
    )


def test_seo_candidatos_escolhe_o_pior_da_coorte(tmp_path):
    learning = tmp_path / "learning"
    published = (NOW - timedelta(days=20)).isoformat()
    for video_id, views in (("liveA", 300), ("liveB", 280), ("liveC", 320), ("liveD", 40)):
        _metric(learning, "live_performance", video_id, "views", views, published)
        _metric(learning, "live_performance", video_id, "watch_time_min", views * 2, published)
    result = seo_candidates(learning, now=NOW)
    assert result["status"] == "OK"
    assert result["candidatos"][0]["video_id"] == "liveD"
    assert result["candidatos"][0]["ordem"] == "preparar otimização do vídeo liveD"


def test_seo_candidatos_respeita_teste_do_studio(tmp_path):
    learning = tmp_path / "learning"
    published = (NOW - timedelta(days=20)).isoformat()
    for video_id, views in (("liveA", 300), ("liveB", 280), ("liveC", 320), ("liveD", 40)):
        _metric(learning, "live_performance", video_id, "views", views, published)
    result = seo_candidates(learning, now=NOW, hold={"liveD"})
    assert "liveD" not in [row["video_id"] for row in result["candidatos"]]


def test_seo_sem_ledgers_nao_tem_candidatos(tmp_path):
    result = seo_candidates(tmp_path / "learning", now=NOW)
    assert result == {
        "status": "SEM_CANDIDATOS",
        "idade_da_coorte": 7,
        "avaliados": 0,
        "candidatos": [],
    }
    assert json.dumps(result)


# --- caixa do Gemini ------------------------------------------------------------------


def test_filtro_de_jogo_nao_confunde_arma_com_armadilha():
    from src.application.services.daily_cover_flow import belongs_to_game

    assert belongs_to_game("A ARMADILHA PERFEITA no Ghost Recon", "Arma Reforger") is False
    assert belongs_to_game("Soldado desarmado no Need for Speed", "Arma Reforger") is False
    assert belongs_to_game("Emboscada no ARMA: noite no Texas", "Arma Reforger") is True


def test_caixa_leva_dicas_do_nicho_sem_mexer_no_oculos(tmp_path, monkeypatch):
    from src.application.services import daily_cover_flow

    monkeypatch.setattr(
        daily_cover_flow,
        "niche_hints",
        lambda storage: {"capas": "Capas mais claras.", "titulos": "Títulos com pergunta."},
    )
    folder = daily_cover_flow.write_inbox(
        tmp_path, video={"id": "vid00000001", "title": "t"}, prompt="PROMPT BASE", reference=None
    )
    text = (folder / "prompt.md").read_text(encoding="utf-8")
    prompt_part = text.split("## Prompt", 1)[1]
    assert "PROMPT BASE" in prompt_part
    assert "Capas mais claras." in prompt_part
    assert "não mude o óculos GPNVG-18" in prompt_part
    assert "Títulos com pergunta." in text


def test_sem_estudo_nao_ha_dicas(tmp_path):
    from src.application.services.daily_cover_flow import niche_hints

    assert niche_hints(tmp_path) == {"capas": "", "titulos": ""}


def test_short_com_ao_vivo_no_titulo_e_short():
    import asyncio
    from types import SimpleNamespace

    from src.application.services.daily_cover_flow import list_videos_for_audit

    class Client:
        async def list_channel_videos(self, playlist):
            return [SimpleNamespace(youtube_video_id="short000001")], 1

        async def enrich_video_metadata(self, ids):
            return {
                "short000001": SimpleNamespace(
                    title="Arma Reforger PS5 AO VIVO: combate no J4CKASS",
                    published_at="2026-11-04T01:46:12Z",
                    view_count=242,
                    duration_seconds=21.0,
                    privacy_status="public",
                    thumbnails={},
                )
            }

    rows = asyncio.run(list_videos_for_audit(Client(), "UU_x"))
    assert rows[0]["format"] == "short"
