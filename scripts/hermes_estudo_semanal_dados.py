"""Dados da semana para a tarefa semanal do Hermes (spec 018). Só leitura, sem rede.

Imprime, em texto curto, o que o agente precisa para consolidar o aprendizado:
relatórios diários dos últimos 7 dias, experimentos (abertos e fechados), padrões
aprendidos e o último estudo de mercado. O agente lê esta saída antes de pensar.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.application.services.learning.experiment_loop import after_window_days  # noqa: E402

STORAGE = ROOT / "storage"
LIMIT = 2500  # caracteres por bloco, para a saída caber no prompt
ESTILO_AVISO = "estilo derivado de estudo (hipótese), não provado"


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
    rows = _experiment_rows()
    if not rows:
        print("(nenhum experimento ainda)")
    for row in rows[-30:]:
        print(
            json.dumps(
                {
                    "key": row["key"],
                    "pattern_id": row["pattern_id"],
                    "status": "CLOSED" if row["closed"] else "OPEN",
                    "verdict": row["verdict"],
                    "applied_at": row["applied_at"],
                    "baseline_views": row["baseline_views"],
                    "after_views": row["after_views"],
                },
                ensure_ascii=False,
            )
        )


def _experiment_rows() -> list[dict]:
    """Um item por experimento: abertura (dimensões da troca) e, se houver, o fechamento."""
    data = _json(STORAGE / "learning" / "seo_packaging.json") or {}
    rows: list[dict] = []
    for key, entry in data.items():
        if ":experiment:" not in str(key):
            continue
        observations = (entry or {}).get("observations") or []
        opening = next((o for o in observations if o.get("source") == "experiment"), None)
        if opening is None:
            continue
        closing = next((o for o in observations if o.get("source") == "experiment_result"), None)
        dims = opening.get("dimensions") or {}
        result = (closing or {}).get("dimensions") or {}
        rows.append(
            {
                "key": key,
                "pattern_id": dims.get("pattern_id") or "(sem padrão)",
                "window_days": dims.get("window_days"),
                "applied_at": dims.get("applied_at"),
                "closed": closing is not None,
                "closed_at": result.get("closed_at"),
                "verdict": result.get("verdict"),
                "baseline_views": (dims.get("baseline") or {}).get("views"),
                "after_views": (result.get("after") or {}).get("views"),
            }
        )
    return rows


def _forecast(row: dict) -> str | None:
    """Data prevista do veredito: aplicação + janela do depois (14 dias para cover:estudo_018)."""
    try:
        applied = datetime.fromisoformat(row["applied_at"])
        days = after_window_days(int(row["window_days"] or 7), row["pattern_id"])
    except (TypeError, ValueError):
        return None
    return (applied + timedelta(days=days)).date().isoformat()


def estilos() -> None:
    print("\n## Estilos (soma por padrão)")
    print(ESTILO_AVISO)
    rows = _experiment_rows()
    if not rows:
        print("(nenhum experimento ainda)")
        return
    by_pattern: dict[str, list[dict]] = {}
    for row in rows:
        by_pattern.setdefault(row["pattern_id"], []).append(row)
    for pattern_id, items in sorted(by_pattern.items()):
        open_items = [i for i in items if not i["closed"]]
        closed_items = [i for i in items if i["closed"]]
        base = sum(float(i["baseline_views"] or 0) for i in items)
        after = sum(float(i["after_views"] or 0) for i in closed_items)
        forecasts = sorted({f for f in (_forecast(i) for i in open_items) if f})
        if not open_items:
            previsto = "nenhum aberto"
        elif forecasts:
            previsto = forecasts[0] if len(forecasts) == 1 else f"{forecasts[0]} a {forecasts[-1]}"
        else:
            previsto = "sem data"
        print(
            f"- {pattern_id}: abertos {len(open_items)}, fechados {len(closed_items)}; "
            f"views da base {base:g}; views do depois (fechados, base de 7 dias) {after:g}; "
            f"veredito previsto {previsto}"
        )


def vidiq() -> None:
    print("\n## vidIQ (último estudo pago, storage/market/vidiq-*.json)")
    folder = STORAGE / "market"
    files = sorted(folder.glob("vidiq-20??-??-??.json")) if folder.is_dir() else []
    if not files:
        print("(nenhum estudo do vidIQ ainda; os créditos renovam em 13/12 às 20:28)")
        return
    data = _json(files[-1]) or {}
    print(
        f"arquivo: {files[-1].name} · status {data.get('status')} · créditos gastos "
        f"{data.get('creditos_gastos')} · saldo {data.get('saldo_antes')} → {data.get('saldo_depois')} "
        f"· não feitas {data.get('nao_feitas')}"
    )
    if data.get("motivo_parada"):
        print(f"parou por: {str(data['motivo_parada'])[:160]}")
    for call in (data.get("chamadas") or [])[:24]:
        print(f"- {call.get('ferramenta')} [{call.get('status')}]")
        for item in (call.get("destaques") or [])[:3]:
            print(f"    {str(item)[:150]}")


def textos_dos_shorts() -> None:
    print("\n## Textos dos últimos 14 Shorts (skill texto-natural)")
    rows = _json(STORAGE / "channel_inventory" / "videos.json") or []
    shorts = sorted(
        (r for r in rows if isinstance(r, dict) and r.get("format") == "short"),
        key=lambda r: str(r.get("published_at") or ""),
        reverse=True,
    )[:14]
    if not shorts:
        print("(nenhum Short no inventário)")
        return
    from src.application.services.natural_text import check_natural

    recent: list[str] = []
    for row in shorts:
        title = str(row.get("title") or "")
        body = title.split("#")[0].strip()
        problems = check_natural(body, "titulo_short", recent=tuple(recent))
        recent.append(body)
        mark = "PARECE RÓTULO/REPETIDO: " + "; ".join(problems) if problems else "natural"
        print(f"- {str(row.get('published_at'))[:10]} · {row.get('views_total')} views · {body[:90]} → {mark}")


def intocaveis() -> None:
    print("\n## Vídeos intocáveis (storage/channel_inventory/hold.json)")
    data = _json(STORAGE / "channel_inventory" / "hold.json") or {}
    video_ids = data.get("video_ids") or []
    motivos = data.get("motivos") or {}
    if not video_ids:
        print("(nenhum)")
        return
    for video_id in video_ids:
        print(f"- {video_id}: {motivos.get(video_id, '(sem motivo registrado)')}")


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
    estilos()
    patterns()
    market()
    vidiq()
    textos_dos_shorts()
    intocaveis()
    return 0


if __name__ == "__main__":
    sys.exit(main())
