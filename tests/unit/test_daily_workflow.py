"""Spec 018 T33: the owner's own text for a Short not yet authorized (local, no remote effect)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.application.services.daily_session_store import DailySessionError, DailySessionStore
from src.application.services.daily_title import niche_title_check
from src.application.services.daily_workflow import DailyWorkflow

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
SESSION = "sessao-1"
CID = "149cec22b54b23b0e3c8"
HOOK = "Essa explosão estourou do meu lado!"
OLD_TITLE = "Velho gancho #armareforger #milsim"
DESCRIPTION = "Nesta cena o squad segurou a ponte até o reforço chegar."


def _session(tmp_path: Path, candidates: dict) -> DailySessionStore:
    store = DailySessionStore(tmp_path / "live_sessions", CHANNEL)
    store.directory(SESSION).mkdir(parents=True)
    store.save(
        {
            "session_id": SESSION,
            "channel_id": CHANNEL,
            "phase": "PREPARED",
            "status": "PREPARED",
            "date": "2026-12-12",
            "created_at": "2026-12-12T10:00:00+00:00",
            "context": {"game": "Arma Reforger"},
            "candidates": candidates,
        }
    )
    return store


def _short(**overrides) -> dict:
    row = {
        "candidate_id": CID,
        "kind": "shorts",
        "video_path": "unused-short.mp4",
        "title": OLD_TITLE,
        "title_niche_check": ["sem a hashtag do jogo"],
        "description": "Descrição antiga.",
        "tags": ["armareforger", "milsim"],
        "qc": {"passed": True},
        "report": {
            "status": "READY_FOR_REVIEW",
            "packaging_review": {"hook_ok": False},
            "quality": {"ok": True},
        },
    }
    row.update(overrides)
    return row


def _run(store: DailySessionStore, candidate_id: str = CID, **overrides) -> dict:
    kwargs = {"title_hook": HOOK, "description": DESCRIPTION, **overrides}
    return DailyWorkflow(store, None, lambda _: None).set_candidate_text(
        SESSION, candidate_id, **kwargs
    )


def test_ajusta_gancho_e_descricao_e_mantem_as_hashtags_do_titulo(tmp_path):
    store = _session(tmp_path, {CID: _short()})

    result = _run(store)

    assert result == {
        "session_id": SESSION,
        "candidate_id": CID,
        "title": f"{HOOK} #armareforger #milsim",
        "description": DESCRIPTION,
        "text_source": "dono",
    }
    saved = store.load(SESSION)["candidates"][CID]
    assert saved["title"] == f"{HOOK} #armareforger #milsim"
    assert saved["description"] == DESCRIPTION
    assert saved["text_source"] == "dono"
    assert saved["title_niche_check"] == niche_title_check(
        saved["title"], game="Arma Reforger", kind="shorts"
    )


def test_mexe_so_em_texto_e_revisao_velha(tmp_path):
    before = _short()
    store = _session(tmp_path, {CID: before})

    _run(store)

    saved = store.load(SESSION)["candidates"][CID]
    for key in ("candidate_id", "kind", "video_path", "tags", "qc"):
        assert saved[key] == before[key]
    assert "packaging_review" not in saved["report"]
    assert saved["report"]["quality"] == {"ok": True}
    assert saved["report"]["status"] == "READY_FOR_REVIEW"


def test_sem_hashtags_no_titulo_usa_as_do_nicho(tmp_path):
    store = _session(tmp_path, {CID: _short(title="Sem tag nenhuma")})

    result = _run(store)

    assert result["title"] == f"{HOOK} #armareforger #gaming #milsim #ps5"


def test_recusa_candidato_inexistente(tmp_path):
    store = _session(tmp_path, {CID: _short()})

    with pytest.raises(DailySessionError, match="ausente"):
        _run(store, candidate_id="0" * 20)


def test_recusa_short_ja_com_order_id(tmp_path):
    store = _session(tmp_path, {CID: _short(order_id="ordem-1")})

    with pytest.raises(DailySessionError, match="já foi autorizado"):
        _run(store)
    assert store.load(SESSION)["candidates"][CID]["title"] == OLD_TITLE


def test_recusa_candidato_que_nao_e_short(tmp_path):
    store = _session(tmp_path, {CID: _short(kind="cuts")})

    with pytest.raises(DailySessionError, match="Short"):
        _run(store)


@pytest.mark.parametrize(
    ("hook", "motivo"),
    [
        ("High visual activity frame", "detector"),
        ("Combate observado no jogo", "observado no jogo"),
        ("Explosão no saco de areia", "rótulo de evento"),
        ("Essa explosão #armareforger", "hashtags"),
    ],
)
def test_recusa_gancho_com_texto_de_detector_ou_rotulo(tmp_path, hook, motivo):
    store = _session(tmp_path, {CID: _short()})

    with pytest.raises(DailySessionError, match=motivo):
        _run(store, title_hook=hook)
    assert store.load(SESSION)["candidates"][CID]["title"] == OLD_TITLE


def test_recusa_gancho_vazio(tmp_path):
    store = _session(tmp_path, {CID: _short()})

    with pytest.raises(DailySessionError, match="vazio"):
        _run(store, title_hook="   ")


@pytest.mark.parametrize(
    ("description", "motivo"),
    [
        ("Combate observado no jogo", "detector"),
        ("Deslocamento sem combate no trecho", "detector"),
        ("   ", "vazia"),
        ("é" * 2600, "5.000 bytes"),  # 5200 bytes em UTF-8
    ],
)
def test_recusa_descricao_invalida(tmp_path, description, motivo):
    store = _session(tmp_path, {CID: _short()})

    with pytest.raises(DailySessionError, match=motivo):
        _run(store, description=description)
    assert store.load(SESSION)["candidates"][CID]["description"] == "Descrição antiga."


def test_recusa_titulo_final_com_mais_de_100_caracteres(tmp_path):
    store = _session(tmp_path, {CID: _short()})
    hook = " ".join(["sobrevivemos"] * 7)  # 90 caracteres: passa no gancho, não no título final

    with pytest.raises(DailySessionError, match="limite é 100"):
        _run(store, title_hook=hook)
    assert store.load(SESSION)["candidates"][CID]["title"] == OLD_TITLE
