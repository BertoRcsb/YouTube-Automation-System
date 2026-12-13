"""Dados de saúde do sistema para a tarefa diária do Hermes (spec 018, Lote 6).

Roda `diagnosticar ia` (só leitura: uma frase curta por provider de texto, sem gerar imagem) e
junta, em texto curto, o que o agente precisa para achar problemas:
- o resultado do diagnóstico das IAs;
- os passos com problema no último relatório diário;
- os avisos da última `preparar a live` (provider da capa, motivo da cópia).

Nunca imprime chaves nem tokens. Não escreve nada no YouTube.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / "storage"
SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{6,}|AIza[A-Za-z0-9_-]{10,}|Bearer\s+\S+|[A-Za-z0-9_-]{32,})")


def _mask(text: str) -> str:
    return SECRET.sub("…", text)


def diagnose() -> None:
    print("## Diagnóstico das IAs (`diagnosticar ia`)")
    result = subprocess.run(
        [str(ROOT / ".venv" / "bin" / "python"), "-m", "src.interfaces.cli.main", "daily", "diagnosticar ia"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    out = result.stdout
    start, end = out.find("{"), out.rfind("}")
    if start == -1 or end == -1:
        print(f"(sem JSON; código {result.returncode})")
        print(_mask(result.stderr[-600:]))
        return
    try:
        data = json.loads(out[start : end + 1])
    except ValueError:
        print(_mask(out[-800:]))
        return
    print(f"status: {data.get('status')} · {data.get('resumo')}")
    for row in data.get("texto", []):
        print(f"- texto {row.get('provider')}: {row.get('status')} ({row.get('segundos')}s) {_mask(str(row.get('motivo') or ''))}")
    for row in data.get("imagem", []):
        print(f"- imagem {row.get('provider')}: {row.get('status')}")


def daily_report() -> None:
    print("\n## Último relatório diário (passos com problema)")
    folder = STORAGE / "improvement" / "reports"
    files = sorted(folder.glob("20??-??-??.md")) if folder.is_dir() else []
    if not files:
        print("(nenhum relatório)")
        return
    text = files[-1].read_text(encoding="utf-8")
    print(f"arquivo: {files[-1].name}")
    sections = re.split(r"^## ", text, flags=re.M)[1:]
    bad = 0
    for section in sections:
        name, _, body = section.partition("\n")
        if re.search(r'"status":\s*"(FALHOU|ERRO|API_DESATIVADA|SEM_CREDITO[^"]*|PARCIAL)"', body):
            bad += 1
            print(f"- passo {name.strip()}: {_mask(body.strip()[:500])}")
    if not bad:
        print("(nenhum passo com FALHOU, ERRO, API_DESATIVADA, SEM_CREDITO ou PARCIAL)")


def last_live() -> None:
    print("\n## Última `preparar a live`")
    folder = STORAGE / "live_sessions"
    sessions = sorted(p for p in folder.glob("20??-??-??-*") if (p / "daily.json").exists()) if folder.is_dir() else []
    if not sessions:
        print("(nenhuma sessão)")
        return
    path = sessions[-1] / "daily.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("(daily.json ilegível)")
        return
    print(f"sessão: {sessions[-1].name}")
    art = (data.get("art") or {}).get("live") or {}
    print(f"capa: valid={art.get('valid')} issues={art.get('issues')} warnings={art.get('warnings')}")
    prompt = sessions[-1] / "thumbnail-prompt.md"
    if prompt.exists():
        for line in prompt.read_text(encoding="utf-8").splitlines()[:6]:
            if line.startswith(("Fonte da copy", "Provider", "Estilo")):
                print(f"- {_mask(line[:300])}")
    ctx = data.get("context") or {}
    print(f"contexto: titulo={ctx.get('title') or ctx.get('title_override')!r} cenario={ctx.get('scenario') or ctx.get('cenario')!r}")


def main() -> int:
    print(f"# Saúde do sistema em {date.today().isoformat()} (canal Berto RCSB Plays)\n")
    diagnose()
    daily_report()
    last_live()
    return 0


if __name__ == "__main__":
    sys.exit(main())
