"""Testes do estudo diário do mercado (spec 017, skill mercado-que-funciona).

O research é falso e segue o formato real de collect_daily_research. Nenhuma rede,
nenhum vidIQ de verdade: o cliente é uma função de teste.
"""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from src.application.services.learned_patterns import SAO_PAULO, LearnedPatterns
from src.application.services.market_study import market_hints, study_market
from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
from src.infrastructure.vidiq.credit_ledger import CreditLedger

GEN = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 11)
GAME = "Arma Reforger"
NOW_SP = datetime(2026, 12, 11, 9, 0, tzinfo=SAO_PAULO)
NEUTRA = "Partida tensa no mapa grande parte {i}"
PERGUNTA = "Vale a pena jogar isso? parte {i}"


def _iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def _ref(i, title, views, *, hours=100, market="BR", tags=None, duration=None, fmt=None):
    published = GEN - timedelta(hours=hours) if hours is not None else None
    return {
        "video_id": f"vid{i}",
        "title": title,
        "channel_id": f"UC_canal_{i}",
        "channel_title": f"Canal {i}",
        "market": market,
        "url": f"https://www.youtube.com/watch?v=vid{i}",
        "published_at": _iso(published) if published else None,
        "metrics": {
            "views": views,
            "duration_seconds": duration,
            "likes": None,
            "comments": None,
            "status": "AVAILABLE" if views is not None else "UNAVAILABLE",
        },
        "tags": tags,
        "thumbnails": None,
        "format_evidence": {"format": fmt or "unclassified", "basis": "TEST"},
    }


def _research(br=(), intl=(), channel_id="UC_own"):
    return {
        "channel_id": channel_id,
        "game": GAME,
        "platform": "PS5",
        "generated_at": _iso(GEN),
        "brazilian_references": list(br),
        "international_references": list(intl),
        "unverified_references": [],
        "own_history": [],
        "keywords": [],
    }


def _market(outlier_titles, rest_titles, *, start=0):
    """Outliers com 1000 views (vph 10) e demais com 100 views (vph 1)."""
    refs = []
    for offset, title in enumerate(outlier_titles):
        refs.append(_ref(start + offset, title, 1000))
    for offset, title in enumerate(rest_titles):
        refs.append(_ref(start + 100 + offset, title, 100))
    return refs


def _pergunta_market():
    outliers = [PERGUNTA.format(i=i) for i in range(5)]
    rest = [NEUTRA.format(i=i) for i in range(6)]
    return _market(outliers, rest)


def _patterns(tmp_path: Path) -> LearnedPatterns:
    return LearnedPatterns(tmp_path / "learned_patterns.yaml", clock=lambda: NOW_SP)


def _guard(tmp_path: Path, *, monthly: int = 100, daily: int = 10, allow: bool = True):
    """Guard como o do comando: VIDIQ_CREDITS (allow) e ledger persistente com tetos."""
    ledger = CreditLedger(
        tmp_path / "credits.json",
        monthly_cap=monthly,
        daily_cap=daily,
        clock=lambda: NOW_SP,
    )
    return CreditBudgetGuard(
        policy=CreditPolicy(allow_credit_usage=allow),
        persistent_ledger=ledger,
    )


def _fake(calls, resposta=None, erro=None):
    async def call():
        calls.append(1)
        if erro is not None:
            raise erro
        return resposta if resposta is not None else {"ok": True}

    return call


def _run(tmp_path, refs, **kwargs):
    kwargs.setdefault("research", _research(br=refs))
    return study_market(
        game=GAME,
        platform="PS5",
        today=TODAY,
        storage=tmp_path / "storage",
        **kwargs,
    )


def _saved(tmp_path) -> dict:
    path = tmp_path / "storage" / "market" / "2026-12-11.json"
    return json.loads(path.read_text(encoding="utf-8"))


async def test_outliers_por_vph_sao_os_que_passam_de_2x_a_mediana(tmp_path):
    refs = _market([NEUTRA.format(i=i) for i in range(5)], [NEUTRA.format(i=i) for i in range(6)])
    result = await _run(tmp_path, refs)

    assert result["status"] == "ESTUDADO"
    assert result["outliers"] == 5
    data = _saved(tmp_path)
    assert data["mediana_vph"] == 1.0
    assert data["n_com_vph"] == 11
    assert {o["vph"] for o in data["outliers"]} == {10.0}


async def test_referencias_do_proprio_canal_e_nao_br_ou_intl_sao_ignoradas(tmp_path):
    refs = _market([NEUTRA.format(i=i) for i in range(5)], [NEUTRA.format(i=i) for i in range(6)])
    own = _ref(900, NEUTRA.format(i=900), 999999)
    own["channel_id"] = "UC_own"
    research = _research(br=[*refs, own])
    research["unverified_references"] = [_ref(901, NEUTRA.format(i=901), 999999)]

    result = await study_market(
        research=research,
        game=GAME,
        platform="PS5",
        today=TODAY,
        storage=tmp_path / "storage",
    )

    assert result["status"] == "ESTUDADO"
    data = _saved(tmp_path)
    assert data["n_referencias"] == 11
    assert all(o["titulo"] != NEUTRA.format(i=900) for o in data["outliers"])


async def test_amostra_pequena_nao_gera_outlier_nem_candidato(tmp_path):
    refs = [_ref(i, NEUTRA.format(i=i), 1000 * (i + 1)) for i in range(4)]
    patterns = _patterns(tmp_path)

    result = await _run(tmp_path, refs, patterns=patterns)

    assert result["status"] == "AMOSTRA_PEQUENA"
    assert result["outliers"] == 0
    assert result["motivo"] == "amostra pequena"
    assert result["candidatos"] == []
    assert patterns.all() == []


async def test_candidato_de_pergunta_com_lift_grande_e_gerado(tmp_path):
    patterns = _patterns(tmp_path)

    result = await _run(tmp_path, _pergunta_market(), patterns=patterns)

    assert result["candidatos"] == ["mercado:titulo_com_pergunta"]
    created = {p.id: p for p in patterns.all()}["mercado:titulo_com_pergunta"]
    assert created.kind == "title"
    assert created.scope["game"] == GAME
    assert created.status == "candidate"
    assert created.evidence["n_outliers"] == 5
    assert created.evidence["lift_pp"] == 100.0
    assert created.evidence["source"] == "public_youtube_research"
    assert created.evidence["date"] == "2026-12-11"


async def test_candidato_nao_e_gerado_com_lift_pequeno(tmp_path):
    outliers = [PERGUNTA.format(i=0), PERGUNTA.format(i=1)]
    outliers += [NEUTRA.format(i=i) for i in range(2, 5)]
    rest = [PERGUNTA.format(i=10), PERGUNTA.format(i=11)]
    rest += [NEUTRA.format(i=i) for i in range(12, 16)]
    patterns = _patterns(tmp_path)

    result = await _run(tmp_path, _market(outliers, rest), patterns=patterns)

    assert result["status"] == "ESTUDADO"
    assert result["outliers"] == 5
    assert result["candidatos"] == []
    assert patterns.all() == []


async def test_id_repetido_nao_duplica(tmp_path):
    patterns = _patterns(tmp_path)

    first = await _run(tmp_path, _pergunta_market(), patterns=patterns)
    second = await _run(tmp_path, _pergunta_market(), patterns=patterns)

    assert first["candidatos"] == ["mercado:titulo_com_pergunta"]
    assert second["candidatos"] == []
    assert second["ja_existentes"] == ["mercado:titulo_com_pergunta"]
    ids = [p.id for p in patterns.all()]
    assert ids.count("mercado:titulo_com_pergunta") == 1


async def test_vidiq_so_e_chamado_com_credito_e_cobra_o_custo_da_tool(tmp_path):
    calls = []
    guard = _guard(tmp_path, monthly=100, daily=10)

    await _run(
        tmp_path, _pergunta_market(), vidiq={"outliers": _fake(calls, {"ok": True})}, guard=guard
    )

    assert len(calls) == 1
    assert guard.persistent_ledger.remaining_month() == 95
    saved = _saved(tmp_path)["vidiq"]
    assert saved["status"] == "OK"
    assert saved["tools"]["outliers"]["custo"] == 5.0
    assert saved["tools"]["outliers"]["resultado"] == {"ok": True}


async def test_cada_tool_paga_o_proprio_custo_e_teto_diario_recusa_a_que_passa(tmp_path):
    calls_out, calls_trend, calls_kw = [], [], []
    guard = _guard(tmp_path, monthly=100, daily=10)
    vidiq = {
        "outliers": _fake(calls_out),
        "trending": _fake(calls_trend),
        "keyword_research": _fake(calls_kw),
    }

    await _run(tmp_path, _pergunta_market(), vidiq=vidiq, guard=guard)

    assert len(calls_out) == 1
    assert len(calls_trend) == 1
    assert calls_kw == []  # 5 + 5 = 10 = teto diário; a terceira tool nem roda
    tools = _saved(tmp_path)["vidiq"]["tools"]
    assert tools["keyword_research"]["status"] == "SEM_CREDITO_OU_DESLIGADO"
    assert guard.persistent_ledger.remaining_month() == 90
    assert guard.persistent_ledger.remaining_today() == 0


async def test_vidiq_nao_e_chamado_sem_credito(tmp_path):
    calls = []
    guard = _guard(tmp_path, monthly=1, daily=1)

    result = await _run(tmp_path, _pergunta_market(), vidiq={"outliers": _fake(calls)}, guard=guard)

    assert calls == []
    assert result["status"] == "ESTUDADO"
    assert _saved(tmp_path)["vidiq"]["status"] == "SEM_CREDITO_OU_DESLIGADO"
    assert guard.persistent_ledger.remaining_month() == 1


async def test_vidiq_com_allow_desligado_nao_chama_nada(tmp_path):
    calls = []
    guard = _guard(tmp_path, allow=False)

    await _run(tmp_path, _pergunta_market(), vidiq={"outliers": _fake(calls)}, guard=guard)

    assert calls == []
    assert _saved(tmp_path)["vidiq"]["status"] == "SEM_CREDITO_OU_DESLIGADO"
    assert guard.persistent_ledger.remaining_month() == 100


async def test_not_enough_credits_na_resposta_conta_como_sem_credito(tmp_path):
    calls = []
    guard = _guard(tmp_path, monthly=100, daily=10)
    resposta = {"error": "Not enough credits to run this tool"}

    result = await _run(
        tmp_path, _pergunta_market(), vidiq={"outliers": _fake(calls, resposta)}, guard=guard
    )

    assert len(calls) == 1
    assert result["status"] == "ESTUDADO"
    saved = _saved(tmp_path)["vidiq"]
    assert saved["status"] == "SEM_CREDITO_OU_DESLIGADO"
    assert saved["tools"]["outliers"]["motivo"] == "Not enough credits"
    assert guard.persistent_ledger.remaining_month() == 100


async def test_vidiq_desligado_quando_nao_pedido(tmp_path):
    await _run(tmp_path, _pergunta_market())

    assert _saved(tmp_path)["vidiq"]["status"] == "SEM_CREDITO_OU_DESLIGADO"


async def test_erro_do_vidiq_nao_derruba_o_estudo(tmp_path):
    guard = _guard(tmp_path, monthly=100, daily=10)

    async def vidiq():
        raise RuntimeError("boom")

    result = await _run(tmp_path, _pergunta_market(), vidiq={"outliers": vidiq}, guard=guard)

    assert result["status"] == "ESTUDADO"
    assert _saved(tmp_path)["vidiq"]["tools"]["outliers"] == {
        "status": "ERRO",
        "motivo": "RuntimeError",
    }
    assert guard.persistent_ledger.remaining_month() == 100


async def test_tool_sem_custo_conhecido_nao_e_cobrada_como_zero(tmp_path):
    calls = []
    guard = _guard(tmp_path, monthly=100, daily=10)

    await _run(tmp_path, _pergunta_market(), vidiq={"desconhecida": _fake(calls)}, guard=guard)

    assert calls == []
    assert _saved(tmp_path)["vidiq"]["tools"]["desconhecida"]["status"] == "ERRO"
    assert guard.persistent_ledger.remaining_month() == 100


async def test_arquivo_por_jogo_nao_entra_nas_dicas_do_dia(tmp_path):
    refs = _pergunta_market()
    await _run(tmp_path, refs, file_stem="2026-12-11-gran_turismo_7")
    market_dir = tmp_path / "storage" / "market"
    assert (market_dir / "2026-12-11-gran_turismo_7.json").exists()
    assert market_hints(tmp_path / "storage") == ""


async def test_arquivo_do_dia_e_gravado_com_os_campos(tmp_path):
    result = await _run(tmp_path, _pergunta_market())

    expected = tmp_path / "storage" / "market" / "2026-12-11.json"
    assert Path(result["path"]) == expected
    assert expected.is_file()
    data = json.loads(expected.read_text(encoding="utf-8"))
    for key in (
        "n_referencias",
        "n_outliers",
        "mediana_vph",
        "outliers",
        "perfil_outliers",
        "perfil_demais",
        "candidatos",
        "vidiq",
    ):
        assert key in data
    assert data["outliers"][0].keys() >= {"titulo", "canal", "vph", "url"}


async def test_dados_ausentes_nao_viram_zero(tmp_path):
    refs = _pergunta_market()
    refs.append(_ref(800, NEUTRA.format(i=800), None))
    refs.append(_ref(801, NEUTRA.format(i=801), 500, hours=None))

    await _run(tmp_path, refs)

    data = _saved(tmp_path)
    assert data["n_referencias"] == 13
    assert data["n_com_vph"] == 11
    assert data["mediana_vph"] == 1.0
    assert data["n_outliers"] == 5
    assert all(o["vph"] is not None for o in data["outliers"])
    assert data["perfil_demais"]["n"] == 8


async def test_tags_ausentes_ficam_ausentes_e_presentes_viram_candidato(tmp_path):
    refs = _pergunta_market()
    patterns = _patterns(tmp_path)
    await _run(tmp_path, refs, patterns=patterns)
    assert _saved(tmp_path)["perfil_outliers"]["tags_frequentes"] is None

    tagged = [
        _ref(
            300 + i,
            NEUTRA.format(i=300 + i),
            1000,
            tags=["arma", "gameplay"],
        )
        for i in range(5)
    ]
    rest = [_ref(400 + i, NEUTRA.format(i=400 + i), 100) for i in range(6)]
    fresh = _patterns(tmp_path / "t2")
    result = await _run(tmp_path / "t2", [*tagged, *rest], patterns=fresh)

    assert "mercado:tags" in result["candidatos"]
    assert _saved(tmp_path / "t2")["perfil_outliers"]["tags_frequentes"]["arma"] == 100.0


async def test_market_hints_sem_dados_devolve_vazio(tmp_path):
    assert market_hints(tmp_path / "storage") == ""


async def test_market_hints_com_dados_devolve_frases(tmp_path):
    await _run(tmp_path, _pergunta_market())

    hints = market_hints(tmp_path / "storage", days=7)

    assert "100% dos títulos que mais crescem têm pergunta." in hints
    assert 1 <= hints.count(".") <= 5


async def test_market_hints_ignora_arquivo_corrompido_e_amostra_pequena(tmp_path):
    folder = tmp_path / "storage" / "market"
    folder.mkdir(parents=True)
    (folder / "2026-12-10.json").write_text("{nao é json", encoding="utf-8")
    await _run(tmp_path, [_ref(1, NEUTRA.format(i=1), 1000)])

    assert market_hints(tmp_path / "storage", days=7) == ""
