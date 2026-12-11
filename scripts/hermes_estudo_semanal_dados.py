"""Dados da semana para a tarefa semanal do Hermes (spec 018). Só leitura, sem rede.

Imprime, em texto curto, o que o agente precisa para consolidar o aprendizado:
relatórios diários dos últimos 7 dias, experimentos (abertos e fechados), padrões
aprendidos e o último estudo de mercado. O agente lê esta saída antes de pensar.
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / "storage"
LIMIT = 2500  # caracteres por bloco, para a saída caber no prompt


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def reports(today: date) -> None:
    print("## Relatórios diários (últimos 7 dias)")
    found = False
    for offset in range(7):
        day = today - timedelta(days=offset)
        text = _read(STORAGE / "improvement" / "reports" / f"{day.isoformat()}.md")
        if text:
            found = True
            print(f"\n### {day.isoformat()}\n{text[:LIMIT]}")
    if not found:
        print("(nenhum relatório na semana)")


def experiments() -> None:
    print("\n## Experimentos (ledger seo_packaging)")
    data = _json(STORAGE / "learning" / "seo_packaging.json") or {}
    rows = []
    for key, entry in data.items():
        if ":experiment:" not in str(key):
            continue
        for obs in (entry or {}).get("observations") or []:
            dims = obs.get("dimensions") or {}
            rows.append(
                {
                    "key": key,
                    "kind": dims.get("kind"),
                    "status": dims.get("status"),
                    "verdict": dims.get("verdict"),
                    "applied_at": dims.get("applied_at"),
                    "pattern_id": dims.get("pattern_id"),
                    "baseline_views": (dims.get("baseline") or {}).get("views"),
                    "after_views": (dims.get("after") or {}).get("views"),
                }
            )
    if not rows:
        print("(nenhum experimento ainda)")
    for row in rows[-30:]:
        print(json.dumps(row, ensure_ascii=False))


def patterns() -> None:
    print("\n## Padrões aprendidos (config/knowledge/learned_patterns.yaml)")
    text = _read(ROOT / "config" / "knowledge" / "learned_patterns.yaml")
    body = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    print(body.strip()[:LIMIT] or "(vazio)")


def market() -> None:
    print("\n## Último estudo de mercado")
    folder = STORAGE / "market"
    files = sorted(folder.glob("20??-??-??*.json")) if folder.is_dir() else []
    files = [f for f in files if not f.name.startswith(("study-", "discovery", "analysis"))]
    if not files:
        print("(nenhum)")
        return
    for path in files[-2:]:
        data = _json(path) or {}
        resumo = {
            k: data.get(k)
            for k in ("data", "game", "status", "n_referencias", "n_outliers", "mediana_vph", "candidatos")
        }
        print(f"- {path.name}: {json.dumps(resumo, ensure_ascii=False)}")
    estudo = ROOT / "specs" / "018-estudo-o-que-funciona" / "estudo.md"
    if estudo.exists():
        print(f"\nEstudo completo de referência: {estudo} (leia as seções 1 a 5 se precisar).")


def main() -> int:
    today = date.today()
    print(f"# Dados da semana até {today.isoformat()} (canal Berto RCSB Plays)\n")
    reports(today)
    experiments()
    patterns()
    market()
    return 0


if __name__ == "__main__":
    sys.exit(main())
