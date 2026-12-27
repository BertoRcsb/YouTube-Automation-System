"""Human live titles from confirmed facts and the channel's own winning shapes (spec 002 RF-04).

No paid AI: candidates are built only from confirmed context (hook, scenario,
campaign, map, server) and ranked by the median views each title *shape* got
on the channel's own past lives. A gate rejects the bare series template, titles
that repeat recent lives and titles that promise a mode the session does not have.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Iterable
from difflib import SequenceMatcher

TITLE_LIMIT = 100
SIMILARITY_LIMIT = 0.85
RECENT_LIVES = 5

HOOK_FIRST = "hook_first"
GAME_FIRST = "game_first"


def _clean(value: object) -> str:
    return " ".join(str(value or "").split())


def _fold(value: str) -> str:
    return _clean(value).casefold()


def _short_clause(text: str, limit: int = 48) -> str:
    """First clause of a confirmed sentence, never cut mid-word."""
    clause = re.split(r"[.;:!]|,\s", _clean(text), maxsplit=1)[0].strip()
    if "?" in clause:  # a question hook keeps its question mark
        clause = clause[: clause.index("?") + 1]
    if len(clause) <= limit:
        return clause
    return clause[:limit].rsplit(" ", 1)[0]


def is_live_title(title: str) -> bool:
    folded = _fold(title)
    return "ao vivo" in folded and "#shorts" not in folded


def title_shape(title: str, game: str) -> str:
    return GAME_FIRST if _fold(title).startswith(_fold(game)) else HOOK_FIRST


def shape_ranking(own_history: Iterable[dict], game: str) -> list[str]:
    """Order shapes by the median views of the channel's own live titles."""
    views: dict[str, list[float]] = {HOOK_FIRST: [], GAME_FIRST: []}
    for row in own_history:
        if not isinstance(row, dict):
            continue
        title = _clean(row.get("title"))
        if not title or not is_live_title(title) or _fold(game) not in _fold(title):
            continue
        try:
            views[title_shape(title, game)].append(float(row.get("views") or ""))
        except (TypeError, ValueError):
            continue
    measured = {shape: statistics.median(rows) for shape, rows in views.items() if rows}
    # Without own evidence, hook-first (the human, specific opener) goes first.
    default = {HOOK_FIRST: 1.0, GAME_FIRST: 0.0}
    return sorted(views, key=lambda shape: -measured.get(shape, default[shape]))


def recent_live_titles(own_history: Iterable[dict], limit: int = RECENT_LIVES) -> list[str]:
    rows = [
        row
        for row in own_history
        if isinstance(row, dict)
        and (
            is_live_title(_clean(row.get("title")))
            or row.get("source") in {"CHANNEL_HISTORY_LIVE", "HISTORICAL_INVENTORY_2026-12-25"}
        )
    ]
    rows.sort(key=lambda row: str(row.get("published_at") or ""), reverse=True)
    return [_clean(row["title"]) for row in rows[:limit]]


def _differentiator(context: dict) -> tuple[str, str]:
    for field in ("hook", "scenario", "campaign"):
        if value := _short_clause(context.get(field) or ""):
            return value, field
    if map_name := _clean(context.get("map")):
        return map_name, "map"
    return "", ""


_BOILERPLATE = frozenset(
    {"ps5", "ps4", "pc", "xbox", "ao", "vivo", "live", "no", "na", "com", "o", "a"}
)


def _distinctive(title: str, game: str) -> str:
    """The part of a title that differs between lives (series boilerplate removed)."""
    noise = _BOILERPLATE | set(_fold(game).split())
    return " ".join(word for word in re.findall(r"\w+", _fold(title)) if word not in noise)


def gate(title: str, *, game: str, map_name: str, mode: str, recent: Iterable[str]) -> list[str]:
    """Return the reasons a title is rejected (empty list = approved)."""
    reasons = []
    folded = _fold(title)
    if not title or len(title) > TITLE_LIMIT:
        reasons.append("tamanho")
    if _fold(game) not in folded:
        reasons.append("sem o jogo")
    bare = re.sub(r"[^\w\s|]", "", folded).strip()
    series_prefix = f"{_fold(game)} "
    if "|" in bare:
        tail = bare.split("|", 1)[1].strip()
        if bare.startswith(series_prefix) and (not tail or (map_name and tail == _fold(map_name))):
            reasons.append("template sem diferencial")
    if re.search(r"\bpve\b", mode.casefold()) and re.search(r"\bpvp\b", folded):
        reasons.append("promete PvP numa sessão PvE")
    mine = _distinctive(title, game)
    for previous in recent:
        if SequenceMatcher(None, mine, _distinctive(previous, game)).ratio() >= SIMILARITY_LIMIT:
            reasons.append("repete live recente")
            break
    return reasons


def build_live_title(
    *,
    context: dict,
    display_game: str,
    platform: str,
    series_patterns: list[str],
    own_history: list[dict],
    editorial_questions: bool = False,
) -> dict:
    """Pick the best approved title; fall back to the series pattern with a warning."""
    diff, diff_source = _differentiator(context)
    server = _clean(context.get("server"))
    map_name = _clean(context.get("map"))
    mode = _clean(context.get("mode"))
    game_platform = " ".join(part for part in (display_game, platform) if part)
    game_on = f"{display_game} no {platform}" if platform else display_game
    candidates: dict[str, list[str]] = {HOOK_FIRST: [], GAME_FIRST: []}
    question_titles: set[str] = set()
    if editorial_questions:
        noise = set(
            re.findall(
                r"\w+",
                _fold(
                    " ".join(
                        (
                            display_game,
                            platform,
                            server,
                            mode,
                            "com o a do de no na live ao vivo j4ckass hardcore",
                        )
                    )
                ),
            )
        )
        generic = not diff or set(re.findall(r"\w+", _fold(diff))).issubset(noise)
        if generic or diff_source == "map":
            subject = f" em {map_name}" if map_name else ""
            pve = bool(re.search(r"\bpve\b", mode.casefold()))
            pvp = bool(re.search(r"\bpvp\b", mode.casefold()))
            mode_label = " no PvE" if pve else (" no PvP" if pvp else "")
            if not subject:
                subject = mode_label
            hooks = [
                f"Qual decisão faz a diferença{subject}?",
                f"Como o esquadrão encontra o ritmo{subject}?",
                f"O que muda quando a equipe decide junto{subject}?",
            ]
            # These question hooks describe a topic, not a claimed map,
            # event, result or promise. No known mode/map means provisional.
            for hook in hooks:
                title = f"{hook} | {game_platform} AO VIVO"
                question_titles.add(title)
                candidates[HOOK_FIRST].append(title)
            if generic:
                diff = ""
    if diff and diff_source != "map":
        hook = diff if diff.isupper() else diff[:1].upper() + diff[1:]
        candidates[HOOK_FIRST].append(f"{hook} | {game_platform} AO VIVO")
        if server:
            candidates[HOOK_FIRST].append(f"{hook} com o {server} | {game_on} ao vivo")
    elif map_name:
        candidates[HOOK_FIRST].append(
            f"Em {map_name} com o {server} | {game_on} ao vivo"
            if server
            else f"Ao vivo em {map_name} | {game_platform}"
        )
    for pattern in series_patterns:
        if diff:
            try:
                candidates[GAME_FIRST].append(
                    str(pattern).format(
                        game=display_game,
                        platform=platform,
                        hook=diff,
                        context=map_name,
                        server=server,
                    )
                )
            except (KeyError, ValueError):
                continue
    recent = recent_live_titles(own_history)
    ranking = (
        [HOOK_FIRST, GAME_FIRST] if question_titles else shape_ranking(own_history, display_game)
    )
    rejected: list[dict] = []
    for shape in ranking:
        for title in candidates[shape]:
            title = _clean(title)
            reasons = gate(title, game=display_game, map_name=map_name, mode=mode, recent=recent)
            if not reasons:
                return {
                    "title": title,
                    "title_source": "editorial_question"
                    if title in question_titles
                    else "own_shapes",
                    "title_shape": shape,
                    "title_gate": bool(mode or map_name) if title in question_titles else True,
                    "title_rejected": rejected,
                }
            rejected.append({"title": title, "reasons": reasons})
    fallback = _clean(f"{game_platform} AO VIVO" + (f" | {diff}" if diff else ""))
    return {
        "title": fallback[:TITLE_LIMIT],
        "title_source": "template",
        "title_shape": GAME_FIRST,
        "title_gate": False,
        "title_rejected": rejected,
    }


_FIRST_PERSON = re.compile(
    r"\b(eu|me|meu|minha|meus|minhas|nos|nós|nosso|nossa|nossos|nossas|a gente|fui|fiz|vi|tive|"
    r"estou|to|tô|estava|vamos|fomos|fizemos|vimos|tivemos|defendi|perdi|consegui|sobrevivi|"
    r"corri|saí|caí|venci|morri|invadi|assumi|descobri|"
    r"[a-zà-ú]{3,}(?:ei|amos|emos|imos))\b"
)
NICHE_TITLE_LIMIT = 70


def niche_title_check(title: str, *, game: str, kind: str) -> list[str]:
    """Spec 006: how far a derivative title is from the niche leaders' pattern.

    Advisory only (never blocks preparing or publishing): the reasons guide the
    editorial review, which is where the first-person wording is written.
    """
    title = _clean(title)
    folded = _fold(title)
    game_fold = _fold(game)
    reasons = []
    if not _FIRST_PERSON.search(re.sub(r"[^\w\s]", " ", folded)):
        reasons.append("sem primeira pessoa")
    hook = re.sub(r"#\w+", " ", title.rsplit("|", 1)[0] if "|" in title else title)
    if not any(word.isupper() and len(word) >= 4 for word in re.findall(r"[^\W\d_]+", hook)):
        reasons.append("sem palavra em caixa alta")
    if kind.casefold() in {"shorts", "short"}:
        if f"#{re.sub(r'[^a-z0-9]', '', game_fold)}" not in folded:
            reasons.append("sem a hashtag do jogo")
    else:
        if "|" not in title or game_fold not in _fold(title.rsplit("|", 1)[1]):
            reasons.append("sem o jogo no fim")
        if len(title) > NICHE_TITLE_LIMIT:
            reasons.append("mais de 70 caracteres")
    return reasons
