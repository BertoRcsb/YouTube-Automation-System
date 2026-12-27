"""Resolve explicit uncertainty before inherited daily context becomes a factual claim."""

from __future__ import annotations

import re
import unicodedata


def _fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)
    )


# Require explicit uncertainty and a named context field within the same clause.
_UNCERTAIN = re.compile(
    r"\b(?:nao\s+(?:(?:esta[o]?|foi|foram)\s+)?(?:confirmad\w*|definid\w*|informad\w*|sabemos)"
    r"|sem\s+(?:confirmacao|definicao)|a\s+(?:confirmar|definir)"
    r"|pendente\w*|desconhecid\w*|indefinid\w*)\b"
)
_FIELDS = {
    "map_pending": re.compile(r"\bmapa(?:s)?\b"),
    "campaign_pending": re.compile(r"\b(?:missao|missoes|objetivo(?:s)?|campanha(?:s)?)\b"),
    "mode_pending": re.compile(r"\bmodo(?:s)?\b"),
}


_PREDICATED = re.compile(
    r"\b(?:confirmad\w*|definid\w*|informad\w*|pendente\w*|desconhecid\w*|indefinid\w*)\b"
)
# Explicit textual map identification only. It must agree with the current
# structured map, or be treated as unresolved rather than parsing a free-text
# place name into a factual field. Generic "mapa do dia" is not an identification.
_NAMED_MAP = re.compile(
    r"^\s*(?:o\s+)?mapa\s+(?:de\s+)?([a-z0-9][a-z0-9' -]{0,60}?)"
    r"\s+(?:(?:esta|foi)\s+)?(?:confirmado|definido)\b"
)
_GENERIC_MAP = {"do dia", "hoje", "de hoje", "atual", "desta live", "da live"}


def _has_predicate(text: str) -> bool:
    folded = _fold(text)
    return bool(_PREDICATED.search(folded) or _UNCERTAIN.search(folded))


def _clauses(scenario: str) -> list[str]:
    """Split separate predicates, not coordinated subjects of one predicate."""
    result = []
    for clause in re.split(r";|\n|(?<=[.!?])\s+", scenario):
        parts = re.split(
            r"(,\s*|\s+(?:e|mas)\s+)(?=(?:[oa]\s+)?(?:mapa|miss[aã]o|objetivo|campanha|modo)\b)",
            clause,
            flags=re.IGNORECASE,
        )
        current = parts[0]
        for i in range(1, len(parts), 2):
            delimiter, part = parts[i : i + 2]
            if _has_predicate(current) and _has_predicate("".join(parts[i + 1 :])):
                result.append(current)
                current = part
            else:
                # "mapa e missão não definidos" shares one predicate;
                # "mapa confirmado e missão não definida" does not.
                current += delimiter + part
        result.append(current)
    return result


def _scenario_parts(
    scenario: str, *, structured_map: str | None
) -> tuple[str | None, dict[str, bool], str | None]:
    """Keep confirmed independent clauses; preserve uncertainty as an owner note."""
    clauses = _clauses(scenario)
    facts: list[str] = []
    pending: dict[str, bool] = {}
    notes: list[str] = []
    for part in clauses:
        clause = part.strip()
        if not clause:
            continue
        folded = _fold(clause)
        fields = {
            key: True
            for key, pattern in _FIELDS.items()
            if _UNCERTAIN.search(folded) and pattern.search(folded)
        }
        if not fields and (claim := _NAMED_MAP.match(folded)):
            name = claim[1].strip()
            if name not in _GENERIC_MAP and name != _fold(structured_map or ""):
                fields["map_pending"] = True
        if fields:
            pending.update(fields)
            notes.append(clause)
        else:
            facts.append(clause)
    return "; ".join(facts) or None, pending, "; ".join(notes) or None


def apply_context_updates(context: dict, updates: dict) -> None:
    """Merge current owner input with precedence over stale session continuity."""
    current = {key: value for key, value in updates.items() if value is not None}
    if isinstance(current.get("scenario"), str):
        facts, pending, note = _scenario_parts(
            current["scenario"], structured_map=current.get("map") or context.get("map")
        )
        if note:
            current["scenario"] = facts
            current["scenario_uncertainty"] = note
            for key, value in pending.items():
                current.setdefault(key, value)
        else:
            context.pop("scenario_uncertainty", None)
    for field, flag in (
        ("map", "map_pending"),
        ("campaign", "campaign_pending"),
        ("mode", "mode_pending"),
    ):
        if current.get(field):
            current[flag] = False
    if (
        current.get("game")
        and context.get("game")
        and current["game"].casefold() != context["game"].casefold()
    ):
        context.update(
            map=None,
            map_pending=False,
            server=None,
            hook=None,
            reset=False,
            campaign=None,
            campaign_pending=False,
            mode=None,
            mode_pending=False,
        )
    if current.get("map_pending"):
        context.update(map=None, hook=None, reset=False, server=None)
    elif current.get("map") and current["map"] != context.get("map"):
        context.update(hook=None, reset=False, map_pending=False)
    if current.get("campaign_pending"):
        context.update(campaign=None, hook=None)
    if current.get("mode_pending"):
        context.update(mode=None)
    if any(current.get(flag) for flag in _FIELDS):
        # Free-text facts can describe yesterday's operation; never re-use
        # them just because a new context has no confirmed objective.
        context.update(hook=None, description_details=None, scenario=None)
    if current.get("reset"):
        context["hook"] = None
    context.update(current)
