from __future__ import annotations

from src.application.services.daily_finish_summary import finish_summary, render_markdown


def _short(candidate_id: str = "abc123", **overrides) -> dict:
    base = {
        "candidate_id": candidate_id,
        "kind": "shorts",
        "title": "Granada resolve?",
        "description": "Trecho de teste com combate.",
        "video_path": "/exemplo/short-1.mp4",
        "qc": {"ffprobe": {"duration_seconds": 15.0, "height": 1920}},
        "moment_source": "combat",
        "text_source": "dono",
    }
    base.update(overrides)
    return base


def _state(**overrides) -> dict:
    base = {
        "session_id": "2026-01-01-1",
        "live_id": "live-teste",
        "formats": {"shorts": "READY_FOR_REVIEW"},
        "candidates": {"abc123": _short()},
        "source_chapters": {"status": "READY", "count": 2, "text_path": None},
        "finish_result": {
            "live_id": "live-teste",
            "source_status": "DISPONÍVEL",
            "source": {"duration_seconds": 3600.0, "height": 1080},
        },
    }
    base.update(overrides)
    return base


def test_resumo_traz_chaves_em_portugues_e_campos_do_short():
    summary = finish_summary(_state(), reader_available=True)

    assert summary["sessao"] == "2026-01-01-1"
    assert summary["live_id"] == "live-teste"
    assert summary["fonte"] == {"duracao_min": 60.0, "altura": 1080}
    assert summary["formatos"] == {"shorts": "READY_FOR_REVIEW"}
    assert summary["shorts"] == [
        {
            "id": "abc123",
            "titulo": "Granada resolve?",
            "arquivo": "/exemplo/short-1.mp4",
            "duracao_s": 15.0,
            "origem": "combat",
            "texto_do_dono": True,
            "agendado": False,
        }
    ]
    assert summary["agendado"] == []
    assert summary["capitulos"] == {"status": "READY", "quantidade": 2, "arquivo": None}
    assert summary["avisos"] == []


def test_agendado_usa_order_id_e_result_status():
    state = _state(
        candidates={
            "abc123": _short(order_id="ordem-1", result={"status": "AGENDADO"}),
            "def456": _short("def456", kind="cuts", order_id="ordem-2"),
        }
    )
    summary = finish_summary(state, reader_available=True)

    assert summary["shorts"][0]["agendado"] is True
    assert summary["agendado"] == [
        {"id": "abc123", "tipo": "shorts", "status": "AGENDADO"},
        {"id": "def456", "tipo": "cuts", "status": None},
    ]
    assert summary["conferir"] == ["conferir no Studio o vídeo da live e a capa"]


def test_sem_shorts_e_sem_leitor_avisa_instalacao():
    summary = finish_summary(_state(candidates={}), reader_available=False)

    assert summary["shorts"] == []
    assert "o leitor de cenas não está instalado" in summary["avisos"]


def test_sem_shorts_com_leitor_pede_trecho():
    summary = finish_summary(_state(candidates={}), reader_available=True)

    assert "o leitor não achou combate; escolha trechos com --trecho" in summary["avisos"]
    assert "o leitor de cenas não está instalado" not in summary["avisos"]


def test_descricao_com_rotulo_do_detector_gera_aviso():
    state = _state(candidates={"abc123": _short(description="High visual activity no trecho")})
    summary = finish_summary(state, reader_available=True)

    assert "descrição com rótulo do detector; use `ajustar texto do short`" in summary["avisos"]


def test_descricao_natural_nao_gera_aviso_de_detector():
    summary = finish_summary(_state(), reader_available=True)

    assert not any("rótulo do detector" in aviso for aviso in summary["avisos"])


def test_capitulos_de_fala_em_maioria_geram_aviso(tmp_path):
    chapters = tmp_path / "chapters.txt"
    chapters.write_text(
        "00:00 Início\n"
        "06:35 Fala: “Oi.”\n"
        "12:54 Fala: “Tudo bem?”\n",
        encoding="utf-8",
    )
    state = _state(source_chapters={"status": "READY", "count": 3, "text_path": str(chapters)})

    summary = finish_summary(state, reader_available=True)

    assert "capítulos fracos (frases de fala); não aplique como estão" in summary["avisos"]


def test_capitulos_de_fala_em_minoria_nao_geram_aviso(tmp_path):
    chapters = tmp_path / "chapters.txt"
    chapters.write_text(
        "00:00 Início\n"
        "06:35 Fala: “Oi.”\n"
        "12:54 Combate observado no jogo\n"
        "19:00 Início\n",
        encoding="utf-8",
    )
    state = _state(source_chapters={"status": "READY", "count": 4, "text_path": str(chapters)})

    summary = finish_summary(state, reader_available=True)

    assert not any("capítulos fracos" in aviso for aviso in summary["avisos"])


def test_gravacao_nao_disponivel_gera_aviso():
    state = _state()
    state["finish_result"]["source_status"] = "PENDENTE"

    summary = finish_summary(state, reader_available=True)

    assert "a gravação ainda não ficou disponível" in summary["avisos"]


def test_short_nao_agendado_pede_assistir_com_audio():
    summary = finish_summary(_state(), reader_available=True)

    assert summary["conferir"] == [
        "assistir cada Short com áudio antes de publicar",
        "conferir no Studio o vídeo da live e a capa",
    ]


def test_estado_vazio_nao_quebra():
    summary = finish_summary({}, reader_available=False)

    assert summary["shorts"] == []
    assert summary["agendado"] == []
    assert summary["fonte"] == {"duracao_min": None, "altura": None}
    assert summary["conferir"] == ["conferir no Studio o vídeo da live e a capa"]


def test_render_markdown_tem_blocos_em_portugues():
    summary = finish_summary(_state(candidates={}), reader_available=False)

    text = render_markdown(summary)

    assert text.startswith("# Resumo da live live-teste")
    for bloco in ("## Fonte", "## Formatos", "## Shorts (0)", "## Avisos", "## Conferir"):
        assert bloco in text
    assert "o leitor de cenas não está instalado" in text
    assert "conferir no Studio o vídeo da live e a capa" in text
