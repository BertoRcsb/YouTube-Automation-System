"""Hash-bound visual reference maps and deterministic thumbnail prompts."""

from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from statistics import fmean
from typing import Any

from PIL import Image, ImageFilter, ImageStat, UnidentifiedImageError

from src.application.services.channel_profile import load_channel_profile

_VARIANTS = (
    (
        "action",
        "AÇÃO / IMPACTO",
        "Mostre somente ação sustentada pelas evidências, com sujeito e objetivo legíveis.",
    ),
    (
        "tension",
        "TENSÃO / CURIOSIDADE",
        "Crie expectativa por enquadramento, distância e atmosfera sem inventar ameaça ou acontecimento.",
    ),
    (
        "objective",
        "OBJETIVO / DESFECHO",
        "Destaque o objetivo ou percurso confirmado sem prometer sucesso ainda não observado.",
    ),
)
_KINDS = {"live", "short", "video", "cuts", "gameplay"}
_APPROVED_MAPS = {
    "arma_reforger_anizay_incendio.png": {
        "title": "Anizay em chamas",
        "sha256": "f94e2b543df3e638a4d0de91f81f6c95bf88d79cba3f8627578138892965f880",
        "visual_map": "Composição horizontal cinematográfica em três planos; operadores em primeiro plano e interação de resgate; ruínas urbanas e cidade em camadas ao fundo; título branco condensado de alto contraste com personagem ultrapassando discretamente sua borda; atmosfera fria contraposta por incêndio distante alaranjado. Incêndio é apenas referência estética, nunca fato da partida.",
        "mobile_review": "Em 320×180, ANIZAY e AO VIVO têm leitura imediata. A assinatura fina no rodapé exige atenção.",
    },
    "arma_reforger_operador_tempestade_poeira.png": {
        "title": "Operador brasileiro na tempestade de poeira",
        "sha256": "c325b4fd3a946140fda89f35b6ff82c53971412c73a2bd47f400f14c0a388b09",
        "visual_map": "Operador destacado no lado direito, rosto e silhueta legíveis; tensão de tempestade de poeira; cenário frio com luz quente lateral; lettering branco condensado e desgastado à esquerda, alto contraste e hierarquia legível em tela pequena.",
        "mobile_review": "Em 320×180, ANIZAY domina a leitura e AO VIVO se distingue do terreno. A assinatura pequena é menos legível.",
    },
}


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None and str(value).strip() else "não informado"


def _mobile_text(image: Image.Image) -> dict[str, Any]:
    """Check which words survive at mobile size when local OCR is available."""
    executable = shutil.which("tesseract")
    if executable is None:
        return {"status": "OCR_UNAVAILABLE"}
    payload = io.BytesIO()
    image.save(payload, format="PNG")
    try:
        result = subprocess.run(
            [executable, "stdin", "stdout", "--psm", "11", "tsv"],
            input=payload.getvalue(),
            capture_output=True,
            check=True,
            timeout=8,
        )
        words = []
        for row in result.stdout.decode("utf-8", errors="replace").splitlines()[1:]:
            fields = row.split("\t", maxsplit=11)
            if len(fields) != 12 or fields[0] != "5" or not fields[11].strip():
                continue
            confidence = float(fields[10])
            if confidence >= 60:
                words.append({"word": fields[11], "confidence": round(confidence, 1)})
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"status": "OCR_FAILED"}
    return {"status": "OCR_CHECKED", "recognized_words": words}


def _image_metrics(image: Image.Image) -> dict[str, Any]:
    """Measure composition and visual clarity on a fitted mobile preview."""
    width, height = image.size
    mobile = image.convert("RGB")
    target = (320, 180) if width >= height else (180, 320)
    scale = min(target[0] / width, target[1] / height)
    mobile = mobile.resize(
        (max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.LANCZOS
    )
    palette_image = mobile.quantize(colors=5)
    colors = palette_image.getpalette() or []
    dominant = sorted(palette_image.getcolors() or [], reverse=True)[:3]
    dominant_rgb: list[list[int]] = []
    for _, index in dominant:
        if not isinstance(index, int) or not 0 <= index * 3 <= len(colors) - 3:
            raise ValueError("Invalid quantized palette index")
        dominant_rgb.append([colors[index * 3], colors[index * 3 + 1], colors[index * 3 + 2]])
    gray = mobile.convert("L")
    luminance = gray.histogram()

    def percentile(fraction: float) -> int:
        target = sum(luminance) * fraction
        total = 0
        for level, count in enumerate(luminance):
            total += count
            if total >= target:
                return level
        return 255

    low, high = percentile(0.1), percentile(0.9)
    # Ignore the frame outline introduced by the edge filter.
    edges = gray.filter(ImageFilter.FIND_EDGES)
    mobile_width, mobile_height = mobile.size
    layout = {}
    for row, y in enumerate(("top", "middle", "bottom")):
        for col, x in enumerate(("left", "center", "right")):
            box = (
                max(1, col * mobile_width // 3),
                max(1, row * mobile_height // 3),
                min(mobile_width - 1, (col + 1) * mobile_width // 3),
                min(mobile_height - 1, (row + 1) * mobile_height // 3),
            )
            if box[0] < box[2] and box[1] < box[3]:
                layout[f"{y}_{x}"] = round(ImageStat.Stat(edges.crop(box)).mean[0], 2)
    prominent_column = None
    if layout and max(layout.values()) > 0:
        # Edge concentration describes visual detail, independent of scene semantics.
        columns = {
            x: fmean(value for key, value in layout.items() if key.endswith(x))
            for x in ("left", "center", "right")
            if any(key.endswith(x) for key in layout)
        }
        prominent_column = max(columns, key=columns.__getitem__)
    return {
        "aspect_ratio": round(width / height, 4),
        "dominant_palette_rgb": dominant_rgb,
        "luminance_p10": low,
        "luminance_p90": high,
        "luminance_contrast_span": high - low,
        "composition": {
            "edge_strength_by_region": layout,
            "strongest_detail_column": prominent_column,
        },
        "mobile_legibility": {
            "target_dimensions": list(target),
            "measured_dimensions": list(mobile.size),
            "text": _mobile_text(mobile),
        },
    }


def map_visual_bytes(payload: bytes) -> dict[str, Any]:
    """Measure exact bytes from an owner reference or an official thumbnail."""
    with Image.open(io.BytesIO(payload)) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError("visual image exceeds pixel limit")
        image.verify()
    with Image.open(io.BytesIO(payload)) as image:
        return {
            "sha256": hashlib.sha256(payload).hexdigest(),
            "bytes": len(payload),
            "width": image.width,
            "height": image.height,
            "mode": image.mode,
            "format": image.format,
            "measured_visuals": _image_metrics(image),
        }


def analyze_visual_references(reference_paths: Sequence[Path]) -> dict:
    """Inspect every supplied image and return byte hashes plus approved visual maps."""
    results = []
    approved_by_hash = {item["sha256"]: item for item in _APPROVED_MAPS.values()}
    measured_by_hash: dict[str, dict[str, Any]] = {}
    for raw_path in reference_paths:
        path = Path(raw_path)
        item: dict[str, Any] = {"path": str(path), "exists": path.is_file()}
        if not path.is_file():
            item["error"] = "file_missing"
            item["visual_map"] = "Arquivo indisponível; nenhum conteúdo visual inferido."
            results.append(item)
            continue
        try:
            payload = path.read_bytes()
            digest = hashlib.sha256(payload).hexdigest()
            item.update({"sha256": digest, "bytes": len(payload)})
            if digest not in measured_by_hash:
                measured_by_hash[digest] = map_visual_bytes(payload)
            item.update(measured_by_hash[digest])
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError, ValueError):
            item["error"] = "image_unreadable"
        measured_digest = item.get("sha256")
        approved = (
            approved_by_hash.get(measured_digest) if isinstance(measured_digest, str) else None
        ) or _APPROVED_MAPS.get(path.name)
        if approved:
            item["approved"] = item.get("sha256") == approved["sha256"]
            item["title"] = approved["title"]
            item["visual_map"] = (
                approved["visual_map"]
                if item["approved"]
                else "Hash divergente; não aplicar o mapa aprovado."
            )
            if item["approved"]:
                item["mobile_review"] = approved["mobile_review"]
        else:
            item["approved"] = False
            item["visual_map"] = (
                "Composição medida pela distribuição de detalhe. A análise de contraste, cor e leitura móvel está no mapa técnico."
            )
        results.append(item)
    return {"schema_version": 2, "references": results}


def build_daily_prompts(
    context: dict,
    reference_paths: Sequence[Path],
    *,
    kind: str = "live",
    evidence: str = "",
    reference_map: dict | None = None,
    visual_comparison: dict | None = None,
) -> dict:
    """Return three standalone prompts without invoking an image generator."""
    if kind not in _KINDS:
        raise ValueError("kind must be live, short, video, cuts, or gameplay")
    if reference_map is None:
        reference_map = analyze_visual_references(reference_paths)
    details = "\n".join(
        f"- {key.title()}: {_clean(context.get(key))}"
        for key in ("game", "platform", "map", "server", "reset", "hook")
    )
    game = _clean(context.get("game"))
    platform = _clean(context.get("platform"))
    is_short = kind == "short"
    ratio = "9:16 vertical" if is_short else "16:9 horizontal"
    composition = (
        "Recomponha em 9:16, sujeito no eixo central, preserve áreas seguras da interface. Reserve aproximadamente os 14% superiores e 22% inferiores para interface, reduza o texto e mantenha rosto/ação legíveis em tela pequena. Mantenha também a assinatura exata na área segura inferior."
        if is_short
        else "Use 16:9, hierarquia simples, sujeito separado do cenário, margens seguras e valide leitura em 320×180."
    )
    refs = []
    for item in reference_map["references"]:
        measured = item.get("measured_visuals")
        metrics = ""
        if measured:
            detail = measured["composition"]["strongest_detail_column"]
            metrics = (
                f" | maior concentração de detalhe: {_clean(detail)}"
                f" | contraste P90–P10: {measured['luminance_contrast_span']}/255"
                f" | paleta RGB: {measured['dominant_palette_rgb']}"
            )
        if item.get("mobile_review"):
            metrics += f" | {item['mobile_review']}"
        refs.append(
            f"- {item['path']} | sha256={item.get('sha256', 'indisponível')} | mapa visual: {item['visual_map']}{metrics}"
        )
    reference_text = "\n".join(refs) or "- Sem imagem de referência anexada."
    comparison_text = (
        f"Comparação visual da amostra pública ({visual_comparison['sample_count']}): "
        f"({visual_comparison['scope']}); contraste mediano P90–P10 de "
        f"{visual_comparison['median_luminance_contrast_span']}/255 e concentração de detalhe "
        f"por coluna {visual_comparison['detail_column_counts']}. Cor dominante mediana RGB: "
        f"{visual_comparison['median_dominant_color_rgb']}. Leitura móvel medida por OCR em "
        f"{visual_comparison['mobile_text_checked_count']} capas. Use como comparação "
        "de hierarquia e contraste, preservando a composição, a paleta e a identidade do formato.\n"
        if visual_comparison and visual_comparison.get("sample_count")
        else ""
    )
    if "arma reforger" in game.casefold():
        approved_hashes = {
            item["sha256"] for item in reference_map["references"] if item.get("approved")
        }
        if approved_hashes == {item["sha256"] for item in _APPROVED_MAPS.values()}:
            derivation = (
                "Combine a linguagem visual das duas referências aprovadas em conjunto: use a tensão, o operador à direita, "
                "a poeira e a luz lateral da tempestade; combine com profundidade urbana, cooperação e título branco "
                "condensado de Anizay. Varie cenário, gesto, clima, enquadramento e cor dominante sem copiar a cena literalmente."
            )
        else:
            derivation = "A combinação das duas referências depende de ambas as imagens aprovadas."
        logos = f"Compor depois da geração usando arquivos oficiais {platform} e ARMA REFORGER, sem redesenho nem deformação."
        game_direction = "Operador com patch do Brasil à direita, rosto e silhueta reconhecíveis; cenário com terreno e construções em camadas; fogo alaranjado distante opcional, apenas estético."
        logo_position = f"logos oficiais {platform} e Arma Reforger juntas no alto à esquerda"
    else:
        derivation = "Use referências apenas para tratamento cinematográfico, contraste e hierarquia; adapte a cena ao jogo confirmado."
        logos = (
            f"Compor depois da geração usando logos oficiais de {platform} e do jogo confirmado."
        )
        if any(
            token in game.casefold()
            for token in ("gran turismo", "forza", "assetto corsa", "automobil")
        ):
            game_direction = "Mostre carro identificável, pista e contexto de corrida coerentes com o jogo; não use soldados, armas, combate."
        else:
            game_direction = "Mostre elementos reconhecíveis do jogo confirmado, sem importar personagens ou ações de outro gênero."
        logo_position = f"logos oficiais de {platform} e do jogo juntos no alto à esquerda"
    if kind == "live":
        format_name = "thumbnail da live"
        live_label = "Reservar AO VIVO para composição posterior."
    elif is_short:
        format_name = "thumbnail vertical de Short"
        live_label = "Não incluir AO VIVO."
    elif kind == "cuts":
        format_name = "thumbnail de corte"
        live_label = "Não incluir AO VIVO."
    elif kind == "gameplay":
        format_name = "thumbnail de gameplay"
        live_label = "Não incluir AO VIVO."
    else:
        format_name = "thumbnail de vídeo"
        live_label = "Não incluir AO VIVO."
    signature = load_channel_profile().signature_upper
    prompts = []
    for variant, label, direction in _VARIANTS:
        prompts.append(
            {
                "variant": variant,
                "label": label,
                "prompt": (
                    f"Crie somente a arte principal para {format_name}, em {ratio}, fotorrealista e cinematográfica.\n"
                    "PROMPT EM PORTUGUÊS DO BRASIL.\n"
                    f"Contexto confirmado:\n{details}\nEvidências factuais: {_clean(evidence)}\n"
                    f"Variação {label}: {direction}\nDerivação das referências: {derivation}\n"
                    f"Direção específica do jogo: {game_direction}\n"
                    f"Referências e mapas visuais hash-bound:\n{reference_text}\n"
                    f"{comparison_text}"
                    f"Composição: {composition} Posicione {logo_position}; preserve margem e contraste com o fundo.\nIdentidade: assinatura final exata ‘{signature}’, aplicada depois; {logos} "
                    f"{live_label} Gere arte limpa, sem letras, logos, HUD ou marca-d'água. Não invente mortes, vitórias, "
                    "progresso, mapa, combate, incêndio ou resultado. Aplique textos e logos oficiais apenas na composição final."
                ),
            }
        )
    return {
        "kind": kind,
        "prompt_families": ["live", "short", "cuts", "gameplay"],
        "signature": signature,
        "references": reference_map,
        "visual_comparison": visual_comparison,
        "prompts": prompts,
    }


def validate_daily_art(path: Path, *, kind: str, context: dict) -> dict:
    """Validate image geometry and caller-provided hash-bound visual attestation."""
    if kind not in _KINDS:
        raise ValueError("kind must be live, short, video, cuts, or gameplay")
    path = Path(path)
    tech_issues: list[str] = []
    attestation_issues: list[str] = []
    digest = ""
    width = height = 0
    image_format = ""
    if not path.is_file():
        tech_issues.append("art_file_missing")
    else:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        try:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                width, height, image_format = (
                    image.width,
                    image.height,
                    str(image.format or "").upper(),
                )
            min_width, min_height = (720, 1280) if kind == "short" else (1280, 720)
            if width < min_width or height < min_height:
                tech_issues.append(f"resolution_below_minimum_{min_width}x{min_height}")
            expected = 9 / 16 if kind == "short" else 16 / 9
            if abs(width / height - expected) > 0.03:
                tech_issues.append("aspect_ratio_mismatch")
            if image_format not in {"PNG", "JPEG"}:
                tech_issues.append("unsupported_image_format_png_or_jpeg_required")
            if path.stat().st_size > 2_000_000:
                tech_issues.append("image_exceeds_2000000_byte_upload_limit")
        except (OSError, UnidentifiedImageError, ValueError):
            tech_issues.append("image_unreadable")
    attestation = context.get("art_attestation")
    attested = False
    if not isinstance(attestation, dict):
        attestation_issues.append("art_attestation_required")
    else:
        attested = True
        if attestation.get("sha256") != digest or not digest:
            tech_issues.append("attestation_hash_mismatch")
        if not str(attestation.get("reviewer", "")).strip():
            attestation_issues.append("attestation_reviewer_missing")
        for field, issue in (
            ("quality_verified", "quality_not_attested"),
            ("official_logos_verified", "official_logos_not_attested"),
            ("signature_verified", "signature_not_attested"),
        ):
            if attestation.get(field) is not True:
                attestation_issues.append(issue)
    all_issues = tech_issues + attestation_issues
    return {
        "path": str(path),
        "sha256": digest,
        "valid": not tech_issues,
        "issues": all_issues,
        "warnings": attestation_issues,
        "attested": attested,
        "width": width,
        "height": height,
        "format": image_format,
        "attestation": "supplied_hash_bound_review"
        if isinstance(attestation, dict)
        and not any(
            "attested" in issue
            or issue == "quality_not_attested"
            or issue == "attestation_hash_mismatch"
            for issue in attestation_issues
        )
        else None,
    }
