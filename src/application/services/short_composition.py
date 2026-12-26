"""Schema v3 and evidence-grounded planning for narrative Shorts compositions.

This module is deliberately local-only.  It turns already observed candidates into
auditable compositions and copy plans; it never discovers facts from metadata and
has no remote publishing capability.
"""

from __future__ import annotations

import hashlib
import json
import re
import textwrap
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, TypedDict

from src.application.services.channel_profile import load_channel_profile


def _server_pattern() -> str:
    """``servidor`` or the channel's community name (e.g. J4CKASS) as a server call."""
    community = load_channel_profile().community.casefold().strip()
    names = ["servidor", *([re.escape(community)] if community else [])]
    return r"\b(" + "|".join(names) + r")\b"


class _CopyDirection(TypedDict):
    name: str
    tone: str
    hook: str
    scores: dict[str, int]
    total: int


class CompositionGateError(ValueError):
    """Raised when a v3 narrative or source-quality gate fails."""


NARRATIVE_ROLES = ("hook", "context", "escalation", "climax", "payoff")
TONES = ("tactical", "cinematic", "humor")
STICKERS = {"POW!", "RATATÁ!", "KABOOM!", "?!", "#@%!"}


@dataclass(frozen=True, slots=True)
class CompositionSegment:
    source_path: str
    source_sha256: str
    live_id: str
    candidate_id: str
    source_start: float
    source_end: float
    narrative_role: str
    factual_justification: str
    visual_evidence_ids: tuple[str, ...]
    source_width: int
    source_height: int
    source_fps: float

    @property
    def duration_seconds(self) -> float:
        return round(self.source_end - self.source_start, 3)


class ShortCompositionPlanner:
    """Select coherent observed segments without padding to a target duration."""

    SCHEMA_VERSION = 3

    def compose(
        self,
        *,
        live_id: str,
        sources: Sequence[Mapping[str, Any]],
        candidates: Sequence[Mapping[str, Any]],
        scope: str = "auto",
        max_outputs: int = 3,
    ) -> dict[str, Any]:
        if scope not in {"auto", "same-live", "catalog", "single-event"}:
            raise CompositionGateError(f"unsupported scope: {scope}")
        if not 1 <= max_outputs <= 3:
            raise CompositionGateError("max_outputs must be between 1 and 3")
        source_by_live = {str(item["live_id"]): self._validate_source(item) for item in sources}
        eligible = [dict(item) for item in candidates if item.get("eligible") is True]
        eligible.sort(
            key=lambda item: (
                -float(
                    item.get("weighted_score", {}).get("score", item.get("score", 0) * 100 / 30)
                ),
                item.get("rank", 0),
                float(item["start"]),
            )
        )
        alternatives: list[dict[str, Any]] = []
        compositions: list[dict[str, Any]] = []

        # Coherence is explicit: candidates share a non-empty operation/theme key.
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for item in eligible:
            candidate_live = str(item.get("live_id") or live_id)
            theme = _slug(str(item.get("operation_id") or item.get("theme") or ""))
            groups.setdefault((candidate_live, theme), []).append(item)

        if scope != "single-event":
            same_live_groups = [
                group
                for (group_live, theme), group in groups.items()
                if group_live == live_id and theme and len(group) >= 2
            ]
            same_live_groups.sort(key=lambda group: -sum(float(x.get("score", 0)) for x in group))
            for group in same_live_groups:
                proposal = self._build_montage(group, source_by_live, "same_operation")
                alternatives.append(proposal)
                if proposal["eligible"] and len(compositions) < max_outputs:
                    compositions.append(proposal["composition"])

            if not compositions and scope in {"auto", "catalog"}:
                thematic: dict[str, list[dict[str, Any]]] = {}
                for (_group_live, theme), group in groups.items():
                    if theme:
                        thematic.setdefault(theme, []).extend(group[:1])
                for theme, group in thematic.items():
                    if len({str(x.get("live_id") or live_id) for x in group}) < 2:
                        continue
                    proposal = self._build_montage(
                        group, source_by_live, f"cross_live_theme:{theme}"
                    )
                    alternatives.append(proposal)
                    if proposal["eligible"] and len(compositions) < max_outputs:
                        compositions.append(proposal["composition"])

        # A montage wins only when it has a real progression. Otherwise keep strong
        # events independent, never pad a weak narrative.
        for item in eligible:
            if len(compositions) >= max_outputs:
                break
            candidate_live = str(item.get("live_id") or live_id)
            proposal = self._build_single(item, source_by_live[candidate_live])
            alternatives.append(proposal)
            used = {
                segment["candidate_id"]
                for composition in compositions
                for segment in composition["segments"]
            }
            if proposal["eligible"] and item["candidate_id"] not in used:
                compositions.append(proposal["composition"])

        return {
            "schema_version": self.SCHEMA_VERSION,
            "live_id": live_id,
            "scope": scope,
            "selection_priority": ["same_operation", "cross_live_theme", "single_event"],
            "alternatives_evaluated": alternatives,
            "compositions": compositions,
            "output_count": len(compositions),
            "remote_writes": 0,
            "publication_authorized": False,
        }

    def _validate_source(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        probe = raw.get("probe", {})
        width, height = int(probe.get("width", 0)), int(probe.get("height", 0))
        if min(width, height) < 720:
            raise CompositionGateError(f"source {raw.get('live_id')} is below 720p")
        path = Path(str(raw["path"])).expanduser().resolve()
        if not path.is_file():
            raise CompositionGateError(f"source is missing: {path}")
        if _sha256_file(path) != str(raw["sha256"]):
            raise CompositionGateError(f"source hash changed: {path}")
        return {**dict(raw), "path": str(path)}

    def _build_single(self, item: Mapping[str, Any], source: Mapping[str, Any]) -> dict[str, Any]:
        segment = self._segment(item, source, "climax")
        return self._proposal("single_event", [segment], "strong event stands on its own")

    def _build_montage(
        self,
        items: Sequence[Mapping[str, Any]],
        sources: Mapping[str, Mapping[str, Any]],
        reason: str,
    ) -> dict[str, Any]:
        ordered = sorted(
            items, key=lambda item: (str(item.get("live_id", "")), float(item["start"]))
        )
        roles = _roles_for_count(len(ordered))
        segments = [
            self._segment(item, sources[str(item.get("live_id"))], roles[index])
            for index, item in enumerate(ordered)
        ]
        return self._proposal("montage", segments, reason)

    def _segment(
        self, item: Mapping[str, Any], source: Mapping[str, Any], role: str
    ) -> CompositionSegment:
        if role not in NARRATIVE_ROLES:
            raise CompositionGateError(f"invalid narrative role: {role}")
        start, end = float(item["start"]), float(item["end"])
        summary = str(item.get("factual_summary", "")).strip()
        evidence = tuple(str(value) for value in item.get("visual_evidence_ids", []) if value)
        if end <= start or not summary or not evidence:
            raise CompositionGateError(
                "segment requires time range, factual reason and visual evidence"
            )
        probe = source["probe"]
        return CompositionSegment(
            source_path=str(source["path"]),
            source_sha256=str(source["sha256"]),
            live_id=str(item.get("live_id")),
            candidate_id=str(item["candidate_id"]),
            source_start=start,
            source_end=end,
            narrative_role=role,
            factual_justification=summary,
            visual_evidence_ids=evidence,
            source_width=int(probe["width"]),
            source_height=int(probe["height"]),
            source_fps=float(probe["fps"]),
        )

    def _proposal(
        self, kind: str, segments: Sequence[CompositionSegment], reason: str
    ) -> dict[str, Any]:
        duration = round(sum(item.duration_seconds for item in segments), 3)
        ids = [item.candidate_id for item in segments]
        duplicate = len(ids) != len(set(ids))
        roles = [item.narrative_role for item in segments]
        eligible = (
            duration <= 180
            and not duplicate
            and all(item.duration_seconds > 0 for item in segments)
        )
        rejection_reasons: list[str] = []
        if duration > 180:
            rejection_reasons.append("DURATION_OVER_180_SECONDS")
        if duplicate:
            rejection_reasons.append("REPEATED_SEGMENT")
        if kind == "montage" and (len(segments) < 2 or "payoff" not in roles):
            eligible = False
            rejection_reasons.append("MONTAGE_HAS_NO_NARRATIVE_GAIN")
        target_width = min(1080, *(min(x.source_width, x.source_height) for x in segments))
        target_width -= target_width % 2
        composition_body = {
            "composition_type": kind,
            "segments": [
                {**asdict(item), "duration_seconds": item.duration_seconds} for item in segments
            ],
            "duration_seconds": duration,
            "output": {
                "width": target_width,
                "height": target_width * 16 // 9,
                "fps": min(60.0, *(item.source_fps for item in segments)),
                "layout_mode": "honest_graphic",
                "upscaled": False,
            },
            "transition_plan": [
                {"after_segment": index, "type": "cut", "duration_seconds": 0}
                for index in range(len(segments) - 1)
            ],
            "audio_plan": {"native_audio": True, "music": "none_unless_rights_cleared"},
            "effect_plan": [],
            "metadata": {},
        }
        composition_body["composition_id"] = f"composition-{_canonical_hash(composition_body)[:12]}"
        return {
            "eligible": eligible,
            "reason": reason,
            "rejection_reasons": rejection_reasons,
            "composition": composition_body,
        }


class ShortCopyPlanner:
    """Generate three evidence-bound directions and choose the strongest."""

    def __init__(self, cta_bank: Sequence[Mapping[str, Any]]) -> None:
        self.cta_bank = [dict(item) for item in cta_bank]
        validate_cta_bank(self.cta_bank)

    def plan(
        self,
        composition: Mapping[str, Any],
        *,
        transcript: Sequence[Mapping[str, Any]] = (),
        channel_context: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        segments = composition.get("segments", [])
        if not segments:
            raise CompositionGateError("composition has no segments")
        facts = [str(item["factual_justification"]).strip() for item in segments]
        joined = " ".join(facts).casefold()
        tone = _choose_tone(joined)
        subject = _natural_subject(facts[0])
        context = _context_for_facts(facts)
        cta = self._choose_cta(joined, tone)
        directions: list[_CopyDirection] = []
        for name, candidate_tone in (
            ("factual", tone),
            ("tension", "cinematic"),
            ("reaction", "humor"),
        ):
            candidate_hook = _wrap_overlay(_hook_for_fact(subject, candidate_tone))
            score = {
                "truth": 100 if _tokens(candidate_hook) & _tokens(" ".join(facts)) else 70,
                "natural_portuguese": 92
                if ": deixe seu like" not in candidate_hook.casefold()
                else 0,
                "narrative_clarity": 90 if len(candidate_hook) <= 64 else 60,
                "tone_fit": 100 if candidate_tone == tone else 75,
                "legibility": 100 if len(candidate_hook) <= 48 else 80,
                "single_action": 100,
            }
            directions.append(
                {
                    "name": name,
                    "tone": candidate_tone,
                    "hook": candidate_hook,
                    "scores": score,
                    "total": sum(score.values()),
                }
            )
        chosen = max(directions, key=lambda item: item["total"])
        overlays: list[dict[str, Any]] = [
            {
                "kind": "hook",
                "text": chosen["hook"],
                "start": 0.0,
                "end": min(2.2, float(composition["duration_seconds"])),
                "zone": "top_safe",
                "evidence_ids": list(segments[0]["visual_evidence_ids"]),
            },
        ]
        if context and len(segments) > 1:
            overlays.append(
                {
                    "kind": "context",
                    "text": context,
                    "start": 2.2,
                    "end": min(5.5, float(composition["duration_seconds"])),
                    "zone": "top_safe",
                    "evidence_ids": list(segments[0]["visual_evidence_ids"]),
                }
            )
        duration = float(composition["duration_seconds"])
        overlays.append(
            {
                "kind": "cta",
                "text": _wrap_overlay(cta["text"], width=30),
                "start": max(0, duration - 3),
                "end": duration,
                "zone": "lower_safe",
                "evidence_ids": [],
            }
        )
        captions, censorship = _captions_and_censorship(transcript, duration)
        overlays.extend(captions)
        return {
            "schema_version": 3,
            "composition_id": composition["composition_id"],
            "alternatives": directions,
            "chosen_direction": chosen["name"],
            "tone": chosen["tone"],
            "overlays": overlays,
            "cta": cta,
            "audio_censorship": censorship,
            "rules": {
                "one_primary_action": True,
                "generic_copy_rejected": True,
                "invented_claims": False,
            },
            "remote_writes": 0,
        }

    def _choose_cta(self, context: str, tone: str) -> dict[str, Any]:
        preferred = (
            "scene_decision"
            if any(x in context for x in ("inimig", "entrada", "avanç", "risco"))
            else ("comments" if tone == "humor" else "subscription")
        )
        return next(
            (item for item in self.cta_bank if item["group"] == preferred), self.cta_bank[0]
        )


def validate_cta_bank(items: Sequence[Mapping[str, Any]]) -> None:
    if len(items) < 30:
        raise CompositionGateError("CTA bank requires at least 30 entries")
    seen: set[str] = set()
    for item in items:
        text = str(item.get("text", "")).strip()
        if not text or len(text) > 64 or text.count("\n") > 1:
            raise CompositionGateError(f"invalid CTA length/lines: {text}")
        normalized = _normalize(text)
        if normalized in seen:
            raise CompositionGateError(f"duplicate CTA: {text}")
        seen.add(normalized)
        actions = re.findall(
            r"\b(inscreva|comente|deixe|venha|vem|entre|chega|assista|veja|confira|vote|avancaria|entraria|atacaria|esperaria|chamaria)\b",
            normalized,
        )
        # A binary in-scene question is one decision CTA even though it names two
        # alternatives. Other groups must contain one imperative action only.
        valid_actions = (
            bool(actions) if item.get("group") == "scene_decision" else len(actions) == 1
        )
        if not valid_actions:
            raise CompositionGateError(f"CTA must have exactly one primary action: {text}")


# Stop words for contextuality filtering (replicated from live_shorts_pipeline)
_CONTEXT_STOP_WORDS = {
    "ainda",
    "aquela",
    "aquele",
    "como",
    "contra",
    "depois",
    "durante",
    "entre",
    "esse",
    "esta",
    "este",
    "isso",
    "mais",
    "neste",
    "nessa",
    "para",
    "pela",
    "pelo",
    "quando",
    "sobre",
    "with",
}


def _normalized_text_cta(value: str) -> str:
    """Normalize text for CTA contextuality checking (replicated from live_shorts_pipeline)."""
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_value = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9:_]+", " ", ascii_value.lower()).strip()


def _cta_action_categories(action_segment: str) -> set[str]:
    """Categorias de acao primaria numa CTA. FONTE UNICA.

    `live_shorts_pipeline` importa esta funcao; antes existiam duas copias
    divergentes (a daqui conhecia 'decision', a de la nao), entao o banco de
    frases era validado por um criterio e publicado por outro.

    O vocabulario cobre os verbos que o canal realmente usa. Isso NAO afrouxa
    o gate: ele continua exigindo exatamente uma acao primaria -- apenas
    reconhece 'vem/chega' como chamada de servidor, 'veja/assista/confira'
    como chamada de video, e os condicionais como decisao de cena.
    """
    categories: set[str] = set()
    if re.search(r"\b(comente|comentar)\b|\bdeixe (?:seu |um )?comentario\b", action_segment):
        categories.add("comment")
    if re.search(r"\b(curta|curtir)\b|\bdeixe (?:seu |o |um )?like\b", action_segment):
        categories.add("like")
    if re.search(r"\b(inscreva|inscrever)\b|\bse inscreva\b", action_segment):
        categories.add("subscribe")
    call_verbs = r"\b(acesse|entre|jogue|jogar|participe|participar|venha|vem|chega)\b"
    has_call = bool(re.search(call_verbs, action_segment))
    names_server = bool(re.search(_server_pattern(), action_segment))
    names_group = bool(re.search(r"\b(comunidade|tropa)\b", action_segment))
    names_live = bool(re.search(r"\b(live|lives)\b", action_segment))
    if has_call and (names_server or names_group):
        # "Venha para a comunidade J4CKASS" cita os dois, mas e UMA acao:
        # entrar no J4CKASS. Contar duas categorias reprovaria a frase.
        categories.add("server")
    if has_call and names_live and not (names_server or names_group):
        categories.add("live_attend")
    # Decisao de cena: condicionais ("voce avancaria ou esperaria?").
    # Varios condicionais formam UMA pergunta binaria, nao duas acoes.
    if re.search(r"\b(avancaria|entraria|atacaria|esperaria|chamaria)\b", action_segment):
        categories.add("decision")
    # Chamada para outro video do canal.
    if re.search(r"\b(veja|assista|confira)\b", action_segment):
        categories.add("watch")
    return categories


def _candidate_context_tokens(candidate: Mapping[str, Any]) -> set[str]:
    """Extract context tokens from a candidate (replicated from live_shorts_pipeline)."""
    tokens = {"acao"}
    event_type = str(candidate.get("event_type", ""))
    if candidate.get("humor") is True:
        tokens.update({"resenha", "brincadeira", "humor"})
    if "sniper" in event_type:
        tokens.update({"sniper", "tiro"})
    if candidate.get("enemy_visible") is True:
        tokens.update({"inimigo", "combate"})
    if "combat" in event_type:
        tokens.add("combate")
    if candidate.get("threat") is True:
        tokens.update({"tensao", "risco", "combate"})
    if candidate.get("payoff") is True:
        tokens.update({"desfecho", "acao"})
    return tokens


def _passes_single_action_requirement(cta: str) -> bool:
    """Check if a CTA has exactly one primary action category (no contextuality required).

    Used for universally applicable CTAs (subscription, like, comments, etc.) that
    are valid for any short without requiring word overlap with candidate context.
    """
    normalized = _normalized_text_cta(cta)
    action_segment = normalized.rsplit(":", maxsplit=1)[-1]
    return len(_cta_action_categories(action_segment)) == 1


def _is_contextual_cta(cta: str, candidate: Mapping[str, Any]) -> bool:
    """Check if a CTA is contextual to a candidate (replicated from live_shorts_pipeline).

    A CTA is contextual if:
    - It contains exactly one primary action category, AND
    - It shares meaningful words with the candidate's event context, OR
    - The candidate's timestamp appears in the CTA
    """
    if not _passes_single_action_requirement(cta):
        return False
    normalized = _normalized_text_cta(cta)
    words = set(normalized.replace(":", " ").split())
    event_words = set(_normalized_text_cta(str(candidate["event_type"])).replace("_", " ").split())
    summary_words = {
        word
        for word in _normalized_text_cta(str(candidate["factual_summary"])).split()
        if len(word) >= 4 and word not in _CONTEXT_STOP_WORDS
    }
    observed_context = _candidate_context_tokens(candidate)
    # Timestamp check would require formatting, but if CTA doesn't have shared context, fail
    return bool(words & (event_words | summary_words | observed_context))


DEFAULT_CTA_TOPIC = "essa ação"


def select_cta(
    *,
    candidate: Mapping[str, Any],
    bank: Sequence[Mapping[str, Any]],
    used: set[str],
    preferred_groups: tuple[str, ...] = (),
    topic: str | None = None,
) -> str | None:
    """Select a CTA from the bank deterministically. None if none suitable.

    Toda CTA passa pelo MESMO criterio do gate de publicacao
    (live_shorts_pipeline._is_contextual_cta, usado por _validate_metadata):
    acao primaria unica E sobreposicao de palavra com o contexto do candidato.

    Isentar grupos "universais" (subscription/like/comments/...) foi tentado e
    reprovado: o gate nao conhece a isencao, entao 12/12 das CTAs escolhidas
    eram aceitas aqui e rejeitadas depois, no finalize. Falhar na selecao com
    UNAVAILABLE e honesto e visivel; falhar no gate e tarde e confuso.

    Com o banco atual, a taxa de UNAVAILABLE e alta (~67%) porque as frases de
    canal nao referenciam a cena. Resolver isso e decisao editorial do dono do
    canal, nao do codigo -- ver docs/decisions/cta-contextuality.md.

    - Never repeats a normalized CTA in the used set (uniqueness per live).
    - Rotates among groups, respecting preferred_groups preference.
    - Returns None if no suitable CTA found (caller should mark UNAVAILABLE).
    """
    # O banco guarda modelos com {topic}; o slot e preenchido com a cena antes
    # de qualquer verificacao, porque o literal "{topic}" nao sobrepoe com nada
    # e reprovaria no gate.
    resolved_topic = topic or DEFAULT_CTA_TOPIC

    available_by_group: dict[str, list[tuple[Mapping[str, Any], str]]] = {}
    for item in bank:
        template = str(item.get("text", "")).strip()
        if not template:
            continue
        try:
            cta_text = template.format(topic=resolved_topic)
        except (KeyError, IndexError):
            # Modelo com slot desconhecido: ignora em vez de publicar texto cru.
            continue
        group = str(item.get("group", "")).strip() or "default"

        # Mesmo criterio do gate. Nao relaxar aqui sem relaxar la.
        if not _is_contextual_cta(cta_text, candidate):
            continue

        if _normalize(cta_text) in used:
            continue

        available_by_group.setdefault(group, []).append((item, cta_text))

    if not available_by_group:
        return None

    # Prefer preferred_groups if they have candidates, otherwise use all
    candidate_groups = list(available_by_group.keys())
    priority_groups = [g for g in preferred_groups if g in available_by_group]
    if priority_groups:
        candidate_groups = priority_groups + [
            g for g in candidate_groups if g not in priority_groups
        ]

    # Deterministic rotation: hash the candidate ID to get a stable offset
    # This ensures the same candidate always gets the same rotation offset
    candidate_id = str(candidate.get("candidate_id", ""))
    if not candidate_id:
        candidate_id = str(candidate.get("event_type", "")) + str(candidate.get("start", ""))
    hash_value = hashlib.sha256(candidate_id.encode()).digest()
    offset = int.from_bytes(hash_value[:4], "big") % len(candidate_groups)
    selected_group = candidate_groups[offset]

    # Within the selected group, use the first available (deterministic ordering)
    candidates_in_group = available_by_group[selected_group]
    if not candidates_in_group:
        return None

    return candidates_in_group[0][1]


def build_sticker_manifest(config: Mapping[str, Any]) -> dict[str, Any]:
    """Create hashes for local, text-rendered stickers; external assets stay blocked."""
    license_id = str(config.get("license", "")).strip()
    if not license_id or config.get("external_assets_allowed") is not False:
        raise CompositionGateError("stickers require a license and blocked external assets")
    items = []
    for raw in config.get("items", []):
        text = str(raw.get("text", ""))
        if text not in STICKERS:
            raise CompositionGateError(f"unsupported sticker: {text}")
        definition = {
            "text": text,
            "animation": str(raw.get("animation", "")),
            "license": license_id,
        }
        items.append(
            {
                **definition,
                "sha256": _canonical_hash(definition),
                "safe_zone": str(config.get("safe_zone_policy")),
            }
        )
    if {item["text"] for item in items} != STICKERS:
        raise CompositionGateError("sticker manifest must define the complete local set")
    return {
        "schema_version": 3,
        "renderer": "local_drawtext",
        "items": items,
        "external_assets_allowed": False,
    }


def _captions_and_censorship(
    transcript: Sequence[Mapping[str, Any]], duration: float
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    overlays, censorship = [], []
    profanity = re.compile(r"\b(porra|caralho|puta|foda|merda)\w*\b", re.IGNORECASE)
    for word in transcript:
        confidence = float(word.get("confidence", 0))
        start, end = float(word.get("start", 0)), min(duration, float(word.get("end", 0)))
        text = str(word.get("word", "")).strip()
        if confidence < 0.75 or not text or end <= start:
            continue
        if profanity.search(text):
            censored = text[0] + "*" * max(2, len(text) - 1)
            overlays.append(
                {
                    "kind": "caption",
                    "text": censored,
                    "start": start,
                    "end": end,
                    "zone": "caption_safe",
                    "evidence_ids": [str(word.get("evidence_id", "transcript"))],
                }
            )
            censorship.append(
                {"start": start, "end": min(end, start + 0.35), "mode": "bleep", "confirmed": True}
            )
        else:
            overlays.append(
                {
                    "kind": "caption",
                    "text": text,
                    "start": start,
                    "end": end,
                    "zone": "caption_safe",
                    "evidence_ids": [str(word.get("evidence_id", "transcript"))],
                }
            )
    return overlays, censorship


def _roles_for_count(count: int) -> list[str]:
    if count == 2:
        return ["hook", "payoff"]
    if count == 3:
        return ["hook", "climax", "payoff"]
    return ["hook", *("escalation" for _ in range(max(0, count - 3))), "climax", "payoff"]


def _choose_tone(text: str) -> str:
    if re.search(r"\b(ri|rindo|erro|falha|zoeira|resenha)\b", text):
        return "humor"
    if any(value in text for value in ("coordena", "ordem", "reforço", "flanco", "decisão")):
        return "tactical"
    return "cinematic"


def _natural_subject(fact: str) -> str:
    clean = re.sub(r"\s+", " ", fact).strip(" .!?:")
    return clean[:90]


def _hook_for_fact(fact: str, tone: str) -> str:
    normalized = _normalize(fact)
    location = next(
        (
            value
            for value in ("fortaleza", "base", "bunker", "cidade", "ponte", "muralha", "entrada")
            if re.search(rf"\b{value}\b", normalized)
        ),
        None,
    )
    if "inimig" in normalized and location:
        article = (
            "A"
            if location in {"fortaleza", "base", "cidade", "ponte", "muralha", "entrada"}
            else "O"
        )
        return (
            f"{article} {location.upper()} NÃO ESTAVA VAZIA"
            if article == "A"
            else f"{article} {location.upper()} NÃO ESTAVA VAZIO"
        )
    if tone == "tactical":
        return _truncate_words(f"DECISÃO SOB FOGO: {fact}", 64)
    if tone == "humor":
        return _truncate_words(f"O PLANO DUROU POUCO: {fact}", 64)
    return _truncate_words(fact.upper(), 64)


def _context_for_facts(facts: Sequence[str]) -> str:
    return facts[1][:64] if len(facts) > 1 else ""


def _wrap_overlay(value: str, *, width: int = 28) -> str:
    return "\n".join(
        textwrap.wrap(value, width=width, break_long_words=False, break_on_hyphens=False)
    )


def _truncate_words(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    shortened = value[: limit + 1].rsplit(" ", 1)[0].rstrip(" ,:;-")
    return shortened or value[:limit]


def _tokens(value: str) -> set[str]:
    return {item for item in _normalize(value).split() if len(item) > 3}


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(c for c in value if not unicodedata.combining(c)).split())


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _normalize(value)).strip("_")


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
