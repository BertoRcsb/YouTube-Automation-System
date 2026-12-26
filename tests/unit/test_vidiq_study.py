"""Testes do estudo pago do vidIQ (`estudar o vidiq`, spec 018 T26a).

Cliente falso, ledger e cache em ``tmp_path``. Nada chama o vidIQ de verdade.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from src.application.services import vidiq_study as study
from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
from src.infrastructure.vidiq.credit_ledger import CreditLedger
from src.infrastructure.vidiq.research_cache import VidIQResearchCache

SP = ZoneInfo("America/Sao_Paulo")
HOJE = date(2026, 12, 11)
AGORA = datetime(2026, 12, 11, 12, 0, tzinfo=SP)


class FakeClient:
    """Cliente vidIQ falso: registra as chamadas e responde por ferramenta."""

    def __init__(self, *, saldo=100, respostas=None, erros=()):
        self.saldo = saldo
        self.respostas = respostas or {}
        self.erros = set(erros)
        self.chamadas: list[tuple[str, dict]] = []

    async def call_tool(self, nome, argumentos=None):
        self.chamadas.append((nome, dict(argumentos or {})))
        if nome == study.BALANCE_TOOL:
            return SimpleNamespace(data={"balance": self.saldo}, text=None, is_error=False)
        if nome in self.erros:
            raise RuntimeError("token secreto do vidIQ expirado")
        if nome in self.respostas:
            return self.respostas[nome]
        return SimpleNamespace(
            data={"items": [{"title": f"video de {nome}", "channelTitle": "Canal"}]},
            text=None,
            is_error=False,
        )

    def chamadas_pagas(self):
        return [c for c in self.chamadas if c[0] != study.BALANCE_TOOL]


def _guard(tmp_path: Path, *, teto=study.TETO_CREDITOS, diario=500, mensal=2000):
    ledger = CreditLedger(
        tmp_path / "credits.json",
        monthly_cap=mensal,
        daily_cap=diario,
        clock=lambda: AGORA,
    )
    return CreditBudgetGuard(
        policy=CreditPolicy(allow_credit_usage=True, max_credits_per_video=teto),
        persistent_ledger=ledger,
    )


def _cache(tmp_path: Path) -> VidIQResearchCache:
    return VidIQResearchCache(storage_path=str(tmp_path / "storage"), ttl_hours=24)


async def _run(tmp_path, client=None, **kwargs):
    client = client or FakeClient()
    kwargs.setdefault("guard", _guard(tmp_path))
    kwargs.setdefault("cache", _cache(tmp_path))
    result = await study.estudar_vidiq(client, storage=tmp_path / "storage", hoje=HOJE, **kwargs)
    return result, client


# ----- plano -----------------------------------------------------------------


def test_plano_tem_22_chamadas_e_cabe_no_teto():
    plano = study.plano_chamadas(HOJE)

    assert len(plano) == 22
    assert len(plano) * study.CUSTO_CHAMADA <= study.TETO_CREDITOS


def test_plano_segue_a_prioridade_capas_youtube_reels():
    plano = study.plano_chamadas(HOJE)
    grupos = [item["grupo"] for item in plano]

    assert grupos == ["capas"] * 9 + ["youtube"] * 11 + ["reels"] * 2
    assert [c["argumentos"]["videoId"] for c in plano[4:9]] == list(study.VIDEOS_CAPA)


def test_plano_usa_os_nomes_e_argumentos_da_tarefa():
    plano = study.plano_chamadas(HOJE)
    thumbs = [i for i in plano if i["ferramenta"] == "vidiq_title_thumbnail_wins"]
    reels = [i for i in plano if i["ferramenta"] == "vidiq_instagram_tiktok_outlier_search"]

    assert {i["argumentos"]["changeType"] for i in thumbs} == {"thumbnail", "both"}
    assert {i["argumentos"]["publishedWithin"] for i in thumbs} == {"3_months"}
    assert {i["argumentos"]["summary"] for i in thumbs} == {"arma reforger", "gran turismo 7"}
    assert {i["argumentos"]["datePostedAfter"] for i in reels} == {"2026-09-12"}
    assert all("audienceQuery" in i["argumentos"] for i in reels)


def test_resultado_desligado_nao_tem_gasto_nem_arquivo():
    resultado = study.resultado_desligado()

    assert resultado["status"] == "SEM_CREDITO_OU_DESLIGADO"
    assert resultado["creditos_gastos"] == 0.0
    assert resultado["chamadas"] == []
    assert resultado["arquivo"] is None


# ----- fluxo normal ------------------------------------------------------------


async def test_rodada_completa_gasta_110_grava_arquivo_e_sem_resposta_bruta(tmp_path):
    result, client = await _run(tmp_path, FakeClient(saldo=500))

    assert result["status"] == "OK"
    assert result["creditos_gastos"] == 110.0
    assert len(client.chamadas_pagas()) == 22
    assert result["saldo_antes"] == 500
    assert result["saldo_depois"] == 500
    arquivo = Path(result["arquivo"])
    assert arquivo == tmp_path / "storage" / "market" / "vidiq-2026-12-11.json"
    gravado = json.loads(arquivo.read_text(encoding="utf-8"))
    assert gravado["creditos_gastos"] == 110.0
    assert len(gravado["chamadas"]) == 22
    assert set(gravado["chamadas"][0]) >= {"ferramenta", "argumentos", "status", "creditos"}
    assert "raw" not in json.dumps(gravado)


async def test_destaques_saem_do_resultado_sem_campos_brutos(tmp_path):
    respostas = {
        "vidiq_outliers": SimpleNamespace(
            data={
                "outliers": [
                    {
                        "title": "Titulo " * 40,
                        "channelTitle": "Canal",
                        "views": 900,
                        "outlierScore": 4.2,
                    }
                ]
                * 50
            },
            text=None,
            is_error=False,
        )
    }
    result, _ = await _run(tmp_path, FakeClient(saldo=500, respostas=respostas))

    outliers = [c for c in result["chamadas"] if c["ferramenta"] == "vidiq_outliers"][0]
    assert len(outliers["destaques"]) == study.DESTAQUES_MAX
    assert outliers["destaques"][0]["views"] == 900
    assert outliers["destaques"][0]["razao"] == 4.2
    assert len(outliers["destaques"][0]["titulo"]) <= 200


async def test_resposta_em_texto_vira_no_maximo_40_linhas(tmp_path):
    texto = "\n".join("linha " + "x" * 300 for _ in range(60))
    respostas = {"vidiq_trending_videos": SimpleNamespace(data=None, text=texto, is_error=False)}
    result, _ = await _run(tmp_path, FakeClient(saldo=500, respostas=respostas))

    trending = [c for c in result["chamadas"] if c["ferramenta"] == "vidiq_trending_videos"][0]
    assert len(trending["destaques"]) == 40
    assert all(len(d["linha"]) <= 200 for d in trending["destaques"])


def test_saldo_de_le_numero_do_data_ou_do_texto():
    assert study.saldo_de(SimpleNamespace(data={"credits": 87}, text=None)) == 87.0
    assert study.saldo_de(SimpleNamespace(data=None, text="Saldo: 42 créditos")) == 42.0
    assert study.saldo_de(SimpleNamespace(data={"x": True}, text="sem número")) is None


# ----- teto, ledger, saldo ------------------------------------------------------


async def test_teto_da_ordem_para_e_relata_o_que_ja_fez(tmp_path):
    result, client = await _run(tmp_path, guard=_guard(tmp_path, teto=20.0))

    assert result["status"] == "PARCIAL"
    assert "VIDIQ_MAX_CREDITS_PER_VIDEO" in result["motivo_parada"]
    assert result["creditos_gastos"] == 20.0
    assert len(client.chamadas_pagas()) == 4
    assert result["nao_feitas"] == 18


async def test_ledger_diario_recusa_e_para(tmp_path):
    result, client = await _run(tmp_path, guard=_guard(tmp_path, diario=10))

    assert result["status"] == "PARCIAL"
    assert "teto diário" in result["motivo_parada"]
    assert result["creditos_gastos"] == 10.0
    assert len(client.chamadas_pagas()) == 2


async def test_saldo_menor_que_a_proxima_chamada_faz_so_o_que_cabe(tmp_path):
    result, client = await _run(tmp_path, FakeClient(saldo=12))

    assert result["status"] == "PARCIAL"
    assert "VIDIQ_MIN_CREDIT_RESERVE" in result["motivo_parada"]
    assert len(client.chamadas_pagas()) == 2
    assert result["creditos_gastos"] == 10.0


async def test_not_enough_credits_conta_como_sem_credito_e_para(tmp_path):
    respostas = {
        "vidiq_outliers": SimpleNamespace(
            data=None, text="Error: Not enough credits", is_error=True
        )
    }
    result, client = await _run(tmp_path, FakeClient(saldo=500, respostas=respostas))

    assert result["status"] == "PARCIAL"
    assert result["motivo_parada"] == study.NOT_ENOUGH
    sem = [c for c in result["chamadas"] if c["status"] == study.SEM_CREDITO]
    assert len(sem) == 1 and sem[0]["creditos"] == 0.0
    # 9 capas OK (45 créditos); a 10ª chamada (primeiro outlier) volta sem crédito.
    assert result["creditos_gastos"] == 45.0
    assert result["nao_feitas"] == 22 - 9 - 1
    assert len(client.chamadas_pagas()) == 10


async def test_limite_diario_de_70_do_ledger_corta_a_rodada_real(tmp_path):
    result, client = await _run(tmp_path, guard=_guard(tmp_path, diario=70))

    assert result["status"] == "PARCIAL"
    assert "teto diário" in result["motivo_parada"]
    assert result["creditos_gastos"] == 70.0
    assert len(client.chamadas_pagas()) == 14


# ----- cache e erro -----------------------------------------------------------


async def test_cache_nao_gasta_credito_na_segunda_rodada(tmp_path):
    primeira, _ = await _run(tmp_path, FakeClient(saldo=500))
    assert primeira["creditos_gastos"] == 110.0

    segunda, client = await _run(tmp_path, FakeClient(saldo=500))

    assert segunda["creditos_gastos"] == 0.0
    assert client.chamadas_pagas() == []
    assert {c["status"] for c in segunda["chamadas"]} == {"CACHE"}


async def test_erro_de_uma_chamada_e_mascarado_e_nao_derruba_as_outras(tmp_path):
    result, client = await _run(
        tmp_path,
        FakeClient(saldo=500, erros={"vidiq_outliers"}),
    )

    assert result["status"] == "PARCIAL"
    assert result["motivo_parada"] is None
    erros = [c for c in result["chamadas"] if c["status"] == "ERRO"]
    assert len(erros) == 4  # 2 temas x 2 formatos de vidiq_outliers
    assert all(c["motivo"] == "RuntimeError" for c in erros)
    assert "token" not in json.dumps(result)
    assert result["creditos_gastos"] == 110.0 - 20.0
    assert len(client.chamadas_pagas()) == 22


async def test_resposta_de_erro_sem_texto_de_credito_nao_gasta(tmp_path):
    respostas = {"vidiq_score_thumbnail": SimpleNamespace(data=None, text="falhou", is_error=True)}
    result, _ = await _run(tmp_path, FakeClient(saldo=500, respostas=respostas))

    erros = [c for c in result["chamadas"] if c["status"] == "ERRO"]
    assert len(erros) == 5
    assert result["creditos_gastos"] == 110.0 - 25.0


def test_estudo_sem_nenhuma_chamada_por_falta_de_saldo_e_sem_saldo():
    """Saldo zero: a primeira chamada recusada pelo guard vira SEM_SALDO, não PARCIAL."""
    import asyncio
    from datetime import date
    from types import SimpleNamespace

    from src.application.services import vidiq_study as study

    class Cliente:
        async def call_tool(self, name, arguments=None):
            if name == "vidiq_balance":
                return SimpleNamespace(data={"totalCredits": 0}, text="", is_error=False)
            raise AssertionError("nenhuma ferramenta paga pode ser chamada sem saldo")

    class Guard:
        def initialize_run(self, balance=None):
            self.balance = balance

        def authorize(self, name, cost):
            from src.infrastructure.vidiq.credit_guard import InsufficientCreditsError

            raise InsufficientCreditsError("saldo 0")

        def record(self, name, cost):  # pragma: no cover
            raise AssertionError

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        result = asyncio.run(
            study.estudar_vidiq(
                Cliente(), storage=Path(tmp), hoje=date(2026, 12, 14), guard=Guard()
            )
        )
    assert result["status"] == "SEM_SALDO"
    assert result["creditos_gastos"] == 0
    assert result["motivo_parada"]
