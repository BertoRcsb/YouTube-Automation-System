"""Testes do repositório de padrões aprendidos (spec 017, T4.3)."""

from datetime import datetime

import pytest

from src.application.services.learned_patterns import (
    DEFAULT_PATH,
    SAO_PAULO,
    LearnedPatterns,
    LearnedPatternsError,
)

NOW = datetime(2026, 12, 11, 10, 30, 0, tzinfo=SAO_PAULO)


def _clock():
    return NOW


def _store(path):
    return LearnedPatterns(path, clock=_clock)


def _add(store, pattern_id="titulo-pergunta", kind="title", scope=None, status_evidence=None):
    return store.add_candidate(
        pattern_id,
        kind,
        scope if scope is not None else {"game": "arma_reforger", "platform": "PS5"},
        {"texto": "pergunta no titulo"},
        status_evidence
        if status_evidence is not None
        else {"n": 12, "lift": 0.18, "window": "28d"},
    )


def test_arquivo_ausente_devolve_lista_vazia_sem_criar_arquivo(tmp_path):
    path = tmp_path / "learned_patterns.yaml"
    store = _store(path)

    assert store.all() == []
    assert store.active("title") == []
    assert not path.exists()


def test_arquivo_vazio_real_do_repositorio_carrega_sem_erro():
    assert DEFAULT_PATH.exists()
    assert isinstance(LearnedPatterns(clock=_clock).all(), list)


def test_arquivo_so_com_cabecalho_carrega_vazio(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text("# so comentario\nversion: 1\npatterns: []\n", encoding="utf-8")

    assert _store(path).all() == []


def test_add_candidate_grava_e_nao_entra_em_active(tmp_path):
    path = tmp_path / "p.yaml"
    store = _store(path)

    pattern = _add(store)

    assert pattern.status == "candidate"
    assert pattern.promoted_at is None
    assert pattern.updated_at == NOW.isoformat(timespec="seconds")
    assert pattern.scope == {"game": "arma_reforger", "platform": "PS5"}
    assert store.active("title") == []
    assert [p.id for p in store.all()] == ["titulo-pergunta"]


def test_promote_vira_baseline_e_entra_em_active(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store)

    promoted = store.promote("titulo-pergunta", evidence={"lift": 0.25, "window": "56d"})

    assert promoted.status == "baseline"
    assert promoted.promoted_at == NOW.isoformat(timespec="seconds")
    assert promoted.evidence == {"n": 12, "lift": 0.25, "window": "56d"}
    assert [p.id for p in store.active("title", game="arma_reforger")] == ["titulo-pergunta"]


def test_promote_so_aceita_candidate(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store)
    store.promote("titulo-pergunta")

    with pytest.raises(ValueError, match="só candidate"):
        store.promote("titulo-pergunta")

    store.reject("titulo-pergunta", "resultado caiu")
    with pytest.raises(ValueError, match="só candidate"):
        store.promote("titulo-pergunta")


def test_reject_guarda_motivo_e_sai_do_active(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store)
    store.promote("titulo-pergunta")

    rejected = store.reject("titulo-pergunta", "amostra pequena demais")

    assert rejected.status == "rejected"
    assert rejected.evidence["rejected_reason"] == "amostra pequena demais"
    assert store.active("title") == []


def test_reject_exige_motivo(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store)

    with pytest.raises(ValueError, match="motivo"):
        store.reject("titulo-pergunta", "   ")


def test_demote_volta_a_candidate_com_motivo(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store)
    store.promote("titulo-pergunta")

    demoted = store.demote("titulo-pergunta", "lift caiu nas ultimas 4 semanas")

    assert demoted.status == "candidate"
    assert demoted.promoted_at is None
    assert demoted.evidence["demoted_reason"] == "lift caiu nas ultimas 4 semanas"
    assert store.active("title") == []


def test_demote_so_aceita_baseline(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store)

    with pytest.raises(ValueError, match="só baseline"):
        store.demote("titulo-pergunta", "motivo")


def test_active_filtra_por_kind(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store, "t1", kind="title")
    _add(store, "d1", kind="description")
    store.promote("t1")
    store.promote("d1")

    assert [p.id for p in store.active("title")] == ["t1"]
    assert [p.id for p in store.active("description")] == ["d1"]
    assert store.active("tags") == []


def test_active_filtra_por_scope(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store, "ps5", scope={"game": "arma_reforger", "platform": "PS5"})
    _add(store, "pc", scope={"game": "arma_reforger", "platform": "PC"})
    _add(store, "gt7", scope={"game": "gt7", "format": "short"})
    for pid in ("ps5", "pc", "gt7"):
        store.promote(pid)

    assert [p.id for p in store.active("title", game="arma_reforger", platform="PS5")] == ["ps5"]
    assert [p.id for p in store.active("title", game="arma_reforger")] == ["ps5", "pc"]
    # Padrão sem a chave `format` no scope vale para qualquer formato.
    assert [p.id for p in store.active("title", game="gt7", format="short")] == ["gt7"]
    assert [p.id for p in store.active("title", game="gt7", format="longform")] == []
    assert [p.id for p in store.active("title", format="short")] == ["ps5", "pc", "gt7"]


def test_active_padrao_sem_scope_vale_para_qualquer_valor(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store, "geral", scope={})
    store.promote("geral")

    assert [p.id for p in store.active("title", game="gt7", format="short", platform="PC")] == [
        "geral"
    ]
    assert [p.id for p in store.active("title")] == ["geral"]


def test_active_argumento_none_nao_filtra(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store, "ps5", scope={"game": "arma_reforger", "platform": "PS5"})
    store.promote("ps5")

    assert [p.id for p in store.active("title", platform=None)] == ["ps5"]
    assert [p.id for p in store.active("title", game=None, platform="PC")] == []


def test_id_duplicado_recusado(tmp_path):
    store = _store(tmp_path / "p.yaml")
    _add(store)

    with pytest.raises(ValueError, match="já existe"):
        _add(store)


def test_kind_invalido_recusado(tmp_path):
    store = _store(tmp_path / "p.yaml")

    with pytest.raises(ValueError, match="kind inválido"):
        _add(store, kind="thumbnail")
    assert not (tmp_path / "p.yaml").exists()


def test_padrao_inexistente_recusado(tmp_path):
    store = _store(tmp_path / "p.yaml")

    with pytest.raises(ValueError, match="não encontrado"):
        store.promote("nao-existe")


def test_yaml_invalido_levanta_erro_e_nao_apaga_arquivo(tmp_path):
    path = tmp_path / "p.yaml"
    broken = "version: 1\npatterns: [item sem fechar\n"
    path.write_text(broken, encoding="utf-8")
    store = _store(path)

    with pytest.raises(LearnedPatternsError):
        store.all()
    with pytest.raises(LearnedPatternsError):
        _add(store)

    assert path.read_text(encoding="utf-8") == broken


def test_estrutura_invalida_levanta_erro_sem_tocar_arquivo(tmp_path):
    path = tmp_path / "p.yaml"
    content = "version: 1\npatterns:\n  - id: x\n    kind: nope\n    status: baseline\n"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(LearnedPatternsError, match="kind inválido"):
        _store(path).all()
    assert path.read_text(encoding="utf-8") == content


def test_duas_instancias_enxergam_mudancas_uma_da_outra(tmp_path):
    path = tmp_path / "p.yaml"
    first = _store(path)
    second = _store(path)

    _add(first)
    assert [p.id for p in second.all()] == ["titulo-pergunta"]

    second.promote("titulo-pergunta")
    assert [p.status for p in first.all()] == ["baseline"]
    assert [p.id for p in first.active("title")] == ["titulo-pergunta"]

    # A primeira instância, com leitura antiga na memória, não sobrescreve a mudança.
    _add(first, "segundo", kind="tags")
    assert {p.id: p.status for p in second.all()} == {
        "titulo-pergunta": "baseline",
        "segundo": "candidate",
    }


def test_ordem_das_chaves_e_cabecalho_preservados(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text(
        "# cabecalho do arquivo\nversion: 1\npatterns: []\n",
        encoding="utf-8",
    )
    store = _store(path)

    _add(store)
    store.promote("titulo-pergunta")
    store.reject("titulo-pergunta", "teste")

    text = path.read_text(encoding="utf-8")
    assert text.startswith("# cabecalho do arquivo\n")
    positions = [
        text.index(key)
        for key in ("id:", "kind:", "scope:", "rule:", "evidence:", "status:", "promoted_at:")
    ]
    assert positions == sorted(positions)
    assert text.index("version:") < text.index("patterns:")


def test_acentos_sao_gravados_sem_escape(tmp_path):
    path = tmp_path / "p.yaml"
    store = _store(path)
    store.add_candidate("acento", "description", {}, {"texto": "não é clickbait"}, {})

    assert "não é clickbait" in path.read_text(encoding="utf-8")
