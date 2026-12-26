"""Fluxo das capas do canal: lista os vídeos, audita as capas e prepara pacotes (spec 017, T2.1b/T2.2).

Serviço de aplicação com dependências injetadas: o cliente do YouTube entra só para
leitura, o download das capas é ``fetch_cover``, o juiz de estilo é opcional e os
provedores de imagem entram por parâmetro. Nada aqui escreve no YouTube: o
``package-*.json`` é só preparação; a troca da capa acontece depois, em ordem explícita.

Faixa Gemini por arquivo: o dono gera a imagem no app do Gemini (sem API). O sistema escreve
o prompt e a referência na caixa ``cover_inbox/<video_id>/``; quando a imagem chega ali,
``receive_covers`` (ou ``prepare_covers``) a transforma em pacote, sem chamar provedor.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import re
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from zoneinfo import ZoneInfo

import yaml
from PIL import Image

from src.application.services import (
    daily_art,
    daily_epic_prompt,
    daily_thumbnail_ledger,
    natural_text,
)
from src.application.services.channel_profile import load_channel_profile
from src.application.services.daily_cover_audit import STYLE_VERSION, CoverAudit
from src.application.services.daily_media_limits import SHORT_MAX
from src.application.services.daily_title import is_live_title
from src.application.services.learning.ledger_store import write_json_atomic
from src.application.services.series_templates import SeriesTemplates
from src.infrastructure.imaging.metrics import dhash


def _format_by_duration(duration: object) -> str | None:
    """``short`` up to SHORT_MAX seconds, otherwise ``video``; unknown stays unknown.

    Same rule as the measurement, kept local on purpose: the measurement module is wired
    only to its own order (tests/unit/test_daily_commands.py).
    """
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
        return None
    return "short" if duration <= SHORT_MAX else "video"


STYLE_CUTOFF = "2026-12-07"
PUBLIC_PRIVACY = ("public", "unlisted")
COVER_KINDS = ("live", "video")
BATCH_SIZE = 50
THUMBNAIL_ORDER = ("maxres", "standard", "high", "medium", "default")
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
COVERS_RELATIVE = Path("channel_inventory") / "covers.json"
PACKAGES_RELATIVE = "cover_packages"
APPLIED_FILE = "applied.json"
INBOX_RELATIVE = Path("cover_inbox")
INBOX_IMAGE_NAMES = ("gemini.png", "gemini.jpg", "gemini.jpeg", "gemini.webp")
INBOX_PROCESSED = "processed.json"
INBOX_CONTEXT = "inbox.json"
INBOX_STEPS = (
    "1) abra o app do Gemini;",
    "2) anexe referencia.png;",
    "3) cole o prompt abaixo;",
    "4) salve a imagem nesta pasta com o nome gemini.png (ou .jpg/.webp).",
)
QUOTA_MARK = "CodexQuotaError"
if TYPE_CHECKING:
    from src.application.services.image_refine import RefineResult


class RefineFn(Protocol):
    def __call__(
        self, image_bytes: bytes, /, *, protect: Sequence[Sequence[float]] | None = None
    ) -> Awaitable[RefineResult]: ...


AGUARDA_GEMINI_MOTIVO = "aguardando a imagem do Gemini na caixa"
SHORT_MOTIVO = "Short (vertical): capa 16:9 aparece cortada; fica fora das capas"
OUTRO_JOGO_MOTIVO = "outro jogo: fora do universo de capas do canal"
TITLE_BREAKS = re.compile(r"[:!?|(.]")
PLATFORM_WORDS = ("ps5", "ps4", "pc", "xbox", "4k", "live", "gameplay")
PLATFORM_PHRASES = (("ao", "vivo"),)
HEADLINE_MIN_WORDS = 2
HEADLINE_MAX_WORDS = 7
HEADLINE_LINE1_MAX = 5
HEADLINE_PAIR_FROM = 5


def _cover_url(thumbnails: Any) -> str | None:
    """A maior miniatura oficial disponível, na ordem maxres → default."""
    if not isinstance(thumbnails, dict):
        return None
    for size in THUMBNAIL_ORDER:
        value = thumbnails.get(size)
        url = value.get("url") if isinstance(value, dict) else None
        if url:
            return str(url)
    return None


async def list_videos_for_audit(
    client: Any, uploads_playlist_id: str, *, limit: int | None = None
) -> list[dict]:
    """Vídeos públicos e não listados do canal, prontos para a auditoria. Só leitura.

    Privados e agendados ficam de fora: o canal não os promove. Quem não aparece no
    ``enrich_video_metadata`` também fica de fora, porque sem privacidade não há como
    saber se o canal o promove.
    """
    listed, _pages = await client.list_channel_videos(uploads_playlist_id)
    ids = [video.youtube_video_id for video in listed]
    if limit is not None:
        ids = ids[:limit]

    details: dict[str, Any] = {}
    for start in range(0, len(ids), BATCH_SIZE):
        details.update(await client.enrich_video_metadata(ids[start : start + BATCH_SIZE]))

    rows: list[dict] = []
    for video_id in ids:
        data = details.get(video_id)
        if data is None or data.privacy_status not in PUBLIC_PRIVACY:
            continue
        title = data.title or ""
        # Duration first: a 21 s clip titled "AO VIVO" is a Short (vertical), never a live.
        fmt: str | None = _format_by_duration(data.duration_seconds)
        if fmt != "short" and is_live_title(title):
            fmt = "live"
        rows.append(
            {
                "id": video_id,
                "title": title,
                "published_at": data.published_at,
                "views_28d": data.view_count,
                "views_total": data.view_count,
                "duration_seconds": data.duration_seconds,
                "privacy_status": data.privacy_status,
                "cover_url": _cover_url(data.thumbnails),
                "format": fmt,
            }
        )
    return rows


def apply_date_rule(doc: dict, videos: list[dict], *, cutoff: str = STYLE_CUTOFF) -> dict:
    """Heurística por data para capas que a imagem não conseguiu classificar.

    Para cada entrada com ``style == "desconhecido"`` (exceto as de atestado ou de juiz):
    live publicado a partir de ``cutoff`` vira ``spec014``; qualquer vídeo (live, vídeo ou
    Short) anterior a ``cutoff`` vira ``manual_out30``. Vídeo comum ou Short a partir de
    ``cutoff`` continua ``desconhecido``.

    É HEURÍSTICA, com confiança 0.5: as capas de live desde 2026-12-07 foram feitas
    à mão no padrão da spec 014. Atestado (``applied``) e juiz sempre vencem, porque
    são evidência direta; esta regra só preenche o que sobrou.
    """
    result = deepcopy(doc)
    by_id = {str(video.get("id")): video for video in videos}
    for video_id, entry in (result.get("videos") or {}).items():
        if not isinstance(entry, dict) or entry.get("style") != "desconhecido":
            continue
        if entry.get("style_source") in ("attestation", "judge", "fetch_failed"):
            continue
        video = by_id.get(video_id)
        if video is None:
            continue
        published = str(video.get("published_at") or "")[:10]
        if not published:
            continue
        if published >= cutoff:
            if video.get("format") != "live":
                continue  # non-live covers made after the cutoff are not known to follow the pattern
            style = STYLE_VERSION
        else:
            style = "manual_out30"  # anything published before the pattern existed is an old cover
        entry.update(style=style, style_source="date_rule", style_confidence=0.5)
    return result


def _covers_path(storage: Path) -> Path:
    return Path(storage) / COVERS_RELATIVE


def run_audit(
    storage: Path,
    videos: list[dict],
    *,
    fetch_cover: Callable[[dict], bytes | None],
    judge: Callable[[bytes], str | None] | None = None,
    audit: CoverAudit | None = None,
) -> dict:
    """Classifica as capas, aplica a regra de data, grava covers.json e devolve o resumo."""
    audit = audit or CoverAudit(path=_covers_path(storage))
    doc = audit.audit(videos, fetch_cover=fetch_cover, judge=judge)
    doc = audit.save(apply_date_rule(doc, videos))

    entries = [entry for entry in doc["videos"].values() if isinstance(entry, dict)]
    por_estilo: dict[str, int] = {}
    for entry in entries:
        style = str(entry.get("style", "desconhecido"))
        por_estilo[style] = por_estilo.get(style, 0) + 1
    shorts_fora = sum(
        1
        for entry in entries
        if entry.get("format") == "short" and entry.get("style") != STYLE_VERSION
    )
    path = getattr(audit, "_path", None) or _covers_path(storage)
    return {
        "status": "AUDITADO",
        "total": len(entries),
        "por_estilo": por_estilo,
        "desatualizadas": len(audit.outdated(doc, formats=COVER_KINDS)),
        "shorts_fora": shorts_fora,
        "path": str(path),
    }


def _falha(video_id: str, motivo: str) -> dict:
    return {"video_id": video_id, "motivo": motivo}


def _today() -> str:
    return datetime.now(SAO_PAULO).date().isoformat()


def _is_quota(text: object) -> bool:
    return QUOTA_MARK in str(text or "")


def _plain(text: str) -> str:
    """Minúsculas, sem acento e com espaços normalizados, para comparar."""
    folded = "".join(
        c for c in unicodedata.normalize("NFKD", str(text).lower()) if not unicodedata.combining(c)
    )
    return " ".join(folded.split())


def _token(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _plain(word))


def belongs_to_game(title: str, game: str) -> bool:
    """O vídeo é do jogo do canal? Pelo nome no título ou pelo template de série do jogo.

    Título vazio é False. Erro ao ler os templates cai para a regra do nome.
    """
    plain_title = _plain(title)
    if not plain_title:
        return False
    plain_game = _plain(game)
    if plain_game and plain_game in plain_title:
        return True
    if not plain_game:
        return False
    try:
        games = SeriesTemplates.load().games
    except Exception:
        return False
    # Whole-word alias match ("arma" must not match "armadilha" or "desarmado").
    words = f" {re.sub(r'[^a-z0-9]+', ' ', plain_title)} "
    for key, entry in games.items():
        if (
            not isinstance(entry, dict)
            or _plain(str(entry.get("display_name") or "")) != plain_game
        ):
            continue
        aliases = [*(entry.get("aliases") or []), str(key).replace("_", " ")]
        for alias in aliases:
            token = re.sub(r"[^a-z0-9]+", " ", _plain(str(alias))).strip()
            if token and f" {token} " in words:
                return True
    return False


def _clean_words(segment: str, game: str) -> list[str]:
    """Palavras do trecho sem o nome do jogo nem palavras de plataforma (sem diferenciar caixa/acento)."""
    raw = segment.split()
    tokens = [_token(word) for word in raw]
    game_tokens = tuple(t for t in (_token(w) for w in game.split()) if t)
    phrases = sorted(
        ([game_tokens] if game_tokens else [])
        + [(word,) for word in PLATFORM_WORDS]
        + list(PLATFORM_PHRASES),
        key=len,
        reverse=True,
    )
    kept: list[str] = []
    i = 0
    while i < len(raw):
        step = next((len(p) for p in phrases if tuple(tokens[i : i + len(p)]) == p), 0)
        if step:
            i += step
            continue
        if tokens[i]:
            word = re.sub(r"^\W+|\W+$", "", raw[i])
            if word:
                kept.append(word)
        i += 1
    return kept


def title_headline(title: str, game: str) -> tuple[str, str] | None:
    """Letreiro (linha1, linha2) tirado do próprio título; None se o título não rende duas linhas.

    Percorre os trechos do título (separados por ``: ! ? | ( .``) na ordem. O primeiro trecho
    com 2 a 7 palavras depois de tirar jogo e plataforma vale. linha2 é a última palavra
    (ou as duas últimas se a última tiver menos de 4 letras ou se o trecho tiver 5 palavras ou
    mais); linha1 são as palavras
    restantes, no máximo as 5 últimas. Sem linha1 não há duas linhas: segue para o próximo trecho.
    """
    for segment in TITLE_BREAKS.split(str(title or "")):
        words = [word.upper() for word in _clean_words(segment, game)]
        if not HEADLINE_MIN_WORDS <= len(words) <= HEADLINE_MAX_WORDS:
            continue
        letters = sum(ch.isalpha() for ch in words[-1])
        # Long headlines keep the closing pair together ("VISÃO NOTURNA", "É INSANO").
        take = 2 if letters < 4 or len(words) >= HEADLINE_PAIR_FROM else 1
        if len(words) - take < 1:
            continue
        linha2 = " ".join(words[-take:])
        linha1 = " ".join(words[:-take][-HEADLINE_LINE1_MAX:])
        return linha1, linha2
    return None


# Letreiro curto (spec 018, T14): papel primeiro, depois lugar, depois a pergunta do título.
PAPEL_LETREIRO: tuple[tuple[tuple[str, ...], str], ...] = (
    (("sniper", "snipers", "luneta", "lunetas", "mira", "atirador", "atiradores"), "SNIPER"),
    (("piloto", "pilotos"), "PILOTO"),
    (("helicoptero", "helicopteros", "heli"), "HELICÓPTERO"),
    (("blindado", "blindados", "tanque", "tanques"), "BLINDADO"),
)
LUGAR_LETREIRO: tuple[tuple[tuple[str, ...], str], ...] = (
    (("amazonia",), "AMAZÔNIA"),
    (("selva", "selvas"), "SELVA"),
    (("texas",), "TEXAS"),
    (("fronteira", "fronteiras"), "FRONTEIRA"),
    (("kolguyev",), "KOLGUYEV"),
    (("everon",), "EVERON"),
    (("arland",), "ARLAND"),
    (("gulbrand",), "GULBRAND"),
    (("dagestan", "daguestao"), "DAGESTÃO"),
    (("anizay",), "ANIZAY"),
)
# Fatos de história (spec 018): um fato concreto do título vence "as duas palavras mais longas".
FATO_LETREIRO: tuple[tuple[tuple[str, ...], str], ...] = (
    (("capotou", "capotamos", "capotar"), "CAPOTAMOS!"),
    (("artilharia",), "ARTILHARIA"),
    (("guerrilha",), "GUERRILHA!"),
    (("emboscada", "emboscadas"), "EMBOSCADA!"),
    (("btr", "btr80"), "BTR-80"),
    (("rpg",), "RPG!"),
    (("extracao",), "EXTRAÇÃO"),
    (("neve", "inverno"), "NEVE"),
    (("caos",), "CAOS!"),
    (("por do sol",), "PÔR DO SOL"),
)
SHORT_HEADLINE_WORDS = 3


def short_headline(title: str, game: str, *, longest_fallback: bool = True) -> str | None:
    """Letreiro de 1 a 3 palavras em maiúsculas, tirado do título; ``None`` se não houver.

    Ordem: papel (SNIPER, PILOTO, HELICÓPTERO, BLINDADO), lugar (AMAZÔNIA, TEXAS...), a pergunta
    curta do título (últimas palavras do trecho que termina em "?") e, por fim, as duas
    palavras mais longas do primeiro trecho útil, sem o jogo e sem a plataforma.
    ``longest_fallback=False`` (spec 018, T32) corta esse último recurso: sem papel, lugar,
    fato ou pergunta, devolve ``None``.
    """
    text = str(title or "")
    words = set(re.sub(r"[^a-z0-9]+", " ", _plain(text)).split())
    for table in (PAPEL_LETREIRO, LUGAR_LETREIRO):
        for keys, label in table:
            if words & set(keys):
                return label
    folded = " ".join(re.sub(r"[^a-z0-9]+", " ", _plain(text)).split())
    for keys, label in FATO_LETREIRO:
        if any((" " in key and key in folded) or key in words for key in keys):
            return label
    if "?" in text:
        before = text.split("?")[0]
        segment = re.split(r"[:!|(.]", before)[-1]
        asked = _clean_words(segment, game)[-SHORT_HEADLINE_WORDS:]
        if asked:
            return " ".join(word.upper() for word in asked) + "?"
    if not longest_fallback:
        return None
    for segment in TITLE_BREAKS.split(text):
        found = [word.upper() for word in _clean_words(segment, game)]
        if not found:
            continue
        longest = sorted(range(len(found)), key=lambda i: (-len(found[i]), i))
        picked = sorted(longest[:2])
        return " ".join(found[i] for i in picked)
    return None


# Letreiro do estilo estudo_018 (spec 018, T32). Ordem: 1) o dono, no arquivo; 2) short_headline
# por papel, lugar e fato; 3) IA (natural_text.short_variants); 4) banco de frases neutras.
LETREIROS_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "knowledge" / "letreiros_por_video.yaml"
)
ESTUDO_EVENTO = "COMBAT"


def owner_letreiros(path: Path = LETREIROS_PATH) -> dict[str, str]:
    """``{video_id: letreiro}`` escolhido pelo dono. Arquivo ausente ou vazio vira ``{}``."""
    file_path = Path(path)
    if not file_path.is_file():
        return {}
    data = yaml.safe_load(file_path.read_text(encoding="utf-8")) or {}
    letreiros = data.get("letreiros") if isinstance(data, dict) else None
    if not isinstance(letreiros, dict):
        return {}
    return {str(key): str(value).strip() for key, value in letreiros.items() if str(value).strip()}


async def estudo_letreiro(
    video_id: str,
    title: str,
    game: str,
    *,
    text_llm: Any | None,
    avoid: Sequence[str] = (),
    letreiros: dict[str, str] | None = None,
) -> str:
    """Letreiro curto do estilo estudo_018, sempre com algum texto (nunca as palavras mais longas)."""
    owner = (owner_letreiros() if letreiros is None else letreiros).get(video_id)
    if owner:
        return owner
    headline = short_headline(title, game, longest_fallback=False)
    if headline:
        return headline
    moment = {"event": ESTUDO_EVENTO, "descricao": title, "transcricao": "", "cenario": ""}
    result = await natural_text.short_variants(
        text_llm, moment=moment, game=game, avoid=list(avoid), kind="capa"
    )
    return str(result["escolhido"]).strip().upper()


# --- caixa de entrada (faixa Gemini por arquivo) -----------------------------------


def _as_png(data: bytes) -> bytes:
    """A referência sai sempre como PNG, para bater com o nome ``referencia.png``."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, "PNG")
            return buffer.getvalue()
    except Exception:
        return data


def niche_hints(storage: Path) -> dict[str, str]:
    """Hints from the daily market study (skills mercado-que-funciona and capas-que-funcionam).

    Best effort: no study yet, or any failure, means no hints.
    """
    result = {"capas": "", "titulos": ""}
    try:
        from src.application.services.thumb_market import thumb_hints

        result["capas"] = thumb_hints(Path(storage)) or ""
    except Exception:
        pass
    try:
        from src.application.services.market_study import market_hints

        result["titulos"] = market_hints(Path(storage)) or ""
    except Exception:
        pass
    return result


def write_inbox(storage: Path, *, video: dict, prompt: str, reference: bytes | None) -> Path:
    """Caixa do vídeo: ``prompt.md`` (e ``referencia.png``) para o dono levar ao app do Gemini.

    Só regrava os arquivos que o sistema escreve; nunca apaga o que já está na pasta
    (por exemplo, a imagem que o dono salvou).
    """
    folder = Path(storage) / INBOX_RELATIVE / str(video["id"])
    folder.mkdir(parents=True, exist_ok=True)
    title = str(video.get("title") or video["id"])
    lines = [f"# Capa: {title}", "", f"Vídeo: {video['id']}", ""]
    lines += list(INBOX_STEPS)
    hints = niche_hints(storage)
    if hints.get("capas"):
        # Light, composition, text weight only: never the GPNVG-18, which stays locked.
        prompt = (
            f"{prompt}\n\nAjustes do nicho (capas que mais crescem agora; não mude o óculos "
            f"GPNVG-18): {hints['capas']}"
        )
    lines += ["", "## Prompt", "", prompt, ""]
    if hints.get("titulos"):
        lines += [
            "## O que funciona nos títulos do nicho (para conferir o letreiro)",
            "",
            hints["titulos"],
            "",
        ]
    (folder / "prompt.md").write_text("\n".join(lines), encoding="utf-8")
    if reference is not None:
        (folder / "referencia.png").write_bytes(_as_png(reference))
    return folder


def inbox_images(storage: Path) -> dict[str, Path]:
    """Imagem ``gemini.*`` mais recente de cada vídeo da caixa; pastas já processadas ficam de fora."""
    root = Path(storage) / INBOX_RELATIVE
    if not root.is_dir():
        return {}
    found: dict[str, Path] = {}
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        if (folder / INBOX_PROCESSED).is_file():
            continue
        images = [
            path
            for path in folder.iterdir()
            if path.is_file() and path.name.lower() in INBOX_IMAGE_NAMES
        ]
        if images:
            found[folder.name] = max(images, key=lambda path: (path.stat().st_mtime, path.name))
    return found


def inbox_protect(storage: Path, video_id: str) -> list[list[float]] | None:
    """Regiões travadas pelo dono (``protect.json`` da caixa, coordenadas relativas 0..1)."""
    path = Path(storage) / INBOX_RELATIVE / video_id / "protect.json"
    if path.is_symlink():
        raise ValueError("protect.json inválido: link simbólico")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise ValueError("protect.json inválido: leitura impossível") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("boxes"), list):
        raise ValueError("protect.json inválido: boxes deve ser uma lista")
    valid: list[list[float]] = []
    for box in payload["boxes"]:
        if (
            not isinstance(box, list)
            or len(box) != 4
            or any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in box)
        ):
            raise ValueError("protect.json inválido: coordenadas malformadas")
        try:
            coords = [float(value) for value in box]
        except (OverflowError, ValueError) as exc:
            raise ValueError("protect.json inválido: coordenadas malformadas") from exc
        x0, y0, x1, y1 = coords
        if not all(math.isfinite(value) for value in coords) or not (
            0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
        ):
            raise ValueError("protect.json inválido: regiões fora dos limites")
        valid.append(coords)
    return valid or None


async def _refine_inbox_bytes(
    storage: Path, video_id: str, refine: RefineFn | None, data: bytes
) -> tuple[bytes, bool, str, dict]:
    try:
        protect = inbox_protect(storage, video_id)
    except ValueError as exc:
        return data, False, str(exc), {}
    return await _refine_bytes(refine, data, protect)


async def _refine_bytes(
    refine: RefineFn | None, data: bytes, protect: list[list[float]] | None = None
) -> tuple[bytes, bool, str, dict]:
    """Passa a imagem pelo refino injetado. Qualquer falha vira motivo; a imagem original segue."""
    if refine is None:
        return data, False, "", {}
    try:
        outcome = await (refine(data, protect=protect) if protect else refine(data))
    except Exception as exc:
        return data, False, f"{type(exc).__name__}: {str(exc)[:120]}", {}
    reason = str(getattr(outcome, "reason", "") or "")
    metrics = json.loads(json.dumps(getattr(outcome, "metrics", None) or {}, default=str))
    if getattr(outcome, "refined", False):
        return bytes(outcome.image_bytes), True, reason, metrics
    return data, False, reason, metrics


def _save_context(vdir: Path, prompt: str, copy_doc: dict, style: str | None = None) -> None:
    """Guarda o prompt, a cópia e o estilo usados, para o ``receive_covers`` montar o pacote depois."""
    context: dict[str, Any] = {"prompt": prompt, "copy": copy_doc}
    if style:
        context["style"] = style
    write_json_atomic(vdir / INBOX_CONTEXT, context)


def _finish_package(
    *,
    storage: Path,
    video_id: str,
    kind: str,
    channel_id: str,
    title: str,
    before_style: str | None,
    previous: bytes,
    previous_path: Path,
    final_path: Path,
    provider: str | None,
    prompt: str,
    copy_doc: dict,
    extra: dict,
    style: str | None = None,
) -> tuple[Path, dict]:
    """Grava o ``package-*.json`` ao lado da capa nova e registra na memória de capas.

    ``style`` (spec 018, T15) marca o pacote com ``style_version`` e ``pattern_id`` do estilo.
    """
    final_bytes = final_path.read_bytes()
    thumb_sha = hashlib.sha256(final_bytes).hexdigest()
    style_fields = {"pattern_id": f"cover:{style}"} if style else {}
    package = {
        "kind": "cover",
        "existing_video_id": video_id,
        "channel_id": channel_id,
        "session_id": f"cover-{video_id}",
        "run_id": f"cover-{video_id}",
        "local_date": _today(),
        "thumbnail_path": str(final_path),
        "thumbnail_sha256": thumb_sha,
        "previous_cover_path": str(previous_path),
        "previous_cover_sha256": hashlib.sha256(previous).hexdigest(),
        "style_version": style or STYLE_VERSION,
        "provider": provider,
        "prompt": prompt,
        "report": {
            "status": "READY_FOR_REVIEW",
            "before_style": before_style,
            "video_title": title,
        },
        **style_fields,
        **extra,
    }
    body = json.dumps(package, ensure_ascii=False, indent=2).encode("utf-8")
    package_path = final_path.parent / f"package-{hashlib.sha256(body).hexdigest()[:16]}.json"
    package_path.write_bytes(body)

    with contextlib.suppress(Exception):  # memória das capas é best-effort, como em _optimize_art
        with Image.open(final_path) as image:
            value = dhash(image)
        daily_thumbnail_ledger.record(
            storage,
            {
                "key": f"generated:cover:{video_id}",
                "source": "generated",
                "date": _today(),
                "session_id": f"cover-{video_id}",
                "cena": copy_doc.get("cena"),
                "clima": copy_doc.get("clima"),
                "linha1": copy_doc.get("linha1"),
                "linha2": copy_doc.get("linha2"),
                "linha3": copy_doc.get("linha3"),
                "layout": copy_doc.get("layout"),
                "tipo": copy_doc.get("tipo"),
                "arma": copy_doc.get("arma"),
                "prompt": prompt,
                "dhash": value,
            },
            provider=provider,
            image_sha256=thumb_sha,
            kind=kind,
        )
    return package_path, package


async def _package_from_image(
    *,
    storage: Path,
    video: dict,
    before_style: str | None,
    previous: bytes,
    previous_path: Path,
    source: Path,
    prompt: str,
    copy_doc: dict,
    channel_id: str,
    refine: RefineFn | None,
    style: str | None = None,
) -> dict:
    """Pacote a partir da imagem que o dono salvou na caixa. Não chama provedor de geração."""
    video_id = str(video["id"])
    title = str(video.get("title") or "")
    kind = "video" if video.get("format") == "video" else "live"
    with Image.open(source) as opened:
        base = daily_art.crop_to_canvas(opened)
    buffer = io.BytesIO()
    base.save(buffer, "PNG")
    data, refined, reason, metrics = await _refine_inbox_bytes(
        storage, video_id, refine, buffer.getvalue()
    )
    final = daily_art.crop_to_canvas(Image.open(io.BytesIO(data))) if refined else base

    final_path = previous_path.parent / "cover-new.jpg"
    final_path.write_bytes(daily_art._jpeg_under_limit(final))  # mesmo salvamento do daily_art
    provider = "gemini+codex" if refined else "gemini"
    package_path, _package = _finish_package(
        storage=storage,
        video_id=video_id,
        kind=kind,
        channel_id=channel_id,
        title=title,
        before_style=before_style,
        previous=previous,
        previous_path=previous_path,
        final_path=final_path,
        provider=provider,
        prompt=prompt,
        copy_doc=copy_doc,
        extra={
            "source": "gemini_app",
            "refined": refined,
            "refine_reason": reason,
            "refine_metrics": metrics,
        },
        style=style,
    )
    write_json_atomic(
        source.parent / INBOX_PROCESSED,
        {
            "image": source.name,
            "package": package_path.name,
            "provider": provider,
            "processed_at": datetime.now(UTC).isoformat(),
        },
    )
    return {
        "video_id": video_id,
        "package_path": str(package_path),
        "provider": provider,
        "refined": refined,
        "refine_reason": reason,
    }


async def _prepare_one(
    *,
    video: dict,
    before_style: str | None,
    previous: bytes,
    storage: Path,
    root: Path,
    providers: Sequence,
    channel_id: str,
    game: str,
    platform: str,
    avoid: list[dict],
    recent_hashes: Sequence[int],
    refine: RefineFn | None = None,
    auto_generate: bool = True,
    batch_avoid: list[dict] | None = None,
    style: str | None = None,
    text_llm: Any | None = None,
) -> tuple[dict | None, str | None]:
    """Gera a capa nova de um vídeo. Devolve (pacote, None) ou (None, motivo); nunca levanta.

    Se a caixa do vídeo já tem a imagem do Gemini, usa essa imagem e não chama os provedores.
    ``batch_avoid`` é a lista do lote: cada cópia usada entra nela (append), para o banco não
    repetir o letreiro nos vídeos seguintes do mesmo ``prepare_covers``.
    """
    video_id = str(video["id"])
    title = str(video.get("title") or "")
    if not belongs_to_game(title, game):
        return None, OUTRO_JOGO_MOTIVO
    batch = batch_avoid if batch_avoid is not None else []
    kind = "video" if video.get("format") == "video" else "live"
    vdir = root / video_id
    vdir.mkdir(parents=True, exist_ok=True)
    previous_path = vdir / "previous-cover.jpg"
    previous_path.write_bytes(previous)

    context = {"game": game, "platform": platform, "scenario": title, "hook": title}
    copy_doc, _source, _reason = await daily_epic_prompt.write_daily_copy(
        None, context, [*avoid, *batch], seed_key=f"cover:{video_id}"
    )
    # Spec 018 (T14): the title's scene and mood go together (cena de noite -> noite).
    scene = daily_epic_prompt.scene_from_title(title, game, style=style)
    if scene is not None:
        copy_doc["cena"] = scene
        clima = daily_epic_prompt.clima_from_title(title, game)
        if clima is not None:
            copy_doc["clima"] = clima
    if style == daily_epic_prompt.ESTUDO:
        # Daytime only, and the letreiro is the short one (1 to 3 words), without a first line.
        if copy_doc.get("clima") == "noite":
            copy_doc["clima"] = "dia_destruido"
        copy_doc["linha1"] = ""
        copy_doc["linha2"] = await estudo_letreiro(
            video_id,
            title,
            game,
            text_llm=text_llm,
            avoid=[
                str(item.get("linha2") or "") for item in [*avoid, *batch] if item.get("linha2")
            ],
        )
    else:
        headline = title_headline(title, game)
        if headline is not None:
            copy_doc["linha1"], copy_doc["linha2"] = headline
    batch.append(copy_doc)
    # The GPNVG-18 is an Arma Reforger item (spec 018): its reference sheet only goes to that universe.
    nvg_refs = (
        daily_epic_prompt.nvg_reference_images(storage)
        if daily_epic_prompt.resolve_universe(game) == daily_epic_prompt.ARMA_UNIVERSE
        else []
    )
    prompt = daily_epic_prompt.build_epic_prompt(
        copy_doc,
        context,
        kind=kind,
        with_nvg_reference=bool(nvg_refs),
        game=game,
        style=style,
    )
    _save_context(vdir, prompt, copy_doc, style)
    write_inbox(storage, video=video, prompt=prompt, reference=nvg_refs[0] if nvg_refs else None)

    if (Path(storage) / INBOX_RELATIVE / video_id / "processed.json").is_file():
        # The owner's Gemini image was already turned into a package: never regenerate it on
        # someone else's quota. Delete processed.json to ask for a new one.
        return None, "imagem do Gemini já processada (apague processed.json para refazer)"
    source = inbox_images(storage).get(video_id)
    if source is not None:
        try:
            row = await _package_from_image(
                storage=storage,
                video=video,
                before_style=before_style,
                previous=previous,
                previous_path=previous_path,
                source=source,
                prompt=prompt,
                copy_doc=copy_doc,
                channel_id=channel_id,
                refine=refine,
                style=style,
            )
        except Exception as exc:
            return None, f"imagem da caixa não lida: {type(exc).__name__}"
        return row, None
    if not auto_generate:
        # Owner's order of 2026-12-11: only Gemini creates the cover (and its GPNVG-18); no other
        # model draws it. The inbox is ready; the video waits for the owner's Gemini image.
        return None, AGUARDA_GEMINI_MOTIVO

    result = await daily_art.generate_daily_art(
        prompt=prompt,
        references=nvg_refs,
        providers=providers,
        recent_hashes=list(recent_hashes),
        out_path=vdir / "cover-new.jpg",
        headline=copy_doc["linha2"],
        game_label="",
        live=False,
        compose=daily_art.crop_to_canvas,
        text_by_ai=True,
    )
    if result.get("status") != "GENERATED":
        reasons = [str(reason) for reason in (result.get("reasons") or [])]
        reasons = reasons or [str(result.get("status", "sem resultado"))]
        reasons.sort(key=lambda reason: not _is_quota(reason))  # motivo de cota nunca é cortado
        return None, "; ".join(reasons)[:300]

    package_path, _package = _finish_package(
        storage=storage,
        video_id=video_id,
        kind=kind,
        channel_id=channel_id,
        title=title,
        before_style=before_style,
        previous=previous,
        previous_path=previous_path,
        final_path=Path(result["path"]),
        provider=result.get("provider"),
        prompt=prompt,
        copy_doc=copy_doc,
        extra={},
        style=style,
    )
    return {
        "video_id": video_id,
        "package_path": str(package_path),
        "provider": result.get("provider"),
    }, None


def _listed(audit_doc: dict, video_ids: Sequence[str]) -> list[dict]:
    """Linhas dos ids pedidos, sem repetir e na ordem dada; id fora da auditoria vira linha sem estilo."""
    videos = audit_doc.get("videos") or {}
    rows: list[dict] = []
    for video_id in dict.fromkeys(str(item) for item in video_ids):
        entry = videos.get(video_id)
        rows.append({**(entry if isinstance(entry, dict) else {}), "video_id": video_id})
    return rows


async def prepare_covers(
    storage: Path,
    *,
    audit_doc: dict,
    videos_by_id: dict[str, dict],
    providers: Sequence,
    fetch_cover: Callable[[dict], bytes | None],
    channel_id: str,
    quantity: int = 5,
    platform: str = "PS5",
    game: str = "Arma Reforger",
    out_dir: Path | None = None,
    recent_hashes: Sequence[int] = (),
    refine: RefineFn | None = None,
    auto_generate: bool = True,
    video_ids: Sequence[str] | None = None,
    style: str | None = None,
    text_llm: Any | None = None,
) -> dict:
    """Prepara até ``quantity`` pacotes de capa nova para as capas fora do estilo spec014.

    Sem a capa antiga baixada o vídeo é pulado: sem ela não há como desfazer a troca.
    Falhas de geração viram itens em ``falhas`` e não levantam exceção. Erro de cota
    (``CodexQuotaError``) para o lote inteiro e vem em ``cota``.

    ``video_ids`` (spec 018, T15): prepara só esses ids, na ordem dada, mesmo que a capa já esteja
    no padrão; ``quantity`` então não vale. Os filtros de jogo e de Short continuam valendo.
    ``style`` (ex.: ``estudo_018``) escolhe o estilo da capa e marca o pacote. Sem ``style``,
    vale ``thumbnail.estilo`` do perfil (spec 018, T16), só para o universo do Arma Reforger.
    ``text_llm`` (spec 018, T32) é o provedor de texto para o letreiro do estilo estudo_018;
    ``None`` cai no banco de frases, sem IA.
    """
    storage = Path(storage)
    root = Path(out_dir) if out_dir is not None else storage / PACKAGES_RELATIVE
    if (
        style is None
        and daily_epic_prompt.resolve_universe(game) == daily_epic_prompt.ARMA_UNIVERSE
    ):
        style = load_channel_profile().thumbnail_style
    if style is not None and style not in daily_epic_prompt.ESTILOS:
        raise ValueError(f"unknown cover style: {style}")
    if video_ids is not None:
        ordered = _listed(audit_doc, video_ids)
        quantity = len(ordered)
    else:
        ordered = CoverAudit(path=_covers_path(storage)).outdated(audit_doc, formats=COVER_KINDS)
    if not ordered:
        return {
            "status": "NADA_A_FAZER",
            "pacotes": [],
            "falhas": [],
            "quantidade_pedida": quantity,
        }

    # Filtro por jogo ANTES do limite: vídeo de outro jogo não ocupa vaga. Só são relatados
    # como falha os que estariam nas primeiras `quantity` posições da lista sem o filtro.
    falhas: list[dict] = []
    candidates: list[dict] = []
    for position, candidate in enumerate(ordered):
        video = videos_by_id.get(str(candidate["video_id"]))
        # vídeo fora da lista auditada não é filtrado: segue e cai no motivo próprio abaixo
        if video is not None and not belongs_to_game(str(video.get("title") or ""), game):
            if position < quantity:
                falhas.append(_falha(str(candidate["video_id"]), OUTRO_JOGO_MOTIVO))
            continue
        if video is not None and _format_by_duration(video.get("duration_seconds")) == "short":
            # A Short is vertical: a 16:9 cover shows only its middle strip (spec 017, 2026-12-11).
            if position < quantity:
                falhas.append(_falha(str(candidate["video_id"]), SHORT_MOTIVO))
            continue
        candidates.append(candidate)
        if len(candidates) == quantity:
            break
    if not candidates:
        return {
            "status": "NADA_A_FAZER",
            "pacotes": [],
            "falhas": falhas,
            "quantidade_pedida": quantity,
        }

    avoid = daily_thumbnail_ledger.recent_entries(storage, 5)
    batch_avoid: list[dict] = []
    pacotes: list[dict] = []
    cota: str | None = None
    for candidate in candidates:
        video_id = str(candidate["video_id"])
        video = videos_by_id.get(video_id)
        if video is None:
            falhas.append(_falha(video_id, "vídeo fora da lista auditada"))
            continue
        if video.get("format") not in COVER_KINDS:
            falhas.append(_falha(video_id, f"formato sem capa preparável: {video.get('format')}"))
            continue
        try:
            previous = fetch_cover(video)
        except Exception as exc:
            falhas.append(_falha(video_id, f"capa antiga não baixada: {type(exc).__name__}"))
            continue
        if not previous:
            falhas.append(_falha(video_id, "capa antiga não baixada"))
            continue
        try:
            package, motivo = await _prepare_one(
                video=video,
                before_style=candidate.get("style"),
                previous=previous,
                storage=storage,
                root=root,
                providers=providers,
                channel_id=channel_id,
                game=game,
                platform=platform,
                avoid=avoid,
                recent_hashes=recent_hashes,
                refine=refine,
                auto_generate=auto_generate,
                batch_avoid=batch_avoid,
                style=style,
                text_llm=text_llm,
            )
        except Exception as exc:  # o fluxo nunca levanta por causa de um vídeo
            falhas.append(_falha(video_id, f"{type(exc).__name__}: {str(exc)[:120]}"))
            continue
        if package is None:
            falhas.append(_falha(video_id, motivo or "geração falhou"))
            if _is_quota(motivo):
                cota = motivo
                break
        else:
            pacotes.append(package)
            if _is_quota(package.get("refine_reason")):
                cota = str(package["refine_reason"])
                break

    if cota is not None:
        status = "PARCIAL" if pacotes else "COTA_ESGOTADA"
    elif pacotes:
        status = "PREPARADO"
    elif (
        falhas
        and all(
            f.get("motivo") in (AGUARDA_GEMINI_MOTIVO, OUTRO_JOGO_MOTIVO, SHORT_MOTIVO)
            for f in falhas
        )
        and any(f.get("motivo") == AGUARDA_GEMINI_MOTIVO for f in falhas)
    ):
        # Waiting for the owner's Gemini image is a normal state, not a failure (Hermes proposal, 2026-12-11).
        status = "AGUARDANDO_GEMINI"
    else:
        status = "FALHOU"
    result: dict[str, Any] = {
        "status": status,
        "pacotes": pacotes,
        "falhas": falhas,
        "quantidade_pedida": quantity,
    }
    if cota is not None:
        result["cota"] = cota
    return result


async def receive_covers(
    storage: Path,
    *,
    audit_doc: dict,
    videos_by_id: dict[str, dict],
    channel_id: str,
    refine: RefineFn | None = None,
    out_dir: Path | None = None,
) -> dict:
    """Transforma as imagens da caixa em pacotes. Não gera nada pelos provedores."""
    storage = Path(storage)
    root = Path(out_dir) if out_dir is not None else storage / PACKAGES_RELATIVE
    images = inbox_images(storage)
    if not images:
        return {"status": "NADA_NA_CAIXA", "pacotes": [], "falhas": []}

    pending = {
        str(candidate["video_id"]): candidate
        for candidate in CoverAudit(path=_covers_path(storage)).outdated(
            audit_doc, formats=COVER_KINDS
        )
    }
    pacotes: list[dict] = []
    falhas: list[dict] = []
    cota: str | None = None
    for video_id, source in sorted(images.items()):
        video = videos_by_id.get(video_id)
        if video is None:
            falhas.append(_falha(video_id, "vídeo fora da lista auditada"))
            continue
        if video_id not in pending:
            falhas.append(
                _falha(video_id, "capa fora da lista de pendentes (rode `auditar as capas`)")
            )
            continue
        if video.get("format") not in COVER_KINDS:
            falhas.append(_falha(video_id, f"formato sem capa preparável: {video.get('format')}"))
            continue
        vdir = root / video_id
        previous_path = vdir / "previous-cover.jpg"
        context_path = vdir / INBOX_CONTEXT
        if not previous_path.is_file() or not context_path.is_file():
            falhas.append(
                _falha(
                    video_id,
                    "rode `preparar capas` antes: falta a capa antiga ou o contexto da caixa",
                )
            )
            continue
        try:
            context = json.loads(context_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            falhas.append(_falha(video_id, "contexto da caixa ilegível"))
            continue
        try:
            row = await _package_from_image(
                storage=storage,
                video=video,
                before_style=pending[video_id].get("style"),
                previous=previous_path.read_bytes(),
                previous_path=previous_path,
                source=source,
                prompt=str(context.get("prompt") or ""),
                copy_doc=context.get("copy") or {},
                channel_id=channel_id,
                refine=refine,
                style=context.get("style"),
            )
        except Exception as exc:
            falhas.append(_falha(video_id, f"imagem da caixa não lida: {type(exc).__name__}"))
            continue
        pacotes.append(row)
        if _is_quota(row.get("refine_reason")):
            cota = str(row["refine_reason"])
            break

    result: dict[str, Any] = {"status": "RECEBIDO", "pacotes": pacotes, "falhas": falhas}
    if cota is not None:
        result["cota"] = cota
    return result


def load_cover_packages(out_dir: Path) -> list[Path]:
    """Um pacote por vídeo (o mais recente), sem os que já têm ``applied.json`` ao lado.

    ``applied.json`` guarda o nome do pacote aplicado; um pacote mais novo do mesmo
    vídeo volta a valer. Se ``applied.json`` não puder ser lido, o vídeo é pulado:
    na dúvida não se reaplica uma escrita remota.
    """
    root = Path(out_dir)
    if not root.is_dir():
        return []
    ready: list[Path] = []
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        packages = list(folder.glob("package-*.json"))
        if not packages:
            continue
        newest = max(packages, key=lambda path: (path.stat().st_mtime, path.name))
        applied = folder / APPLIED_FILE
        if applied.is_file():
            try:
                record = json.loads(applied.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(record, dict) and record.get("package") == newest.name:
                continue
        ready.append(newest)
    return ready


def mark_package_applied(package_path: Path, result: dict) -> Path:
    """Grava ``applied.json`` ao lado do pacote, com o resultado da aplicação."""
    package_path = Path(package_path)
    path = package_path.parent / APPLIED_FILE
    write_json_atomic(
        path,
        {
            "package": package_path.name,
            "result": result,
            "marked_at": datetime.now(UTC).isoformat(),
        },
    )
    return path
