from datetime import date
from pathlib import Path

from src.application.services.daily_preflight import start_preflight

TODAY = date(2026, 12, 12)
GB = 1024**3


def _state(tmp_path: Path, **overrides) -> dict:
    package = tmp_path / "live-package.json"
    package.write_text("{}", encoding="utf-8")
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"jpg")
    state = {
        "session_id": "2026-12-12-1",
        "date": "2026-12-12",
        "ended_at": None,
        "live_package": str(package),
        "art": {"live": {"path": str(cover), "valid": True}},
    }
    state.update(overrides)
    return state


def _run(state: dict, tmp_path: Path, **overrides) -> dict:
    kwargs = {
        "today": TODAY,
        "storage": tmp_path,
        "which": lambda name: f"/usr/bin/{name}",
        "disk_free": lambda _path: 20 * GB,
        "reader_available": lambda: True,
    }
    kwargs.update(overrides)
    return start_preflight(state, **kwargs)


def _check(result: dict, nome: str) -> dict:
    found = [item for item in result["checks"] if item["nome"] == nome]
    assert len(found) == 1
    return found[0]


def _snapshot(root: Path) -> list[tuple[str, int]]:
    return sorted((str(p.relative_to(root)), p.stat().st_size) for p in root.rglob("*"))


def test_all_ok_gives_status_ok(tmp_path):
    result = _run(_state(tmp_path), tmp_path)
    assert result["status"] == "OK"
    assert [item["nome"] for item in result["checks"]] == [
        "sessao",
        "idade_da_sessao",
        "pacote_da_live",
        "capa",
        "espaco_em_disco",
        "leitor_de_cenas",
        "ia_de_texto",
    ]
    assert all(item["status"] == "OK" for item in result["checks"])


def test_sessao_ended_blocks(tmp_path):
    result = _run(_state(tmp_path, ended_at="2026-12-12T03:00:00+00:00"), tmp_path)
    check = _check(result, "sessao")
    assert check["status"] == "BLOQUEIO"
    assert "encerrada" in check["detalhe"]
    assert result["status"] == "BLOQUEADO"


def test_sessao_open_is_ok(tmp_path):
    assert _check(_run(_state(tmp_path), tmp_path), "sessao")["status"] == "OK"


def test_idade_same_or_previous_day_is_ok(tmp_path):
    assert (
        _check(_run(_state(tmp_path, date="2026-12-11"), tmp_path), "idade_da_sessao")["status"]
        == "OK"
    )


def test_idade_old_session_blocks_with_days(tmp_path):
    result = _run(_state(tmp_path, date="2026-12-09"), tmp_path)
    check = _check(result, "idade_da_sessao")
    assert check["status"] == "BLOQUEIO"
    assert "3 dias atrás" in check["detalhe"]
    assert "--session-id" in check["detalhe"]
    assert result["status"] == "BLOQUEADO"


def test_idade_invalid_date_blocks(tmp_path):
    check = _check(_run(_state(tmp_path, date="ontem"), tmp_path), "idade_da_sessao")
    assert check["status"] == "BLOQUEIO"


def test_pacote_missing_key_blocks(tmp_path):
    state = _state(tmp_path)
    state.pop("live_package")
    check = _check(_run(state, tmp_path), "pacote_da_live")
    assert check["status"] == "BLOQUEIO"


def test_pacote_missing_file_blocks(tmp_path):
    state = _state(tmp_path, live_package=str(tmp_path / "nao-existe.json"))
    check = _check(_run(state, tmp_path), "pacote_da_live")
    assert check["status"] == "BLOQUEIO"


def test_pacote_present_is_ok(tmp_path):
    assert _check(_run(_state(tmp_path), tmp_path), "pacote_da_live")["status"] == "OK"


def test_capa_missing_blocks(tmp_path):
    state = _state(tmp_path, art={})
    assert _check(_run(state, tmp_path), "capa")["status"] == "BLOQUEIO"


def test_capa_invalid_blocks(tmp_path):
    cover = str(tmp_path / "cover.jpg")
    state = _state(tmp_path, art={"live": {"path": cover, "valid": False}})
    assert _check(_run(state, tmp_path), "capa")["status"] == "BLOQUEIO"


def test_capa_missing_file_blocks(tmp_path):
    state = _state(tmp_path, art={"live": {"path": str(tmp_path / "sumiu.jpg"), "valid": True}})
    assert _check(_run(state, tmp_path), "capa")["status"] == "BLOQUEIO"


def test_capa_present_is_ok(tmp_path):
    assert _check(_run(_state(tmp_path), tmp_path), "capa")["status"] == "OK"


def test_disco_below_6_gb_blocks(tmp_path):
    check = _check(_run(_state(tmp_path), tmp_path, disk_free=lambda _p: 5 * GB), "espaco_em_disco")
    assert check["status"] == "BLOQUEIO"


def test_disco_between_6_and_15_gb_warns(tmp_path):
    check = _check(
        _run(_state(tmp_path), tmp_path, disk_free=lambda _p: 10 * GB), "espaco_em_disco"
    )
    assert check["status"] == "AVISO"
    assert "4 GB" in check["detalhe"]


def test_disco_above_15_gb_is_ok_with_value(tmp_path):
    check = _check(
        _run(_state(tmp_path), tmp_path, disk_free=lambda _p: 20 * GB), "espaco_em_disco"
    )
    assert check["status"] == "OK"
    assert "20.0 GB" in check["detalhe"]


def test_leitor_missing_warns(tmp_path):
    result = _run(_state(tmp_path), tmp_path, reader_available=lambda: False)
    check = _check(result, "leitor_de_cenas")
    assert check["status"] == "AVISO"
    assert "saude-do-sistema" in check["detalhe"]
    assert result["status"] == "AVISOS"


def test_leitor_present_is_ok(tmp_path):
    assert _check(_run(_state(tmp_path), tmp_path), "leitor_de_cenas")["status"] == "OK"


def test_ia_de_texto_missing_warns(tmp_path):
    result = _run(_state(tmp_path), tmp_path, which=lambda _name: None)
    check = _check(result, "ia_de_texto")
    assert check["status"] == "AVISO"
    assert "banco de frases" in check["detalhe"]
    assert result["status"] == "AVISOS"


def test_ia_de_texto_codex_alone_is_ok(tmp_path):
    which = lambda name: "/usr/bin/codex" if name == "codex" else None  # noqa: E731
    assert _check(_run(_state(tmp_path), tmp_path, which=which), "ia_de_texto")["status"] == "OK"


def test_blocking_wins_over_warnings(tmp_path):
    result = _run(
        _state(tmp_path, ended_at="2026-12-12T03:00:00+00:00"),
        tmp_path,
        reader_available=lambda: False,
    )
    assert result["status"] == "BLOQUEADO"


def test_warnings_without_blocks_give_avisos(tmp_path):
    result = _run(_state(tmp_path), tmp_path, disk_free=lambda _p: 10 * GB)
    assert result["status"] == "AVISOS"


def test_function_writes_nothing(tmp_path):
    state = _state(tmp_path)
    old_state = _state(tmp_path, date="2026-01-01")
    before = _snapshot(tmp_path)
    _run(state, tmp_path, disk_free=lambda _p: 10 * GB, reader_available=lambda: False)
    _run(old_state, tmp_path, which=lambda _n: None)
    assert _snapshot(tmp_path) == before
