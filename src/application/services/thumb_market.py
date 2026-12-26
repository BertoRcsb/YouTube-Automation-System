"""Capas que funcionam: perfil visual de miniaturas e comparação outliers × demais.

Tudo aqui são PROXIES mensuráveis, não juízo estético:
- brilho, contraste, saturação e cores quentes são medidas diretas da imagem;
- "peso de texto" é a densidade de bordas fortes no terço superior/inferior
  (proxy de letreiro grande; não é OCR);
- "assimetria" é a diferença entre a massa de bordas da direita e da esquerda
  (proxy de onde fica o personagem; positivo = mais massa à direita).

A análise por visão (`judge`) é opcional, roda só nos outliers, é guardada crua
em "juiz" e não entra nas contas. Nenhuma chamada de rede é feita aqui: o
download chega por injeção (`fetch`).
"""

from __future__ import annotations

import contextlib
import io
import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from src.application.services.learning.ledger_store import write_json_atomic

_SIZE = (320, 180)
_EDGE_THRESHOLD = 60.0
_MAX_SAMPLE = 20
_MIN_OUTLIERS = 5
_MAX_HINT_SENTENCES = 4
_PROFILE_KEYS = (
    "brilho",
    "contraste",
    "saturacao",
    "quentes",
    "peso_texto_topo",
    "peso_texto_base",
    "assimetria_direita_esquerda",
)
_HINT_PREFIX = "Capas que mais crescem no nicho "


def visual_profile(image_bytes: bytes) -> dict:
    """Mede uma miniatura redimensionada para 320x180. Tudo é proxy, ver o módulo."""
    with Image.open(io.BytesIO(image_bytes)) as src:
        small = src.convert("RGB").resize(_SIZE, Image.Resampling.LANCZOS)

    gray = np.asarray(small.convert("L"), dtype=np.float32)
    brilho = float(gray.mean())
    contraste = float(gray.std())

    hsv = np.asarray(small.convert("HSV"), dtype=np.float32)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    saturacao = float(sat.mean())
    # Escala 0-255: 0-60 graus e 320-360 graus cobrem vermelho, laranja e amarelo.
    warm = ((hue <= 43) | (hue >= 230)) & (sat >= 120) & (val >= 80)
    quentes = float(warm.mean() * 100)

    quant = small.quantize(colors=3, method=Image.Quantize.MEDIANCUT)
    palette = quant.getpalette() or []
    cores: list[str] = []
    for _count, index in sorted(quant.getcolors() or [], reverse=True)[:3]:
        if not isinstance(index, int) or not 0 <= index * 3 <= len(palette) - 3:
            raise ValueError("Invalid quantized palette index")
        r, g, b = palette[index * 3 : index * 3 + 3]
        cores.append(f"#{r:02x}{g:02x}{b:02x}")

    gx = np.zeros_like(gray)
    gy = np.zeros_like(gray)
    gx[:, 1:-1] = (gray[:, 2:] - gray[:, :-2]) / 2
    gy[1:-1, :] = (gray[2:, :] - gray[:-2, :]) / 2
    strong = np.hypot(gx, gy) >= _EDGE_THRESHOLD
    height, width = strong.shape
    peso_topo = float(strong[: height // 3].mean())
    peso_base = float(strong[2 * height // 3 :].mean())
    left = float(strong[:, : width // 2].sum())
    right = float(strong[:, width // 2 :].sum())
    total = left + right
    assimetria = (right - left) / total if total else 0.0

    return {
        "brilho": round(brilho, 3),
        "contraste": round(contraste, 3),
        "saturacao": round(saturacao, 3),
        "quentes": round(quentes, 3),
        "cores_dominantes": cores,
        "peso_texto_topo": round(peso_topo, 4),
        "peso_texto_base": round(peso_base, 4),
        "assimetria_direita_esquerda": round(assimetria, 4),
    }


def _plain(value: Any) -> Any:
    """Devolve só o que serializa em JSON; o resto vira None."""
    try:
        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return None


def _sample_profiles(
    items: list[dict],
    fetch: Callable[[str], bytes | None],
    judge: Callable[[bytes], dict] | None,
) -> tuple[list[dict], list[dict], int]:
    """Até _MAX_SAMPLE itens. Falha de download ou de leitura vira sem_imagem."""
    perfis: list[dict] = []
    registros: list[dict] = []
    sem_imagem = 0
    for item in items[:_MAX_SAMPLE]:
        registro: dict[str, Any] = {
            "titulo": str(item.get("titulo", ""))[:200],
            "canal": str(item.get("canal", ""))[:120],
        }
        url = item.get("url")
        data: bytes | None = None
        if isinstance(url, str) and url:
            try:
                data = fetch(url)
            except Exception:  # ValueError de host oficial, rede, timeout: nunca derruba
                data = None
        perfil: dict | None = None
        if data:
            try:
                perfil = visual_profile(data)
            except Exception:  # bytes que não são imagem
                perfil = None
        if perfil is None or data is None:
            sem_imagem += 1
            registro["status"] = "sem_imagem"
        else:
            registro["status"] = "ok"
            registro["perfil"] = perfil
            perfis.append(perfil)
            if judge is not None:
                with contextlib.suppress(Exception):  # erro do juiz é ignorado
                    registro["juiz"] = _plain(judge(data))
        registros.append(registro)
    return perfis, registros, sem_imagem


def _media(perfis: list[dict]) -> dict:
    if not perfis:
        return {}
    return {chave: round(float(np.mean([p[chave] for p in perfis])), 3) for chave in _PROFILE_KEYS}


def _diferencas(med_out: dict, med_oth: dict) -> dict:
    dif: dict[str, dict] = {}
    for chave in _PROFILE_KEYS:
        if chave not in med_out or chave not in med_oth:
            continue
        a, b = med_out[chave], med_oth[chave]
        relativa = round((a - b) / b, 4) if b else None
        dif[chave] = {"absoluta": round(a - b, 3), "relativa": relativa}
    return dif


def study_thumbnails(
    storage: Path,
    *,
    outliers: list[dict],
    others: list[dict],
    fetch: Callable[[str], bytes | None],
    today: date,
    judge: Callable[[bytes], dict] | None = None,
) -> dict:
    """Compara capas dos outliers e dos demais e grava storage/market/thumbs-<data>.json.

    Usa no máximo _MAX_SAMPLE itens de cada grupo (os primeiros da lista).
    O juiz roda só nos outliers. Com menos de _MIN_OUTLIERS com imagem, o status é
    AMOSTRA_PEQUENA e não há diferenças.
    """
    perfis_out, reg_out, sem_out = _sample_profiles(outliers, fetch, judge)
    perfis_oth, reg_oth, sem_oth = _sample_profiles(others, fetch, None)

    med_out = _media(perfis_out)
    med_oth = _media(perfis_oth)
    if len(perfis_out) < _MIN_OUTLIERS:
        status = "AMOSTRA_PEQUENA"
        diferencas = None
    elif not perfis_oth:
        status = "SEM_COMPARACAO"
        diferencas = None
    else:
        status = "OK"
        diferencas = _diferencas(med_out, med_oth)

    arquivo = storage / "market" / f"thumbs-{today.isoformat()}.json"
    data = {
        "data": today.isoformat(),
        "status": status,
        "limite_amostra": _MAX_SAMPLE,
        "n": {"outliers": len(perfis_out), "outros": len(perfis_oth)},
        "sem_imagem": {"outliers": sem_out, "outros": sem_oth},
        "medias": {"outliers": med_out, "outros": med_oth},
        "diferencas": diferencas,
        "itens": {"outliers": reg_out, "outros": reg_oth},
        "arquivo": str(arquivo),
    }
    write_json_atomic(arquivo, data)
    return data


def thumb_hints(storage: Path, *, days: int = 14) -> str:
    """De 1 a 4 frases curtas, só para diferenças grandes. Vazio se não houver dados.

    Usa os estudos com status OK cuja data cai nos `days` dias anteriores ao mais recente.
    """
    pasta = storage / "market"
    if not pasta.is_dir():
        return ""
    estudos: list[tuple[date, dict]] = []
    for arquivo in sorted(pasta.glob("thumbs-*.json")):
        try:
            data = json.loads(arquivo.read_text(encoding="utf-8"))
            d = date.fromisoformat(str(data.get("data", "")))
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(data, dict) and data.get("status") == "OK":
            estudos.append((d, data))
    if not estudos:
        return ""
    fim = max(d for d, _ in estudos)
    janela = [data for d, data in estudos if fim - timedelta(days=days) <= d <= fim]

    def media(chave: str, campo: str) -> float | None:
        valores = []
        for data in janela:
            dif = data.get("diferencas") or {}
            valor = (dif.get(chave) or {}).get(campo)
            if isinstance(valor, (int, float)):
                valores.append(float(valor))
        return float(np.mean(valores)) if valores else None

    frases: list[str] = []
    topo = media("peso_texto_topo", "relativa")
    if topo is not None and topo >= 0.25:
        frases.append(_HINT_PREFIX + "têm letreiro grande no topo.")
    contraste = media("contraste", "relativa")
    if contraste is not None and contraste >= 0.15:
        frases.append(_HINT_PREFIX + "têm mais contraste.")
    brilho = media("brilho", "relativa")
    if brilho is not None and brilho >= 0.15:
        frases.append(_HINT_PREFIX + "são mais claras.")
    elif brilho is not None and brilho <= -0.15:
        frases.append(_HINT_PREFIX + "são mais escuras.")
    quentes = media("quentes", "absoluta")
    if quentes is not None and quentes >= 10:
        frases.append(_HINT_PREFIX + "usam mais cores quentes.")
    elif quentes is not None and quentes <= -10:
        frases.append(_HINT_PREFIX + "usam menos cores quentes.")
    return " ".join(frases[:_MAX_HINT_SENTENCES])
