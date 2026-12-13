"""Tests for the Hermes weekly data script: estilos e vídeos intocáveis (spec 018, T23). Sem rede."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def script(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "hermes_estudo_semanal_dados", ROOT / "scripts" / "hermes_estudo_semanal_dados.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "STORAGE", tmp_path / "storage")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    return module


def _ledger(storage: Path, entries: dict) -> None:
    path = storage / "learning" / "seo_packaging.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries), encoding="utf-8")


def _experiment(pattern, applied_at, window_days, baseline_views, closed=None):
    observations = [
        {
            "source": "experiment",
            "dimensions": {
                "kind": "cover",
                "pattern_id": pattern,
                "applied_at": applied_at,
                "window_days": window_days,
                "baseline": {"views": baseline_views},
            },
        }
    ]
    if closed is not None:
        observations.append({"source": "experiment_result", "dimensions": closed})
    return {"observations": observations}


def test_estilos_sums_base_and_forecasts_14_days_for_estudo(script, tmp_path, capsys):
    storage = tmp_path / "storage"
    _ledger(
        storage,
        {
            "a:experiment:1": _experiment("cover:estudo_018", "2026-12-11T16:00:00-03:00", 7, 1.0),
            "b:experiment:1": _experiment("cover:estudo_018", "2026-12-11T16:01:00-03:00", 7, 3.0),
            "c:experiment:1": _experiment(
                "cover:spec014",
                "2026-12-01T10:00:00-03:00",
                7,
                100.0,
                closed={
                    "verdict": "promote",
                    "closed_at": "2026-12-08T10:00:00-03:00",
                    "after": {"views": 130.0},
                },
            ),
        },
    )

    script.estilos()
    out = capsys.readouterr().out

    assert "estilo derivado de estudo (hipótese), não provado" in out
    assert "- cover:estudo_018: abertos 2, fechados 0; views da base 4; " in out
    assert "veredito previsto 2026-12-25" in out
    assert "- cover:spec014: abertos 0, fechados 1; views da base 100; " in out
    assert "views do depois (fechados, base de 7 dias) 130; veredito previsto nenhum aberto" in out


def test_estilos_without_ledger_says_none(script, capsys):
    script.estilos()

    out = capsys.readouterr().out
    assert "(nenhum experimento ainda)" in out


def test_intocaveis_lists_each_video_with_motivo(script, tmp_path, capsys):
    hold = tmp_path / "storage" / "channel_inventory" / "hold.json"
    hold.parent.mkdir(parents=True)
    hold.write_text(
        json.dumps({"video_ids": ["vidX", "vidY"], "motivos": {"vidX": "teste no Studio"}}),
        encoding="utf-8",
    )

    script.intocaveis()
    out = capsys.readouterr().out

    assert "- vidX: teste no Studio" in out
    assert "- vidY: (sem motivo registrado)" in out


def test_intocaveis_without_file_says_none(script, capsys):
    script.intocaveis()

    assert "(nenhum)" in capsys.readouterr().out
