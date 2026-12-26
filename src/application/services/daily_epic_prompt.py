"""Epic live-cover prompt of the day (spec 004, redesigned by spec 014).

Spec 014 (owner order of 2026-12-09): the cover follows the grammar measured on the
14 approved covers in ``assets/thumbnail_references/approved/`` (small brand bar on
top, small signature at the bottom, three-level headline, scene in three layers
telling one story) and the channel universe in
``config/knowledge/thumbnail_universe.yaml`` (epic scale, numerous generic enemy,
fully equipped operators, the group's standard rifle). Layout and typography rotate
so consecutive covers vary inside the same pattern.

The text LLM writes the action and the headline; a fixed bank is the fallback.
The AI draws scene, text and logos; the owner checks letters and logos at review.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from src.application.services.channel_profile import load_channel_profile

UNIVERSE_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "knowledge" / "thumbnail_universe.yaml"
)

_UNIVERSE_KEYS = (
    "operador",
    "equipamento",
    "camuflagem",
    "botas",
    "armas",
    "empunhadura",
    "anatomia",
    "esquadrao",
    "inimigo",
    "escala",
    "ambiente",
    "climas",
    "inverno",
    "luz",
    "primeiro_plano",
    "marcos",
    "marca",
    "assinatura",
    "proibido",
)
BIOMES = ("inverno", "mata", "deserto", "oriente_medio")
_DESERT = ("texas", "deserto", "fronteira", "areia", "arido")
_MIDDLE_EAST = (
    "oriente medio",
    "oriente-medio",
    "iraque",
    "iraq",
    "siria",
    "afeganistao",
    "afghan",
    "takistan",
    "zargabad",
    "mosul",
    "faluja",
    "fallujah",
    "cabul",
    "kabul",
    "kandahar",
    "arabe",
)

# Composition archetypes measured on the approved covers (see the approved/README.md).
LAYOUTS: dict[str, dict[str, str]] = {
    "L1": {
        "cena": "operador no terço direito, da cintura para cima, em três quartos, olhando para o combate e não para a câmera",
        "texto": "no terço esquerdo, empilhado, sobre a área mais escura do céu",
    },
    "L2": {
        "cena": "operador no terço esquerdo, de corpo inteiro, apoiado num joelho sobre o primeiro plano, de perfil, observando a batalha",
        "texto": "no lado direito, empilhado, acima da batalha",
    },
    "L3": {
        "cena": "operador no centro, de corpo inteiro, caminhando em direção à câmera pela estrada, com a batalha dos dois lados",
        "texto": "dividido nos dois lados do operador, sem cobrir o rosto nem a arma",
    },
    "L4": {
        "cena": "close do operador de perfil no canto inferior esquerdo, ombros e capacete; ao fundo, o ponto principal da ação circulado por um traço vermelho feito à mão",
        "texto": "no topo, de ponta a ponta, acima do capacete",
    },
    "L5": {
        "cena": "um veículo militar enquadrando a lateral esquerda em primeiro plano; operador no terço direito, da cintura para cima, de perfil, conduzindo o esquadrão para a batalha",
        "texto": "no terço esquerdo, sobre o veículo, empilhado",
    },
}

TYPE_STYLES: dict[str, str] = {
    "T1": "fonte sans condensada branca, com textura grunge de respingos de tinta escura dentro das letras",
    "T2": "fonte sans condensada branca e limpa, com a abertura entre dois fios finos horizontais",
    "T3": "letras 3D de concreto rachado e desgastado, iluminadas pela luz da cena; a abertura numa placa de metal enferrujado",
    "T4": "estêncil militar branco pintado à mão, com falhas de tinta",
    "T5": "fonte sans extra bold branca com contorno preto grosso",
}

SEALS: tuple[str, ...] = (
    "texto branco pequeno",
    "pílula vermelha pequena com um ponto branco antes do texto",
)

# Action of the middle ground: epic scale, the squad against a numerous enemy.
SCENE_BANK: tuple[tuple[str, str], ...] = (
    (
        "noite",
        "o esquadrão segura a posição atrás de um blindado enquanto dezenas de inimigos avançam pela estrada com um tanque",
    ),
    (
        "noite",
        "helicóptero de transporte desembarca o esquadrão no meio do tiroteio, inimigos atirando da linha de árvores",
    ),
    (
        "dia_destruido",
        "comboio de blindados aliados avança sob fogo, operadores desembarcando e atirando contra a linha inimiga",
    ),
    (
        "noite",
        "tanque inimigo em chamas no meio da rua, o esquadrão avançando entre os destroços sob tracers",
    ),
    (
        "dia_destruido",
        "o esquadrão assalta trincheiras inimigas com metralhadoras, sob fumaça de artilharia",
    ),
    (
        "noite",
        "helicóptero de ataque dispara foguetes contra blindados inimigos enquanto o esquadrão avança por baixo",
    ),
    (
        "dia_destruido",
        "base inimiga invadida, torre de vigia desabando, operadores entrando pelo portão destruído",
    ),
    (
        "noite",
        "ponte disputada, blindados dos dois lados trocando tiros, o esquadrão cruzando sob cortina de fumaça",
    ),
)

# (abertura, principal). "{MAPA}" is replaced by the confirmed map; skipped without one.
HEADLINE_BANK: tuple[tuple[str, str], ...] = (
    ("O ESQUADRÃO VOLTA PRA", "{MAPA}"),
    ("QUEM SEGURA", "{MAPA}?"),
    ("NOITE LONGA EM", "{MAPA}"),
    ("O CERCO FECHOU EM", "{MAPA}"),
    ("NINGUÉM RECUA EM", "{MAPA}"),
    ("A OFENSIVA COMEÇOU", "SEM TRÉGUA"),
    ("ELES SÃO MUITOS", "AGUENTA?"),
    ("A VILA ESTÁ", "CERCADA"),
    ("SEM REFORÇO", "SÓ NÓS"),
    ("TUDO OU NADA", "HOJE"),
)
WINTER_HEADLINES: tuple[tuple[str, str], ...] = (
    ("{MAPA} NO INVERNO", "SEM TRÉGUA"),
    ("ABAIXO DE ZERO EM", "{MAPA}"),
    ("{MAPA} NA NEVE", "QUEM AGUENTA?"),
)

SEAL_TEXT = "AO VIVO"
# Cover kinds: "live" (default, the daily live cover), "video" (long video) and "short" (vertical Short).
KINDS: tuple[str, ...] = ("live", "video", "short")
KIND_SEALS: dict[str, str] = {"live": SEAL_TEXT, "video": "GAMEPLAY", "short": "SHORT"}
STYLE_VERSION = "spec014"
# Estilos opcionais de capa (spec 018, T13); bloco `estilos` do YAML. Sem estilo, vale STYLE_VERSION.
ESTUDO = "estudo_018"
ESTILOS: tuple[str, ...] = (ESTUDO,)
_FORBIDDEN = (
    "VENCEMOS",
    "VITORIA",
    "VITÓRIA",
    "GANHAMOS",
    "MORREU",
    "MORREMOS",
    "DERROTA",
    "PERDEMOS",
    "GANHOU",
    "WAGNER",
)
_LIMITS = {"linha1": (5, 28), "linha2": (2, 16), "linha3": (3, 16)}
_REQUIRED = ("cena", "clima", "linha1", "linha2", "linha3")
_WINTER = ("inverno", "neve", "nevasca", "frio", "gelo", "congel")


class EpicCopyError(ValueError):
    """The scene/headline of the day (or the universe file) failed validation."""


@lru_cache(maxsize=4)
def nvg_reference_images(
    storage: str | Path | None = None, universe: dict | None = None
) -> list[bytes]:
    """The GPNVG-18 reference sheet as image bytes, or ``[]`` when it is not on this machine.

    The sheet holds third-party photos, so it lives under ``storage/`` (never in Git); other
    creators simply get no reference and the text description alone.
    """
    try:
        relative = ((universe or load_universe()).get("nvg") or {}).get("referencia_visual")
    except EpicCopyError:
        return []
    if not relative:
        return []
    root = Path(storage) if storage is not None else Path(os.getenv("STORAGE_PATH", "storage"))
    parts = Path(relative).parts
    path = root.joinpath(*parts[1:]) if parts[:1] == ("storage",) else Path(relative)
    return [path.read_bytes()] if path.is_file() else []


def load_universe(path: str | Path = UNIVERSE_PATH) -> dict[str, Any]:
    """Channel universe; raises ``EpicCopyError`` naming the missing key."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EpicCopyError(f"thumbnail universe unreadable: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise EpicCopyError(f"thumbnail universe is not a mapping: {path}")
    missing = [key for key in _UNIVERSE_KEYS if not data.get(key)]
    if missing:
        raise EpicCopyError(f"thumbnail universe missing keys: {', '.join(missing)} ({path})")
    if not isinstance(data["climas"], dict) or not isinstance(data["marcos"], dict):
        raise EpicCopyError("thumbnail universe: climas and marcos must be mappings")
    for key in ("camuflagem", "botas"):
        if not isinstance(data[key], dict) or any(not data[key].get(b) for b in BIOMES):
            raise EpicCopyError(f"thumbnail universe: {key} needs {', '.join(BIOMES)}")
    if not isinstance(data["armas"], list):
        raise EpicCopyError("thumbnail universe: armas must be a list")
    return data


SERIES_PATH = Path(__file__).resolve().parents[3] / "config" / "knowledge" / "series_templates.yaml"
ARMA_UNIVERSE = "arma_reforger"
NEUTRAL_UNIVERSE = "neutro"
# Universos com bloco próprio em ``universos`` (o Arma usa as chaves de nível superior).
GAME_UNIVERSES = ("arma_reforger", "gran_turismo_7")
_GAMEPLAY_KEYS = (
    "protagonista",
    "composicao",
    "acao",
    "primeiro_plano",
    "ambiente",
    "climas",
    "luz",
    "escala",
    "marca",
    "assinatura",
    "proibido",
)


def _read_universe_file(path: str | Path = UNIVERSE_PATH) -> dict[str, Any]:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EpicCopyError(f"thumbnail universe unreadable: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise EpicCopyError(f"thumbnail universe is not a mapping: {path}")
    return data


def load_gameplay_universe(name: str, path: str | Path = UNIVERSE_PATH) -> dict[str, Any]:
    """Universe block of a non-Arma game (``universos.<name>``), validated."""
    block = (_read_universe_file(path).get("universos") or {}).get(name)
    if not isinstance(block, dict):
        raise EpicCopyError(f"thumbnail universe has no block for {name}: {path}")
    missing = [key for key in _GAMEPLAY_KEYS if not block.get(key)]
    if missing:
        raise EpicCopyError(f"universe {name} missing keys: {', '.join(missing)} ({path})")
    if not isinstance(block["primeiro_plano"], list) or not isinstance(block["proibido"], list):
        raise EpicCopyError(f"universe {name}: primeiro_plano and proibido must be lists")
    if not isinstance(block["climas"], dict):
        raise EpicCopyError(f"universe {name}: climas must be a mapping")
    return block


def _fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)
    )


def _has_word(text: str, phrase: str, *, plural: bool = False) -> bool:
    """``phrase`` as whole words in ``text`` (both already folded); ``plural`` also takes ``s``."""
    suffix = "s?" if plural else ""
    return re.search(rf"(?<!\w){re.escape(phrase)}{suffix}(?!\w)", text) is not None


@lru_cache(maxsize=1)
def _series_aliases() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """(series key, folded names) from ``series_templates.yaml``; longest names first."""
    try:
        data = yaml.safe_load(SERIES_PATH.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    table = []
    for key, spec in (data.get("games") or {}).items():
        if not isinstance(spec, dict):
            continue
        names = [str(key).replace("_", " "), str(spec.get("display_name") or "")]
        names += [str(alias) for alias in spec.get("aliases") or []]
        folded = {_fold(name).strip() for name in names if name.strip()}
        table.append((str(key), tuple(sorted(folded, key=len, reverse=True))))
    return tuple(table)


def resolve_universe(game: str | None) -> str:
    """Universe of a game name: ``arma_reforger`` (also when no name is given), ``gran_turismo_7``
    or ``neutro`` (any game without its own universe)."""
    if game is None or not str(game).strip():
        return ARMA_UNIVERSE
    folded = _fold(str(game))
    for key, aliases in _series_aliases():
        if any(_has_word(folded, alias) for alias in aliases):
            return key if key in GAME_UNIVERSES else NEUTRAL_UNIVERSE
    return NEUTRAL_UNIVERSE


def _title_scene_entry(title: str | None, game: str | None = None) -> dict | None:
    """First ``cenas_titulo`` entry of the game's universe that a word of the title matches.

    The list order is the priority (spec 018, T14): papel, then lugar, then hora.
    """
    if not title or not str(title).strip():
        return None
    name = resolve_universe(game)
    data = _read_universe_file()
    if name == ARMA_UNIVERSE:
        entries = data.get("cenas_titulo")
    else:
        block = (data.get("universos") or {}).get(name)
        entries = block.get("cenas_titulo") if isinstance(block, dict) else None
    if entries is not None and not isinstance(entries, list):
        raise EpicCopyError("thumbnail universe: cenas_titulo must be a list")
    folded = _fold(str(title))
    for entry in entries or []:
        if not isinstance(entry, dict):
            raise EpicCopyError("thumbnail universe: cenas_titulo entries must be mappings")
        if any(
            _has_word(folded, _fold(str(word)), plural=True) for word in entry.get("palavras") or []
        ):
            return entry
    return None


def scene_from_title(
    title: str | None, game: str | None = None, style: str | None = None
) -> str | None:
    """Scene phrase of the game's universe for a word of the title, or ``None`` when none matches.

    ``style=estudo_018`` takes the entry's daytime version (``cena_dia``) when it has one.
    """
    entry = _title_scene_entry(title, game)
    if entry is None:
        return None
    if style == ESTUDO and entry.get("cena_dia"):
        return str(entry["cena_dia"]).strip()
    return str(entry["cena"]).strip()


def clima_from_title(title: str | None, game: str | None = None) -> str | None:
    """Mood key that goes with the title's scene (``noite`` or ``dia_destruido``), or ``None``."""
    entry = _title_scene_entry(title, game)
    if entry is None or not entry.get("clima"):
        return None
    return str(entry["clima"])


def _game_name(context: dict | None) -> str:
    """Game of the context, else the channel profile's game (Arma Reforger)."""
    return str((context or {}).get("game") or load_channel_profile().game)


def _climas_of(game: str | None) -> dict[str, Any]:
    """Mood names of the game's universe (Arma's are the top-level ones)."""
    name = resolve_universe(game)
    universe = load_universe() if name == ARMA_UNIVERSE else load_gameplay_universe(name)
    moods = universe["climas"]
    if not isinstance(moods, dict):
        raise EpicCopyError("thumbnail universe: climas must be a mapping")
    return moods


def _gameplay_bank(universe_name: str, key: str) -> list[Any]:
    """Optional bank of a gameplay universe (``cenas_banco``/``manchetes``); ``neutro`` as fallback."""
    items = load_gameplay_universe(universe_name).get(key) or []
    return list(items) or list(load_gameplay_universe(NEUTRAL_UNIVERSE).get(key) or [])


def _scene_pool(game: str | None) -> list[tuple[str, str]]:
    """(mood, scene) pairs of the fallback: Arma's ``SCENE_BANK`` or the game's own bank."""
    name = resolve_universe(game)
    if name == ARMA_UNIVERSE:
        return list(SCENE_BANK)
    return [(str(i["clima"]), str(i["cena"]).strip()) for i in _gameplay_bank(name, "cenas_banco")]


def _context_text(context: dict | None) -> str:
    context = context or {}
    return _fold(
        " ".join(str(context.get(k) or "") for k in ("scenario", "map", "campaign", "hook"))
    )


def is_winter(context: dict | None) -> bool:
    return any(word in _context_text(context) for word in _WINTER)


def biome(context: dict | None) -> str:
    """``inverno``, ``oriente_medio``, ``deserto`` or ``mata`` (default), from map and scenario."""
    if is_winter(context):
        return "inverno"
    if any(word in _context_text(context) for word in _MIDDLE_EAST):
        return "oriente_medio"
    if any(word in _context_text(context) for word in _DESERT):
        return "deserto"
    return "mata"


def _by_biome(universe: dict, key: str, where: str) -> str:
    """``<key>_por_bioma`` when the universe has a line for this biome, else ``<key>``."""
    by_biome = universe.get(f"{key}_por_bioma") or {}
    return str(by_biome.get(where) or universe[key])


def _brand(universe: dict, platform: str) -> str:
    """The logo line for the live platform (``marca_por_plataforma``), else ``marca``."""
    by_platform = universe.get("marca_por_plataforma") or {}
    return str(by_platform.get(platform) or universe["marca"])


def headline_key(copy: dict) -> str:
    return _fold(f"{copy.get('linha1', '')} {copy.get('linha2', '')}").strip()


def validate_copy(raw: Any, game: str | None = None) -> dict[str, str]:
    """Normalize the day's copy (uppercase lines) or raise ``EpicCopyError``.

    ``game`` (spec 018) picks the mood list of that game's universe; Arma by default.
    """
    if not isinstance(raw, dict):
        raise EpicCopyError("copy is not an object")
    copy: dict[str, str] = {}
    for field in _REQUIRED:
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            raise EpicCopyError(f"missing field {field}")
        copy[field] = re.sub(r"\s+", " ", value.strip())
    if copy["clima"] not in _climas_of(game):
        raise EpicCopyError(f"unknown mood {copy['clima']}")
    for field, (max_words, max_chars) in _LIMITS.items():
        copy[field] = copy[field].upper()
        if len(copy[field].split()) > max_words or len(copy[field]) > max_chars:
            raise EpicCopyError(f"{field} too long")
        if any(word in copy[field] for word in _FORBIDDEN):
            raise EpicCopyError(f"{field} claims an unconfirmed result")
    if len(copy["cena"]) < 30:
        raise EpicCopyError("scene too short")
    for field, allowed in (("layout", LAYOUTS), ("tipo", TYPE_STYLES)):
        if raw.get(field) in allowed:
            copy[field] = raw[field]
    return copy


def _digest(seed_key: str) -> int:
    return int(hashlib.sha256(seed_key.encode()).hexdigest(), 16)


def _map_name(context: dict | None) -> str:
    return str((context or {}).get("map") or "").strip().upper()


def _headlines(context: dict | None) -> list[tuple[str, str]]:
    name = _map_name(context)
    universe_name = resolve_universe(_game_name(context))
    if universe_name == ARMA_UNIVERSE:
        pool = (list(WINTER_HEADLINES) if is_winter(context) else []) + list(HEADLINE_BANK)
    else:
        pool = [(str(par[0]), str(par[1])) for par in _gameplay_bank(universe_name, "manchetes")]
    lines = []
    for line1, line2 in pool:
        if "{MAPA}" in line1 + line2 and not name:
            continue
        lines.append((line1.replace("{MAPA}", name), line2.replace("{MAPA}", name)))
    return lines


def pick_fallback(
    seed_key: str, avoid: Sequence[dict] = (), context: dict | None = None
) -> dict[str, str]:
    """Deterministic action + headline from the bank, avoiding recent ones."""
    used_scenes = {_fold(str(row.get("cena", ""))) for row in avoid}
    used_headlines = {headline_key(row) for row in avoid}
    headlines = _headlines(context)
    scenes = _scene_pool(_game_name(context))
    digest = _digest(seed_key)
    choice: dict[str, str] = {}
    for bump in range(len(scenes) * len(headlines)):
        n = digest + bump * 7919
        mood, scene = scenes[n % len(scenes)]
        line1, line2 = headlines[(n // len(scenes)) % len(headlines)]
        choice = {
            "cena": scene,
            "clima": mood,
            "linha1": line1,
            "linha2": line2,
            "linha3": SEAL_TEXT,
        }
        if _fold(scene) not in used_scenes and headline_key(choice) not in used_headlines:
            return choice
    return choice


def _rotate(options: Sequence[str], recent: Sequence[str], n: int) -> str:
    fresh = [opt for opt in options if opt not in set(recent)]
    if not fresh:  # all used lately: anything but the latest one
        fresh = [opt for opt in options if not recent or opt != recent[-1]] or list(options)
    return fresh[n % len(fresh)]


def weapon_ids(universe: dict | None = None) -> list[str]:
    return [f"A{i}" for i in range(1, len((universe or load_universe())["armas"]) + 1)]


def pick_style(seed_key: str, avoid: Sequence[dict] = ()) -> dict[str, str]:
    """Layout, typography, seal and rifle variant that differ from the recent covers."""
    digest = _digest(f"style:{seed_key}")
    layout = _rotate(
        list(LAYOUTS), [str(row.get("layout")) for row in avoid if row.get("layout")], digest
    )
    tipo = _rotate(
        list(TYPE_STYLES), [str(row.get("tipo")) for row in avoid if row.get("tipo")], digest // 7
    )
    arma = _rotate(
        weapon_ids(), [str(row.get("arma")) for row in avoid if row.get("arma")], digest // 343
    )
    return {
        "layout": layout,
        "tipo": tipo,
        "selo": SEALS[(digest // 49) % len(SEALS)],
        "arma": arma,
    }


def _cap(text: Any) -> str:
    cleaned = str(text).strip()
    return cleaned[:1].upper() + cleaned[1:]


def _landmark(context: dict | None, universe: dict, seed: int) -> str:
    marcos = universe["marcos"]
    key = _fold(str((context or {}).get("map") or ""))
    options = (
        next((v for k, v in marcos.items() if k != "padrao" and k in key), None)
        or marcos.get("padrao")
        or []
    )
    return str(options[seed % len(options)]) if options else ""


def nvg_position(universe: dict | None, seed_key: str = "") -> str:
    """``abaixado`` or ``rebatido`` for the GPNVG-18 goggles (spec 017).

    ``variar`` alternates deterministically by ``seed_key`` (even digest = ``abaixado``). Any
    other or missing value falls back to ``rebatido``, the position used before spec 017.
    """
    nvg = (universe or load_universe()).get("nvg") or {}
    position = str(nvg.get("posicao") or "").strip().lower()
    if position == "variar":
        return "abaixado" if _digest(seed_key) % 2 == 0 else "rebatido"
    return position if position in ("abaixado", "rebatido") else "rebatido"


def build_epic_prompt(
    copy: dict[str, str],
    context: dict | None = None,
    *,
    with_reference: bool = False,
    footer: str | None = None,
    universe: dict | None = None,
    own_image: str | None = None,
    kind: str = "live",
    with_nvg_reference: bool = False,
    game: str | None = None,
    style: str | None = None,
) -> str:
    """Full Portuguese prompt; ``with_reference`` adds the lines about reference images.

    ``style`` (spec 018, T13): ``None`` is the approved prompt, unchanged; ``estudo_018`` is the
    daytime single-soldier cover of the study (Arma Reforger only, 16:9 only).

    ``game`` (spec 018) picks the universe: Arma Reforger keeps the soldier, the GPNVG-18 and
    the ARMA REFORGER mark; other games get their own gameplay universe (no soldier, no
    weapon, no GPNVG-18) and unknown games a neutral one. Default: the context game or the
    channel profile game, which is Arma Reforger.

    ``with_nvg_reference``: an image with the GPNVG-18 reference sheet is attached, so the
    prompt tells the generator to copy the goggles' shape from it (spec 017).

    ``kind``: ``live`` (default, "AO VIVO" seal), ``video`` (seal "GAMEPLAY") or
    ``short`` (seal "SHORT", vertical 9:16). Only ``live`` may mention "AO VIVO".
    """
    if kind not in KINDS:
        raise ValueError(f"unknown cover kind: {kind}")
    if style is not None and style not in ESTILOS:
        raise ValueError(f"unknown cover style: {style}")
    context = context or {}
    profile = load_channel_profile()
    footer = footer or profile.signature_upper
    game_name = str(game or context.get("game") or profile.game)
    platform_name = str(context.get("platform") or profile.platform)
    universe_name = resolve_universe(game_name)
    if style is not None and universe_name != ARMA_UNIVERSE:
        raise ValueError(f"cover style {style} exists only for {ARMA_UNIVERSE}")
    if universe_name != ARMA_UNIVERSE:
        return _gameplay_prompt(
            copy,
            context,
            universe_name,
            game_name=game_name,
            platform_name=platform_name,
            footer=footer,
            kind=kind,
            with_reference=with_reference,
            own_image=own_image,
        )
    universe = universe or load_universe()
    if style == ESTUDO:
        return _estudo_prompt(
            copy,
            context,
            universe,
            game_name=game_name,
            platform_name=platform_name,
            kind=kind,
            with_reference=with_reference,
            own_image=own_image,
            with_nvg_reference=with_nvg_reference,
        )
    layout = LAYOUTS[copy.get("layout") or "L1"]
    tipo = TYPE_STYLES[copy.get("tipo") or "T1"]
    selo = copy.get("selo") or SEALS[0]
    if kind == "live":
        seal_text = copy["linha3"]
        noun = "da live"
    else:
        seal_text = KIND_SEALS[kind]
        noun = "do vídeo" if kind == "video" else "do Short"
        if "AO VIVO" in f"{copy.get('linha1', '')} {copy.get('linha2', '')}".upper():
            raise ValueError("AO VIVO só pode aparecer na capa de live")
    texto_position = layout["texto"]
    if kind == "short":
        texto_position = (
            "em duas linhas no terço superior da imagem, empilhadas, sem cobrir o rosto nem a arma"
        )
    seed = _digest(copy["cena"])
    foreground = universe["primeiro_plano"][seed % len(universe["primeiro_plano"])]
    if copy.get("layout") == "L5":
        foreground = "um veículo militar enquadrando a lateral esquerda"
    landmark = _landmark(context, universe, seed // 3)
    weather = universe["climas"][copy["clima"]]
    where = biome(context)
    if where == "inverno":
        weather = f"{weather}; {universe['inverno']}"
    weapons = universe["armas"]
    ids = weapon_ids(universe)
    weapon = (
        weapons[ids.index(copy["arma"])]
        if copy.get("arma") in ids
        else weapons[seed % len(weapons)]
    )
    operator = "; ".join(
        _cap(part)
        for part in (
            universe["operador"],
            universe["camuflagem"][where],
            universe["botas"][where],
            universe["equipamento"],
        )
    )
    weapon_line = f"Arma: {weapon}; {universe['empunhadura']}"
    nvg = universe.get("nvg") or {}
    nvg_text = nvg.get(f"prompt_{nvg_position(universe, copy.get('cena', ''))}")
    nvg_block = ""
    if nvg_text:
        nvg_block = f"\n\nÓCULOS DE VISÃO NOTURNA (modelo exato, siga a forma): {nvg_text}."
        if with_nvg_reference and nvg.get("prompt_com_referencia"):
            nvg_block += f" {nvg['prompt_com_referencia']}."
    posture = universe.get("postura_cabeca")
    posture_line = f" {_cap(posture)}." if posture else ""
    facts = []
    if context.get("map"):
        facts.append(f"mapa {context['map']}")
    if context.get("scenario"):
        facts.append(f"cenário confirmado {noun}: {context['scenario']}")
    place = f"\n- Fatos {noun} (a cena deve refletir): {'; '.join(facts)}." if facts else ""
    reference = (
        "\nNo mesmo estilo visual das imagens de referência (linguagem gráfica, tipografia e posição dos logos), "
        "mas com uma cena NOVA, sem copiar a cena delas."
        if with_reference
        else ""
    )
    if own_image:
        reference += (
            f"\nBASE OBRIGATÓRIA: use a imagem anexada ({own_image}) como base da capa. Mantenha o personagem, "
            "o traço, o estilo e as cores principais dela; adapte a cena, o mapa, o clima e o texto de hoje "
            "descritos abaixo. Não copie a imagem igual: ela é o ponto de partida."
        )
    forbidden = ", ".join(universe["proibido"])
    signature = str(universe["assinatura"]).replace("{assinatura}", footer)
    if kind == "short":
        head = f"Capa vertical 9:16 de YouTube Short de {game_name} no {platform_name}: fotorrealista e cinematográfica, estilo filme de guerra."
        composition = f"{layout['cena']}, enquadramento vertical 9:16"
    else:
        what = "uma live" if kind == "live" else "um vídeo"
        head = f"Thumbnail de YouTube 16:9 (1280x720) para {what} de {game_name} no {platform_name}: fotorrealista e cinematográfica, estilo filme de guerra."
        composition = layout["cena"]
    return f"""{head}{reference}

COMPOSIÇÃO: {composition}.

OPERADOR: {operator}. {weapon_line}. {_cap(universe["anatomia"])}.{posture_line}{nvg_block}

CENA EM CAMADAS (uma história só, tudo ligado à mesma batalha):
- Primeiro plano: {foreground}.
- Plano médio (ação): {copy["cena"]}; {universe["esquadrao"]}; {_by_biome(universe, "inimigo", where)}.
- Fundo: {landmark}.
- Ambiente: {_by_biome(universe, "ambiente", where)}.{place}
- Escala: {universe["escala"]}.
- Hora e clima: {weather}.
- Luz: {universe["luz"]}.

TEXTO (renderize EXATAMENTE estas palavras, em maiúsculas, sem nenhum outro texto), tipografia: {tipo}, só branco ou a cor do material da letra, {texto_position}:
- linha pequena de abertura: "{copy["linha1"]}"
- palavra principal ENORME: "{copy["linha2"]}"
- selo pequeno, {selo}: "{seal_text}"

MARCA: {_brand(universe, platform_name)}.
RODAPÉ: {signature}.

NÃO inclua: {forbidden}."""


def _estudo_prompt(
    copy: dict[str, str],
    context: dict,
    universe: dict,
    *,
    game_name: str,
    platform_name: str,
    kind: str,
    with_reference: bool,
    own_image: str | None,
    with_nvg_reference: bool,
) -> str:
    """Prompt of the ``estudo_018`` style (spec 018, T13): daytime, one soldier, short letreiro.

    No seal, no brand bar and no channel name. The GPNVG-18 always uses ``nvg.prompt_abaixado``
    (raised, as on the owner's sheet); the reference sheet, when attached, only copies its shape.
    """
    if kind == "short":
        raise ValueError("estilo estudo_018 é só para capa 16:9 (live ou vídeo)")
    style = universe["estilos"][ESTUDO]
    what = "uma live" if kind == "live" else "um vídeo"
    noun = "da live" if kind == "live" else "do vídeo"
    letreiro = str(copy.get("linha2") or "").strip().upper()
    if not letreiro:
        raise ValueError("estudo_018 precisa do letreiro (linha2)")
    seed = _digest(copy["cena"])
    where = biome(context)
    landmark = _landmark(context, universe, seed // 3)
    weapons = universe["armas"]
    ids = weapon_ids(universe)
    weapon = (
        weapons[ids.index(copy["arma"])]
        if copy.get("arma") in ids
        else weapons[seed % len(weapons)]
    )
    operator = "; ".join(
        _cap(part)
        for part in (
            universe["operador"],
            universe["camuflagem"][where],
            universe["botas"][where],
            universe["equipamento"],
        )
    )
    nvg = universe.get("nvg") or {}
    nvg_block = ""
    # The flipped-up position made Codex draw four upright tubes ("candles") on 2026-12-11; the
    # lowered position is the one generators draw right, so the study style uses it too.
    if nvg.get("prompt_abaixado"):
        nvg_block = (
            f"\n\nÓCULOS DE VISÃO NOTURNA (modelo exato, abaixado na frente dos olhos, igual à ficha): "
            f"{nvg['prompt_abaixado']}. NUNCA rebatido para cima, NUNCA tubos em pé sobre o capacete."
        )
        if with_nvg_reference and nvg.get("prompt_com_referencia"):
            nvg_block += f" {nvg['prompt_com_referencia']}."
    posture = universe.get("postura_cabeca")
    posture_line = f" {_cap(posture)}." if posture else ""
    facts = []
    if context.get("map"):
        facts.append(f"mapa {context['map']}")
    if context.get("scenario"):
        facts.append(f"cenário confirmado {noun}: {context['scenario']}")
    place = f"\n- Fatos {noun} (a cena deve refletir): {'; '.join(facts)}." if facts else ""
    winter = f"\n- Inverno: {universe['inverno']}." if where == "inverno" else ""
    reference = (
        "\nNo mesmo estilo visual das imagens de referência (linguagem gráfica, tipografia e posição dos logos), "
        "mas com uma cena NOVA, sem copiar a cena delas."
        if with_reference
        else ""
    )
    if own_image:
        reference += (
            f"\nBASE OBRIGATÓRIA: use a imagem anexada ({own_image}) como base da capa. Mantenha o personagem, "
            "o traço, o estilo e as cores principais dela; adapte a cena, o mapa e o texto de hoje "
            "descritos abaixo. Não copie a imagem igual: ela é o ponto de partida."
        )
    marca = str(style["marca"]).replace("{plataforma}", platform_name.upper())
    forbidden = ", ".join([*universe["proibido"], *style["proibido"]])
    return f"""Thumbnail de YouTube 16:9 (1280x720) para {what} de {game_name} no {platform_name}: fotorrealista, estilo filme de guerra, cena de DIA, com brilho alto e contraste forte.{reference}

COMPOSIÇÃO: {style["composicao"]}.

OPERADOR: {operator}. Arma: {weapon}; {universe["empunhadura"]}. {_cap(universe["anatomia"])}.{posture_line}{nvg_block}

CENA (uma história só, ligada ao papel do soldado):
- Papel e ação: {copy["cena"]}.
- Fundo: {landmark}; {style["figuras_fundo"]}.
- Ambiente: {_by_biome(universe, "ambiente", where)}.{winter}{place}
- Detalhe: {style["detalhe"]}.
- Luz: {style["luz"]}.

TEXTO (renderize EXATAMENTE estas palavras, em maiúsculas, sem nenhum outro texto), tipografia: {_cap(TYPE_STYLES["T5"])}, {style["letreiro"]}:
- letreiro: "{letreiro}"

MARCA: {marca}.

NÃO inclua: {forbidden}."""


def _gameplay_prompt(
    copy: dict[str, str],
    context: dict,
    universe_name: str,
    *,
    game_name: str,
    platform_name: str,
    footer: str,
    kind: str,
    with_reference: bool,
    own_image: str | None,
) -> str:
    """Prompt of a non-Arma game (spec 018): gameplay universe only, no soldier, weapon or NVG."""
    block = load_gameplay_universe(universe_name)
    layout = LAYOUTS[copy.get("layout") or "L1"]
    tipo_key = copy.get("tipo") or "T1"
    if tipo_key == "T4":  # the military stencil does not fit a racing cover
        tipo_key = "T2"
    tipo = TYPE_STYLES[tipo_key]
    selo = copy.get("selo") or SEALS[0]
    if kind == "live":
        seal_text = copy["linha3"]
        noun = "da live"
    else:
        seal_text = KIND_SEALS[kind]
        noun = "do vídeo" if kind == "video" else "do Short"
        if "AO VIVO" in f"{copy.get('linha1', '')} {copy.get('linha2', '')}".upper():
            raise ValueError("AO VIVO só pode aparecer na capa de live")
    texto_position = layout["texto"]
    if kind == "short":
        texto_position = (
            "em duas linhas no terço superior da imagem, empilhadas, sem cobrir o rosto nem a arma"
        )
    seed = _digest(copy["cena"])
    foreground = block["primeiro_plano"][seed % len(block["primeiro_plano"])]
    climas = block["climas"]
    weather = str(climas.get(copy.get("clima")) or next(iter(climas.values())))
    facts = []
    if context.get("map"):
        facts.append(f"mapa {context['map']}")
    if context.get("scenario"):
        facts.append(f"cenário confirmado {noun}: {context['scenario']}")
    place = f"\n- Fatos {noun} (a cena deve refletir): {'; '.join(facts)}." if facts else ""
    reference = (
        "\nNo mesmo estilo visual das imagens de referência (linguagem gráfica, tipografia e posição dos logos), "
        "mas com uma cena NOVA, sem copiar a cena delas."
        if with_reference
        else ""
    )
    if own_image:
        reference += (
            f"\nBASE OBRIGATÓRIA: use a imagem anexada ({own_image}) como base da capa. Mantenha o estilo, "
            "as cores principais e o personagem dela (se houver); adapte a cena, o mapa, o clima e o texto de hoje "
            "descritos abaixo. Não copie a imagem igual: ela é o ponto de partida."
        )
    head_game = f"{game_name} no {platform_name}"
    if kind == "short":
        head = f"Capa vertical 9:16 de YouTube Short de {head_game}: fotorrealista e cinematográfica, fotografia de gameplay."
        composition = f"{block['composicao']}, enquadramento vertical 9:16"
    else:
        what = "uma live" if kind == "live" else "um vídeo"
        head = f"Thumbnail de YouTube 16:9 (1280x720) para {what} de {head_game}: fotorrealista e cinematográfica, fotografia de gameplay."
        composition = str(block["composicao"])
    marca = (
        str(block["marca"])
        .replace("{plataforma}", platform_name)
        .replace("{jogo}", game_name.upper())
    )
    signature = str(block["assinatura"]).replace("{assinatura}", footer)
    forbidden = ", ".join(block["proibido"])
    return f"""{head}{reference}

COMPOSIÇÃO: {composition}.

PROTAGONISTA: {_cap(block["protagonista"])}. {_cap(block["acao"])}.

CENA EM CAMADAS (uma história só, tudo ligado à mesma ação):
- Primeiro plano: {foreground}.
- Plano médio (ação): {copy["cena"]}.
- Ambiente: {block["ambiente"]}.{place}
- Escala: {block["escala"]}.
- Hora e clima: {weather}.
- Luz: {block["luz"]}.

TEXTO (renderize EXATAMENTE estas palavras, em maiúsculas, sem nenhum outro texto), tipografia: {tipo}, só branco ou a cor do material da letra, {texto_position}:
- linha pequena de abertura: "{copy["linha1"]}"
- palavra principal ENORME: "{copy["linha2"]}"
- selo pequeno, {selo}: "{seal_text}"

MARCA: {marca}.
RODAPÉ: {signature}.

NÃO inclua: {forbidden}."""


_SYSTEM = (
    "Você é diretor de arte de thumbnails de live de Arma Reforger (PT-BR). Responda SOMENTE com um objeto JSON "
    "com as chaves cena, clima, linha1, linha2, linha3, sem explicação."
)


def _system_for(game: str, universe_name: str) -> str:
    """System text of the copy: the Arma one (unchanged) or the game's art director (spec 018)."""
    if universe_name == ARMA_UNIVERSE:
        return _SYSTEM
    return (
        f"Você é diretor de arte de thumbnails de live de {game} (PT-BR). Responda SOMENTE com um objeto JSON "
        "com as chaves cena, clima, linha1, linha2, linha3, sem explicação."
    )


def _gameplay_instruction(
    game: str, universe_name: str, context: dict, avoid: Sequence[dict]
) -> str:
    """Copy request of a non-Arma game: its moods and its own scene example, no soldiers."""
    climas = ", ".join(load_gameplay_universe(universe_name)["climas"])
    example = _scene_pool(game)[0][1]
    recent = "; ".join(
        f"{row.get('linha1', '')} {row.get('linha2', '')} | cena: {str(row.get('cena', ''))[:60]}"
        for row in avoid[:5]
    )
    facts = {k: context.get(k) for k in ("map", "scenario", "campaign", "hook") if context.get(k)}
    return (
        "Escreva a ação e a headline da thumbnail de hoje.\n"
        f"Fatos confirmados da live (não invente outros; a cena deve refletir o mapa e o cenário): "
        f"{json.dumps(facts, ensure_ascii=False) or '{}'}\n"
        f"Capas recentes a NÃO repetir (cena e headline): {recent or 'nenhuma'}\n"
        f"clima: um de [{climas}].\n"
        f"cena: uma frase com a AÇÃO central de {game} em foco (exemplo de tom: {example}), com um "
        "destaque claro, sem texto, sem placas legíveis, sem sangue, sem nomes de grupos reais.\n"
        "linha1: abertura pequena, até 3 palavras. linha2: a palavra principal, 1 ou 2 palavras (o mapa, "
        "o carro ou o gancho). linha3: AO VIVO. Tudo em maiúsculas, em português do Brasil, gancho, "
        "pergunta ou convite. Nunca afirme vitória, derrota ou resultado."
    )


def _instruction(context: dict, avoid: Sequence[dict]) -> str:
    game = _game_name(context)
    universe_name = resolve_universe(game)
    if universe_name != ARMA_UNIVERSE:
        return _gameplay_instruction(game, universe_name, context, avoid)
    climas = ", ".join(load_universe()["climas"])
    recent = "; ".join(
        f"{row.get('linha1', '')} {row.get('linha2', '')} | cena: {str(row.get('cena', ''))[:60]}"
        for row in avoid[:5]
    )
    facts = {k: context.get(k) for k in ("map", "scenario", "campaign", "hook") if context.get(k)}
    return (
        "Escreva a ação e a headline da thumbnail de hoje.\n"
        f"Fatos confirmados da live (não invente outros; a cena deve refletir o mapa e o cenário): "
        f"{json.dumps(facts, ensure_ascii=False) or '{}'}\n"
        f"Capas recentes a NÃO repetir (cena e headline): {recent or 'nenhuma'}\n"
        f"clima: um de [{climas}].\n"
        "cena: uma frase com a AÇÃO do plano médio, em escala de guerra total (esquadrão contra muitos inimigos "
        "genéricos, blindados, helicópteros, morteiros), sem o operador principal, sem texto, sem gesto para a "
        "câmera, sem sangue, sem nomes de grupos reais.\n"
        "linha1: abertura pequena, até 5 palavras (ex.: O ESQUADRÃO VOLTA PRA). linha2: a palavra principal enorme, "
        "1 ou 2 palavras (o mapa ou o gancho). linha3: AO VIVO. Tudo em maiúsculas, em português do Brasil, gancho, "
        "pergunta ou convite. Nunca afirme vitória, morte ou resultado."
    )


def _parse_json(response: Any) -> Any:
    if not isinstance(response, dict):
        return None
    if isinstance(response.get("json"), dict):
        return response["json"]
    text = response.get("text")
    if not isinstance(text, str):
        return None
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


async def write_daily_copy(
    llm: Any,
    context: dict,
    avoid: Sequence[dict],
    *,
    seed_key: str,
) -> tuple[dict[str, str], str, str | None]:
    """Action + headline + style of the day.

    Returns ``(copy, source, reason)``: source is ``llm`` or ``bank``; ``reason`` says
    why the bank was used (``None`` when the LLM copy was accepted).
    """
    reason: str | None = "text LLM unavailable"
    copy: dict[str, str] | None = None
    game = _game_name(context)
    universe_name = resolve_universe(game)
    if llm is not None:
        try:
            response = await llm.generate(
                _instruction(context, avoid),
                metadata={"system": _system_for(game, universe_name), "max_tokens": 500},
            )
            candidate = validate_copy(_parse_json(response), game)
            used = {headline_key(row) for row in avoid} | {
                _fold(str(row.get("cena", ""))) for row in avoid
            }
            if headline_key(candidate) in used or _fold(candidate["cena"]) in used:
                reason = "LLM repeated a recent cover"
            else:
                copy, reason = candidate, None
        except EpicCopyError as exc:
            reason = f"LLM copy invalid: {exc}"
        except Exception as exc:  # LLM failure never breaks the preparation
            reason = f"LLM failed: {type(exc).__name__}: {str(exc)[:120]}"
    source = "llm" if copy is not None else "bank"
    if copy is None:
        copy = pick_fallback(seed_key, avoid, context)
    style = pick_style(seed_key, avoid)
    return {**style, **copy, "selo": style["selo"]}, source, reason
