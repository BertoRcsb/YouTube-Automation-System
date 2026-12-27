"""Owner-driven daily workflow. Preparation and remote execution have separate entry points."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Required, TypedDict

from src.application.services import natural_text
from src.application.services.daily_session_store import (
    SAO_PAULO,
    SESSION_ID,
    TERMINAL_STATES,
    VIDEO_ID,
    DailySessionError,
    DailySessionStore,
    file_lock,
    read_json,
    write_json,
)
from src.application.services.daily_title import niche_title_check
from src.application.services.learning.ledger_store import (
    ensure_all_ledgers_exist,
    record_observation,
)

logger = logging.getLogger(__name__)
SHORT_DEFAULT_HASHTAGS = ("#armareforger", "#gaming", "#milsim", "#ps5")
SHORT_TITLE_LIMIT = 100
SHORT_DESCRIPTION_BYTES = 5000
ART_KINDS = {"live": "live", "shorts": "short", "cuts": "cuts", "gameplay": "gameplay"}
VERIFIED = {"VERIFIED", "PUBLISHED", "SCHEDULED"}
REFERENCE_ROOT = Path(__file__).resolve().parents[3] / "assets" / "thumbnail_references"


def _package_path(directory: Path, prefix: str, content: dict) -> Path:
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, allow_nan=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    return directory / "packages" / f"{prefix}-{digest}.json"


def _package(directory: Path, prefix: str, content: dict) -> Path:
    path = _package_path(directory, prefix, content)
    if path.exists():
        if read_json(path) != content:
            raise DailySessionError("O pacote existente foi alterado.")
        return path
    return write_json(path, content)


LONG_FORMATS_NEED_ART = frozenset({"cuts", "gameplay"})
RESEARCH_ATTEMPTS = 2


def _error_message(exc: BaseException) -> str:
    """Exception class plus message, trimmed (spec 002 RF-01 / spec 001 RF-08)."""
    text = " ".join(str(exc).split())
    return (f"{type(exc).__name__}: {text}" if text else type(exc).__name__)[:500]


def _short_trace(exc: BaseException, lines: int = 5) -> list[str]:
    import traceback

    frames = traceback.format_exception(type(exc), exc, exc.__traceback__)
    return [" ".join(frame.split())[:300] for frame in frames[-lines:]]


def live_package_preview(package: Path) -> dict:
    """Read the exact local package's current editorial quality receipt."""
    current = read_json(package)
    return {
        "package": str(package),
        "preview": current["metadata"],
        **{
            key: current["report"][key]
            for key in ("preparation_status", "preparation_reasons", "thumbnail_verified")
            if key in current["report"]
        },
    }


def _prior_art(state: dict, kind: str, candidate_id: str | None = None) -> dict:
    assets = state.get("art", {})
    if not isinstance(assets, dict):
        raise DailySessionError("O estado de arte da sessão deve ser um objeto.")
    prior = assets.get(candidate_id, assets.get(kind, {}))
    if not isinstance(prior, dict):
        raise DailySessionError("O registro de arte da sessão deve ser um objeto.")
    return prior


def _profile_language(game: str | None) -> str:
    """Language of the game profile (`series_templates.yaml`); pt-BR without one."""
    from src.application.services.daily_seo import _profile

    return str(_profile(game or "").get("language") or "pt-BR")


def _declare_candidate_language(row: dict, game: str | None) -> None:
    """Declare the profile language only on a new upload; retries preserve intent."""
    if not row.get("order_id") and not row.get("existing_video_id"):
        language = _profile_language(game)
        row.setdefault("default_language", language)
        row.setdefault("default_audio_language", language)


def require_daily_publication_allowed(channel_id: str) -> None:
    """The reference-channel default publication path is not authorized."""
    from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID

    if channel_id == BERTO_EDITORIAL_CHANNEL_ID:
        raise DailySessionError(
            "Publicacao diaria bloqueada para este canal: exige aprovacao especifica "
            "e conciliacao da reserva diaria com inventario remoto."
        )


class _MediaOutcome(TypedDict, total=False):
    status: Required[str]
    candidates: list[dict]
    narrative: dict[str, str | bool]
    shortfall: int
    reason: str


@dataclass
class DailyWorkflow:
    store: DailySessionStore
    read_client: Callable
    emit: Callable[[dict], None]

    def prepare(
        self,
        session_id: str | None,
        *,
        context: dict,
        references: Sequence[Path],
        sources: Sequence[Path] = (),
    ) -> dict:
        session_id = self.store.prepare_id(
            session_id, game=context.get("game"), platform=context.get("platform")
        )
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if state["phase"] == "LIVE_ACTIVE" and any(
                context.get(field)
                and str(context[field]).casefold() != str(state["context"].get(field)).casefold()
                for field in ("game", "platform")
            ):
                # Keep blocking game/platform change during live ativa, but return recorded refusal
                self.store.record(
                    state,
                    "preparar a live",
                    state["phase"],
                    result={"reason": "GAME_OR_PLATFORM_CHANGE_BLOCKED_DURING_LIVE_ACTIVE"},
                    error="FAILED_BLOCKING",
                )
                return {
                    "session_id": session_id,
                    "status": "BLOQUEADO",
                    "reason": "A live ativa já tem jogo e plataforma vinculados. Use outro --session-id para uma nova live.",
                }
            self._update_context(state, context)
            self._remember_sources(state, sources)
            state["references"] = list(
                dict.fromkeys([*state["references"], *(str(path.resolve()) for path in references)])
            )
            directory = self.store.directory(session_id)
            (directory / "source").mkdir(exist_ok=True)
            phase = "LIVE_ACTIVE" if state["phase"] == "LIVE_ACTIVE" else "PREPARING"
            self.store.record(state, "preparar a live", phase, inputs={"context": state["context"]})
            prompts = self._all_prompts(state)
            self.emit(
                {
                    "session_id": session_id,
                    "run_id": session_id,
                    "status": "THUMBNAIL_PROMPTS",
                    "prompts": prompts["live"],
                }
            )
            research = self._research(state)
            if research.get("visual_benchmarks", {}).get("measured_count"):
                prompts = self._all_prompts(state, research=research)
            # Always build package from whatever research returned, with shortfall recorded
            package = self._live_package(state, research)
            from src.application.services.learning.live_preparation import persist_live_learning

            learning_path = persist_live_learning(
                package_path=package, base_dir=self.store.root.parent / "learning"
            )
            package_research = read_json(package)["research"]
            if research.get("complete") and not package_research.get("complete"):
                research = {**research, **package_research}
            research_status = "COMPLETA" if research.get("complete") else "INCOMPLETA"
            # Read coverage defensively (another agent may add it)
            coverage = research.get("coverage", {})
            result = {
                "session_id": session_id,
                "status": "READY_FOR_REVIEW",
                "package": str(package),
                "prompts": str(directory / "prompts-live.json"),
                "prompt_families": {
                    kind: str(directory / f"prompts-{kind}.json") for kind in prompts
                },
                "preview": read_json(package)["metadata"],
                "counts": research.get("counts"),
                "research_status": research_status,
            }
            result.update(live_package_preview(package))
            if learning_path is not None:
                result["learning_path"] = str(learning_path)
                result["learning_research"] = read_json(learning_path)["hermes"]["freshness"]
            if coverage:
                result["coverage"] = coverage
            if not research.get("complete"):
                result["research_error"] = research.get("error_message") or research.get("error")
            from src.application.services.live_studio_handoff import build_live_studio_handoff

            state["live_studio"] = build_live_studio_handoff(state)
            result["studio_handoff"] = state["live_studio"]
            self.store.record(
                state,
                "preparar a live",
                "PREPARED" if phase == "PREPARING" else phase,
                result=result,
            )
            return result

    def _update_context(self, state: dict, updates: dict) -> None:
        context = state["context"]
        previous = context.copy()
        if updates.get("game") and updates["game"].casefold() != context["game"].casefold():
            context.update(
                {
                    "map": None,
                    "map_pending": False,
                    "server": None,
                    "hook": None,
                    "reset": False,
                    "campaign": None,
                    "mode": None,
                }
            )
        if updates.get("map_pending") and not updates.get("map"):
            context.update({"map": None, "hook": None, "reset": False})
        if updates.get("map") and updates["map"] != context.get("map"):
            context.update({"hook": None, "reset": False, "map_pending": False})
        if updates.get("campaign_pending") and not updates.get("campaign"):
            context.update({"campaign": None, "hook": None})
        if updates.get("campaign"):
            context["campaign_pending"] = False
        if updates.get("reset"):
            context["hook"] = None
        context.update({key: value for key, value in updates.items() if value is not None})
        if context != previous:
            state.pop("live_package", None)
            state.pop("live_result", None)
            state.pop("live_order", None)
            state.get("art", {}).pop("live", None)
        if any(
            context.get(field) != previous.get(field)
            for field in (
                "game",
                "platform",
                "map",
                "server",
                "campaign",
                "hook",
                "mode",
                "scenario",
            )
        ):
            directory = self.store.directory(state["session_id"])
            current = directory / "research.json"
            if current.is_file():
                from src.application.services.learning.live_preparation import historical_checkpoint

                state["historic_research_checkpoint"] = historical_checkpoint(
                    read_json(current), "CONTEXT_CHANGED"
                )
                digest = hashlib.sha256(current.read_bytes()).hexdigest()
                archive = directory / f"research-{digest}.json"
                current.replace(archive)
                self.store.register_temporary(state, archive)
                state.pop("research_path", None)

    def _derivative_cover(self, state: dict, kind: str) -> dict:
        from src.application.services.daily_derivative_cover import make_derivative_cover

        try:
            return make_derivative_cover(self.store.directory(state["session_id"]), state, kind)
        except (KeyError, ValueError, OSError) as exc:
            logger.warning("Capa da live indisponível para %s (%s)", kind, _error_message(exc))
            return {}

    def set_owner_segments(self, session_id: str, segments: list[dict]) -> None:
        """Record owner-chosen Short segments (spec 002 RF-06); no remote effect."""
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            state["context"]["owner_segments"] = [dict(item) for item in segments]
            self.store.save(state)

    def set_owner_short_title(self, session_id: str, title: str) -> None:
        """Record the owner's hook for the Short built from their own segment; no remote effect."""
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            state["context"]["owner_short_title"] = title.strip()
            self.store.save(state)

    def set_candidate_text(
        self, session_id: str, candidate_id: str, *, title_hook: str, description: str
    ) -> dict:
        """Spec 018 T33: the owner's own hook and description for a Short not yet authorized.

        Local only: rewrites title, description and the niche check of one Short with no
        order. Media, hashes, tags, QC and the rest of the report stay as they are.
        """
        hook = " ".join((title_hook or "").split())
        text = (description or "").strip()
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            candidate = state.get("candidates", {}).get(candidate_id)
            if candidate is None:
                raise DailySessionError(f"Candidato ausente nesta sessão: {candidate_id}.")
            if candidate.get("kind") != "shorts":
                raise DailySessionError("Só dá para ajustar o texto de um Short.")
            if candidate.get("order_id"):
                raise DailySessionError(
                    "Este Short já foi autorizado ou publicado; o texto não pode mudar."
                )
            if "#" in hook:
                raise DailySessionError(
                    "O gancho não leva hashtags: as do nicho são acrescentadas sozinhas."
                )
            problems = natural_text.check_natural(hook, "titulo_short")
            if problems:
                raise DailySessionError("Gancho recusado: " + "; ".join(problems) + ".")
            if not text:
                raise DailySessionError("A descrição não pode ficar vazia.")
            if len(text.encode("utf-8")) > SHORT_DESCRIPTION_BYTES:
                raise DailySessionError("A descrição passa de 5.000 bytes (UTF-8).")
            if natural_text.is_detector_text(text):
                raise DailySessionError(
                    "A descrição tem texto do detector ou rótulo do classificador; "
                    "escreva um resumo humano."
                )
            current = str(candidate.get("title") or "")
            found = re.search(r"((?:\s*#\w+)+)\s*$", current)
            hashtags = re.findall(r"#\w+", found[1]) if found else []
            title = " ".join([hook, *(hashtags or SHORT_DEFAULT_HASHTAGS)])
            if len(title) > SHORT_TITLE_LIMIT:
                raise DailySessionError(
                    f"O título final tem {len(title)} caracteres com as hashtags; "
                    f"o limite é {SHORT_TITLE_LIMIT}."
                )
            candidate["title"] = title
            candidate["description"] = text
            candidate["title_niche_check"] = niche_title_check(
                title, game=str(state["context"].get("game") or ""), kind="shorts"
            )
            candidate["text_source"] = "dono"
            report = candidate.get("report")
            if isinstance(report, dict):
                report.pop("packaging_review", None)
            self.store.save(state)
            return {
                "session_id": session_id,
                "candidate_id": candidate_id,
                "title": title,
                "description": text,
                "text_source": "dono",
            }

    def set_owner_cuts(
        self, session_id: str, cuts: list[list[dict]], *, key: str = "owner_cuts"
    ) -> None:
        """Record owner-chosen montages, one list of source intervals each (spec 003)."""
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            state["context"][key] = [[dict(row) for row in cut] for cut in cuts]
            self.store.save(state)

    def update_context(self, session_id: str, *, context: dict) -> dict:
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if state.get("ended_at"):
                raise DailySessionError("A sessão já foi encerrada.")
            self._update_context(state, context)
            self.store.save(state)
            prompts = self._all_prompts(state)["live"]
            phase = "LIVE_ACTIVE" if state["phase"] == "LIVE_ACTIVE" else "PREPARING"
            self.store.record(state, "atualizar contexto", phase, inputs={"context": context})
            research = self._research(state)
            if research.get("visual_benchmarks", {}).get("measured_count"):
                prompts = self._all_prompts(state, research=research)["live"]
            package = self._live_package(state, research)
            result = {
                "session_id": session_id,
                "context": state["context"],
                "prompts": prompts,
                "package": str(package) if package else None,
            }
            self.store.record(
                state,
                "atualizar contexto",
                "PREPARED" if package and phase == "PREPARING" else phase,
                result=result,
                error=None if package else "FAILED_RECOVERABLE",
            )
            return result

    def _reference_paths(self, state: dict) -> list[Path]:
        """Get visual references for the game, checking game-specific folder first, then Arma Reforger flat references."""
        paths = []
        game = state["context"]["game"]

        # First, check for game-specific references in assets/thumbnail_references/<game-slug>/
        if game:
            game_slug = game.lower().replace(" ", "_")
            game_folder = REFERENCE_ROOT / game_slug
            if game_folder.is_dir() and not game_folder.is_symlink():
                paths.extend(
                    sorted(
                        path
                        for path in game_folder.iterdir()
                        if path.is_file()
                        and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
                    )
                )

        # For Arma Reforger specifically, also include flat references at root for backwards compatibility
        if game.casefold() == "arma reforger":
            flat_refs = sorted(
                path
                for path in REFERENCE_ROOT.glob("*")
                if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
            )
            # Add flat refs if not already added from game folder
            paths = list(dict.fromkeys(paths + flat_refs))

        # Add explicitly provided references
        paths.extend(Path(path) for path in state["references"])
        return list(dict.fromkeys(paths))  # Remove duplicates while preserving order

    def _prompts(
        self,
        state: dict,
        kind: str,
        evidence: str = "",
        candidate_id: str | None = None,
        *,
        research: dict | None = None,
        reference_map: dict | None = None,
    ) -> dict:
        from src.application.services.daily_thumbnail_benchmarks import thumbnail_comparison
        from src.application.services.daily_visuals import build_daily_prompts

        benchmarks = (research or {}).get("visual_benchmarks")
        prompts = build_daily_prompts(
            state["context"],
            self._reference_paths(state) if reference_map is None else (),
            kind=ART_KINDS[kind],
            evidence=evidence,
            reference_map=reference_map,
            visual_comparison=(
                thumbnail_comparison(benchmarks, kind=ART_KINDS[kind]) if benchmarks else None
            ),
        )
        directory = self.store.directory(state["session_id"])
        suffix = f"-{candidate_id}" if candidate_id else ""
        path = directory / f"prompts-{kind}{suffix}.json"
        if not path.is_file() or read_json(path) != prompts:
            write_json(path, prompts)
        if not candidate_id:
            self.store.register_temporary(state, path)
        return prompts

    def _all_prompts(self, state: dict, *, research: dict | None = None) -> dict:
        from src.application.services.daily_visuals import analyze_visual_references

        reference_map = analyze_visual_references(self._reference_paths(state))
        return {
            kind: self._prompts(state, kind, research=research, reference_map=reference_map)
            for kind in ART_KINDS
        }

    def _research(self, state: dict) -> dict:
        from src.application.services.daily_research import collect_daily_research
        from src.application.services.daily_thumbnail_benchmarks import collect_thumbnail_benchmarks

        directory = self.store.directory(state["session_id"])
        raw_path = directory / "research.json"
        summary_path = directory / "research-summary.json"
        if state.get("ended_at") and summary_path.is_file():
            summary = read_json(summary_path)
            if summary.get("complete"):
                if not summary.get("visual_benchmarks"):
                    summary["visual_benchmarks"] = collect_thumbnail_benchmarks(
                        summary, research_date=state["date"]
                    )
                    write_json(summary_path, summary)
                return summary
        previous = (
            read_json(raw_path)
            if raw_path.is_file()
            else (read_json(summary_path) if summary_path.is_file() else None)
        )
        from src.application.services.learning.live_preparation import (
            BERTO_CHANNEL,
            cache_rejection,
            historical_checkpoint,
            research_scope,
        )

        historic = state.get("historic_research_checkpoint")
        if (
            previous
            and state["channel_id"] == BERTO_CHANNEL
            and not state.get("ended_at")
            and (reason := cache_rejection(previous, state))
        ):
            historic = historical_checkpoint(previous, reason)
            previous = None
        if previous and previous.get("complete"):
            if not previous.get("visual_benchmarks"):
                previous["visual_benchmarks"] = collect_thumbnail_benchmarks(
                    previous, research_date=state["date"]
                )
                if raw_path.is_file():
                    write_json(raw_path, previous)
                else:
                    write_json(summary_path, previous)
            return previous

        attempts = 0

        async def collect() -> dict:
            from src.application.services.daily_agents import enrich_market_analysis

            nonlocal attempts
            # Spec 002 RF-01: retry only the (free) collection once; the paid
            # market analysis below runs at most once per preparation.
            for attempt in range(1, RESEARCH_ATTEMPTS + 1):
                attempts = attempt
                try:
                    collected = await collect_daily_research(
                        await self.read_client(),
                        channel_id=state["channel_id"],
                        previous=previous,
                        game=state["context"]["game"],
                        platform=state["context"]["platform"],
                        context=state["context"],
                    )
                    break
                except Exception as exc:
                    if attempt >= RESEARCH_ATTEMPTS:
                        raise
                    logger.warning(
                        "Pesquisa diária falhou na tentativa %s (%s); tentando de novo",
                        attempt,
                        _error_message(exc),
                    )
            collected["research_date"] = datetime.now(SAO_PAULO).date().isoformat()
            collected["research_scope"] = research_scope(state["context"])
            if historic:
                collected["historical_checkpoint"] = historic
            collected["attempts"] = attempts
            (
                collected["market_advisory"],
                collected["live_packaging_advisory"],
            ) = await asyncio.gather(
                enrich_market_analysis(collected, root=self.store.root),
                enrich_market_analysis(collected, root=self.store.root, kinds=("live",)),
            )
            return collected

        try:
            research = asyncio.run(collect())
        except Exception as exc:
            message = _error_message(exc)
            logger.warning("Pesquisa diária indisponível (%s)", message)
            return {
                **(previous or {}),
                **({"historical_checkpoint": historic} if historic else {}),
                "complete": False,
                "error": type(exc).__name__,
                "error_message": message,
                "error_trace": _short_trace(exc),
                "attempts": attempts,
            }
        if previous and previous.get("visual_benchmarks"):
            research["visual_benchmarks"] = previous["visual_benchmarks"]
        research["visual_benchmarks"] = collect_thumbnail_benchmarks(
            research, research_date=state["date"]
        )
        if state.get("ended_at"):
            self.store.register_temporary(state, summary_path)
            return self._seal_research(directory, research)
        write_json(raw_path, research)
        self.store.register_temporary(state, raw_path)
        state["research_path"] = str(raw_path)
        return research

    @staticmethod
    def _seal_research(directory: Path, research: dict) -> dict:
        from src.application.services.daily_research import summarize_daily_research

        summary = summarize_daily_research(research)
        summary["complete"] = bool(research.get("complete"))
        write_json(directory / "research-summary.json", summary)
        (directory / "research.json").unlink(missing_ok=True)
        return summary

    def enrich(self, session_id: str) -> dict:
        from src.application.services.daily_media import _metadata
        from src.application.services.daily_research import enrich_daily_research

        updated = []
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if state["phase"] in TERMINAL_STATES:
                return {"session_id": session_id, "status": state["phase"]}
            research = self._research(state)
            context = state["context"]
            enriched = asyncio.run(
                enrich_daily_research(research, game=context["game"], platform=context["platform"])
            )
            used = bool(enriched.get("vidiq_used") or (enriched.get("vidiq") or {}).get("used"))
            directory = self.store.directory(session_id)
            if state.get("ended_at"):
                self._seal_research(directory, enriched)
                if used:
                    for key, row in state["candidates"].items():
                        if row.get("order_id"):
                            continue
                        evidence = row.get("evidence", {})
                        moment = {
                            "start": row.get("start_seconds", 0),
                            "end": row.get("end_seconds", 0),
                            "transcript_evidence": evidence.get("transcript_segments", []),
                            "activity_windows": evidence.get("activity_windows", []),
                            "semantic_evidence": evidence.get("semantic_events", []),
                        }
                        title, description, tags = _metadata(
                            game=context["game"], moment=moment, research=enriched, kind=row["kind"]
                        )
                        if title:
                            row.update(
                                title=title, description=description, tags=tags, keywords=tags
                            )
                            self._prompts(
                                state,
                                row["kind"],
                                evidence=title,
                                candidate_id=key,
                                research=enriched,
                            )
                            updated.append(key)
            else:
                write_json(directory / "research.json", enriched)
                self._live_package(state, enriched)
            result = {
                "session_id": session_id,
                "status": "PESQUISA_ATUALIZADA",
                "vidiq": enriched.get("vidiq"),
                "vidiq_used": used,
                "updated_candidates": updated,
            }
            self.store.record(
                state, "usar o vidIQ para otimização máxima", state["phase"], result=result
            )
            return result

    def _live_package(self, state: dict, research: dict) -> Path:
        from src.application.services.daily_agents import review_packaging
        from src.application.services.daily_research import (
            build_live_metadata,
            summarize_daily_research,
        )
        from src.application.services.learning.live_preparation import (
            BERTO_CHANNEL,
            persist_live_learning,
            reuse_audit_terms,
            review_live_preparation,
            validate_package_research,
        )

        research = validate_package_research(research, state)
        context = state["context"]
        research = reuse_audit_terms(
            context=context, research=research, channel_id=state["channel_id"]
        )
        metadata_context = {
            **context,
            "channel_id": state["channel_id"],
            "live_id": state.get("live_id"),
        }
        reference_live = (
            state["channel_id"] == BERTO_CHANNEL
            and str(context.get("game") or "").casefold() == "arma reforger"
        )
        preserved_title = False
        if reference_live and state.get("phase") == "LIVE_ACTIVE" and not context.get("title"):
            prior = Path(str(state.get("live_package") or ""))
            if prior.is_file() and hashlib.sha256(prior.read_bytes()).hexdigest() == state.get(
                "live_api_package_sha256"
            ):
                previous = read_json(prior)
                if (
                    previous.get("metadata", {}).get("title")
                    and state.get("live_result", {}).get("status") in VERIFIED
                ):
                    metadata_context["title"] = previous["metadata"]["title"]
                    preserved_title = True
        metadata = build_live_metadata(context=metadata_context, research=research)
        if preserved_title:
            metadata["title_source"] = "verified_active"
        # The daily packaging order does not authorize changing existing languages.
        metadata.update(default_language=None, default_audio_language=None)
        art = _prior_art(state, "live")
        summary = summarize_daily_research(research)
        if "historical_search_terms" in research:
            summary["historical_search_terms"] = research["historical_search_terms"]
        evidence = {
            name: summary.get(name) for name in ("counts", "provenance", "analytics", "vidiq")
        }
        directory = self.store.directory(state["session_id"])
        thumbnail_prompts = {
            kind: read_json(path)
            for kind in ART_KINDS
            if (path := directory / f"prompts-{kind}.json").is_file()
        }
        packaging = review_packaging(
            "live", metadata, thumbnail_prompts.get("live", {}), summary["live_packaging_advisory"]
        )
        preparation = (
            review_live_preparation(metadata, research, packaging, art) if reference_live else {}
        )
        package = _package(
            directory,
            "live",
            {
                "channel_id": state["channel_id"],
                "session_id": state["session_id"],
                "run_id": state["run_id"],
                "kind": "live",
                "created_at": state["created_at"],
                "local_date": state["date"],
                "context": context,
                "metadata": metadata,
                "research": summary,
                "thumbnail_prompts": thumbnail_prompts,
                "thumbnail_path": art.get("path") if art.get("valid") else None,
                "thumbnail_sha256": art.get("sha256") if art.get("valid") else None,
                "thumbnail_policy": "custom" if art.get("valid") else "keep_current",
                "report": {
                    "status": "READY_FOR_REVIEW",
                    "research_status": "COMPLETA" if research.get("complete") else "INCOMPLETA",
                    "research_error": None
                    if research.get("complete")
                    else (research.get("error_message") or research.get("error")),
                    "research_attempts": research.get("attempts"),
                    "evidence": evidence,
                    "packaging_review": packaging,
                    **preparation,
                },
            },
        )
        persist_live_learning(package_path=package, base_dir=self.store.root.parent / "learning")
        if state.get("live_package") != str(package):
            state["live_package"] = str(package)
            state.pop("live_order", None)
            state.pop("live_result", None)
            self.store.save(state)
        return package

    def attach_art(
        self,
        session_id: str,
        *,
        path: Path,
        kind: str,
        candidate_id: str | None,
        attestation: dict | None = None,
        owner_confirmed: bool = False,
    ) -> dict:
        from src.application.services.daily_visuals import validate_daily_art

        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if state["phase"] in TERMINAL_STATES:
                raise DailySessionError("A sessão já foi publicada.")
            if owner_confirmed:
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                attestation = {
                    "sha256": digest,
                    "reviewer": "owner_cli",
                    "quality_verified": True,
                    "official_logos_verified": True,
                    "signature_verified": True,
                }
            art = validate_daily_art(
                path.resolve(),
                kind=ART_KINDS[kind],
                context={**state["context"], "art_attestation": attestation},
            )
            if art.get("valid"):
                if candidate_id and state["candidates"].get(candidate_id, {}).get("kind") != kind:
                    raise DailySessionError(
                        "O ID informado não identifica um candidato do formato indicado."
                    )
                if not candidate_id and kind != "live":
                    candidates = [
                        row for row in state["candidates"].values() if row["kind"] == kind
                    ]
                    if len(candidates) != 1:
                        raise DailySessionError(
                            "Informe o ID do candidato para associar a arte ao conteúdo correto."
                        )
                    candidate_id = candidates[0]["candidate_id"]
                state.setdefault("art", {})[candidate_id or kind] = art
                self.store.save(state)
                if kind == "live" and not state.get("ended_at"):
                    research_path = self.store.directory(session_id) / "research.json"
                    if research_path.is_file():
                        self._live_package(state, read_json(research_path))
                    elif state.get("live_package"):
                        self._live_package(
                            state, read_json(Path(state["live_package"]))["research"]
                        )
            result = {"session_id": session_id, "candidate_id": candidate_id, "art": art}
            if (
                art.get("valid")
                and kind == "live"
                and not state.get("ended_at")
                and state.get("live_package")
            ):
                result.update(live_package_preview(Path(state["live_package"])))
            return result

    def live_studio_status(self, session_id: str, *, receipt: dict | None = None) -> dict:
        from src.application.services.live_studio_handoff import (
            build_live_studio_handoff,
            record_live_studio_receipt,
        )

        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if receipt is not None:
                handoff = record_live_studio_receipt(
                    state, self.store.directory(session_id), receipt
                )
                self.store.save(state)
                return handoff
            return build_live_studio_handoff(state)

    def activate(
        self,
        session_id: str,
        *,
        publication: Any,
        wait_seconds: int,
        recovery_approval_sha256: str | None = None,
    ) -> dict:
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if state.get("ended_at"):
                raise DailySessionError("A sessão já foi encerrada.")
            from src.application.services.live_studio_handoff import build_live_studio_handoff

            if state.get("recovery") is not None:
                prior_package = Path(state.get("live_package") or "")
                if (
                    not recovery_approval_sha256
                    or not prior_package.is_file()
                    or hashlib.sha256(prior_package.read_bytes()).hexdigest()
                    != recovery_approval_sha256
                ):
                    raise DailySessionError(
                        "Recuperação exige recover-live apply com hash exato aprovado."
                    )
            elif recovery_approval_sha256 is not None:
                raise DailySessionError("Aprovação de recuperação não se aplica à sessão normal.")

            prior_verified = state.get("live_result", {}).get("status") in VERIFIED
            if prior_verified and state.get("recovery") is not None:
                record, _ = publication.ledger.load_package(state["live_order"])
                exact = (
                    record.get("channel_id") == state["channel_id"]
                    and record.get("payload_sha256") == recovery_approval_sha256
                    and record.get("target")
                    == state["recovery"].get("target_video_id")
                    == state.get("live_id")
                    and state["live_result"].get("video_id") == state.get("live_id")
                    and state["live_result"].get("metadata_readback_matches") is True
                    and state["live_result"].get("thumbnail_readback_matches") is True
                )
                if not exact:
                    raise DailySessionError(
                        "Readback/ordem de recuperação divergente; conciliação obrigatória."
                    )
                if (
                    record.get("finalized_at")
                    and state.get("live_api_package_sha256") != recovery_approval_sha256
                ):
                    return {
                        "session_id": session_id,
                        "status": "PENDING_RECOVERY_READBACK",
                        "api_status": "HISTORICAL_VERIFIED",
                        "reason": "Ordem finalizada sem digest durável correspondente; conciliação obrigatória.",
                        "studio_handoff": build_live_studio_handoff(state),
                    }
                # Unfinalized VERIFIED is a crash window: resume this exact order
                # through its existing gateway receipts, never return final success.
                prior_verified = bool(record.get("finalized_at"))
            if prior_verified:
                if state.get("recovery") is not None and state["phase"] == "PREPARED":
                    # Crash after finalizing the exact order, before the phase
                    # transition: recover the durable API proof, not a new write.
                    handoff = build_live_studio_handoff({**state, "phase": "LIVE_ACTIVE"})
                    state["live_studio"] = handoff
                    self.store.record(
                        state,
                        "live ativa",
                        "LIVE_ACTIVE",
                        result={
                            "api_status": "VERIFIED",
                            "status": handoff["status"],
                            "studio_handoff": handoff,
                        },
                    )
                else:
                    handoff = build_live_studio_handoff(state)
                    state["live_studio"] = handoff
                    self.store.save(state)
                current_api = (
                    handoff["package_sha256"] is not None
                    and state.get("live_api_package_sha256") == handoff["package_sha256"]
                )
                if not current_api:
                    return {
                        "session_id": session_id,
                        "live_id": state.get("live_id"),
                        "status": "STUDIO_ASSISTED_PENDING",
                        "api_status": "HISTORICAL_VERIFIED",
                        "reason": "Revisão atual não corresponde ao readback API anterior; confirme novo pacote/ordem exata.",
                        "studio_handoff": handoff,
                    }
                return {
                    "session_id": session_id,
                    **state["live_result"],
                    "api_status": state["live_result"]["status"],
                    "status": handoff["status"],
                    "studio_handoff": handoff,
                }
            if not state.get("live_package"):
                raise DailySessionError(
                    "O pacote da live ainda não está pronto. Retome `preparar a live`."
                )
            package = Path(state["live_package"])
            directory = self.store.directory(session_id)
            if package != _package_path(directory, "live", read_json(package)):
                self.store.record(
                    state,
                    "live ativa",
                    state["phase"],
                    result={"reason": "PACKAGE_HASH_MISMATCH"},
                    error="FAILED_BLOCKING",
                )
                return {
                    "session_id": session_id,
                    "status": "FALHA_BLOQUEANTE",
                    "reason": "O pacote preparado da live foi alterado.",
                }
            applied_digest = hashlib.sha256(package.read_bytes()).hexdigest()
            try:
                if state.get("recovery") is not None:
                    order_id = publication.register_live(
                        channel_id=state["channel_id"],
                        session_id=session_id,
                        package_path=package,
                        recovery_approval_sha256=recovery_approval_sha256,
                    )
                else:
                    order_id = publication.register_live(
                        channel_id=state["channel_id"], session_id=session_id, package_path=package
                    )
                state["live_order"] = order_id
                self.store.save(state)
                result = publication.apply_live(
                    order_id=order_id, session_id=session_id, wait_seconds=wait_seconds
                )
            except (OSError, RuntimeError, ValueError) as exc:
                # apply_live persists binding before the first mutation. Never
                # overwrite its authoritative state with the pre-call snapshot.
                state = self.store.load(session_id)
                self.store.record(
                    state,
                    "live ativa",
                    state["phase"],
                    result={"reason": type(exc).__name__},
                    error="FAILED_BLOCKING"
                    if isinstance(exc, ValueError)
                    else "FAILED_RECOVERABLE",
                )
                raise
            state = self.store.load(session_id)
            state["live_result"] = result
            if result.get("live_id") or result.get("video_id"):
                state["live_id"] = result.get("live_id") or result["video_id"]
            verified = result.get("status") in VERIFIED
            if (
                verified
                and package.is_file()
                and hashlib.sha256(package.read_bytes()).hexdigest() == applied_digest
            ):
                state["live_api_package_sha256"] = applied_digest
            handoff = build_live_studio_handoff(
                {**state, "phase": "LIVE_ACTIVE" if verified else state["phase"]}
            )
            state["live_studio"] = handoff
            outward = {**result, "api_status": result.get("status"), "studio_handoff": handoff}
            if verified:
                outward["status"] = handoff["status"]
            self.store.record(
                state,
                "live ativa",
                "LIVE_ACTIVE" if verified else state["phase"],
                result=outward,
                error=None if verified else "FAILED_RECOVERABLE",
            )
            return {"session_id": session_id, **outward}

    def finish(self, session_id: str, *, sources: Sequence[Path], live_id: str | None) -> dict:
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if state["phase"] in TERMINAL_STATES:
                finish_result = state.get(
                    "finish_result", {"session_id": session_id, "status": state["phase"]}
                )
                if not isinstance(finish_result, dict):
                    raise DailySessionError("O resultado final da sessão deve ser um objeto.")
                from src.application.services.live_studio_handoff import build_live_studio_handoff

                return {**finish_result, "studio_handoff": build_live_studio_handoff(state)}
            if live_id:
                if not VIDEO_ID.fullmatch(live_id) or state.get("live_id") not in {None, live_id}:
                    raise DailySessionError("A live informada não corresponde à sessão.")
                state["live_id"] = live_id
            state["ended_at"] = state.get("ended_at") or datetime.now(UTC).isoformat()
            self._remember_sources(state, sources)
            directory = self.store.directory(session_id)
            if (directory / "research.json").is_file():
                self.store.register_temporary(state, directory / "research-summary.json")
                self._seal_research(directory, read_json(directory / "research.json"))
                state["research_path"] = str(directory / "research-summary.json")
            for relative in tuple(state["temporary_artifacts"]):
                if relative.startswith("research-") and relative != "research-summary.json":
                    (directory / relative).unlink(missing_ok=True)
            self.store.save(state)
            self._resolve_source_live(state)
            source = self._select_source(state)
            result = {
                "session_id": session_id,
                "status": "LIVE_ENCERRADA",
                "live_id": state.get("live_id"),
                "live_source_resolution": state.get("live_source_resolution"),
                "source": source,
                "source_status": "DISPONÍVEL"
                if source
                else "AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO",
            }
            from src.application.services.live_studio_handoff import build_live_studio_handoff

            state["live_studio"] = build_live_studio_handoff(state)
            result["studio_handoff"] = state["live_studio"]
            state["finish_result"] = result
            phase = "POST_PROCESSING" if state["phase"] == "POST_PROCESSING" else "LIVE_FINISHED"
            self.store.record(
                state,
                "live finalizou",
                phase,
                result=result,
                error=None if source else "FAILED_RECOVERABLE",
            )
            return result

    def _resolve_source_live(self, state: dict) -> None:
        if state.get("live_id"):
            return

        starts: dict[str, str] = {}

        async def detect() -> set[str]:
            client = await self.read_client()
            own = await client.get_authenticated_channel()
            if own.youtube_channel_id != state["channel_id"]:
                raise DailySessionError("A conta conectada pertence a outro canal.")
            matches = set()
            for status in ("active", "completed"):
                for broadcast in await client.list_live_broadcasts(
                    broadcast_status=status, max_results=25
                ):
                    start = broadcast.get("actual_start")
                    target = broadcast.get("broadcast_id") or ""
                    if not start or not VIDEO_ID.fullmatch(target):
                        continue
                    when = datetime.fromisoformat(start.replace("Z", "+00:00"))
                    if (
                        when.tzinfo
                        and when.astimezone(SAO_PAULO).date().isoformat() == state["date"]
                    ):
                        matches.add(target)
                        starts[target] = when.isoformat()
            return matches

        try:
            matches = asyncio.run(detect())
        except Exception as exc:
            state["live_source_resolution"] = {
                "status": "UNAVAILABLE",
                "reason": type(exc).__name__,
            }
            return
        if len(matches) == 1:
            state["live_id"] = matches.pop()
            start = starts.get(state["live_id"])
            if start:
                created = _parse_time(state.get("created_at"))
                started = _parse_time(start)
                if (
                    created is not None
                    and started is not None
                    and created.tzinfo is not None
                    and started.tzinfo is not None
                    and created <= started
                ):
                    state["live_studio_binding"] = {
                        "target": {
                            "session_id": state["session_id"],
                            "channel_id": state["channel_id"],
                            "video_id": state["live_id"],
                        },
                        "method": "AUTHENTICATED_BROADCAST_RESOLUTION",
                        "session_date": state["date"],
                        "actual_start": start,
                    }
            state.pop("live_source_resolution", None)
        else:
            state["live_source_resolution"] = {
                "status": "AMBIGUOUS" if matches else "NOT_FOUND",
                "matches": sorted(matches),
            }

    def _remember_sources(self, state: dict, sources: Sequence[Path]) -> None:
        if sources:
            state["sources"] = list(
                dict.fromkeys([*state["sources"], *(str(path.resolve()) for path in sources)])
            )

    def _select_source(self, state: dict) -> dict | None:
        from src.application.services.daily_ingestion import select_recording

        prior = state.get("source")
        if prior and any(row.get("order_id") for row in state["candidates"].values()):
            return prior if Path(prior["path"]).is_file() else None
        try:
            window = {}
            if os.getenv("DAILY_RECORDINGS_ROOT"):
                # Flat OBS folder (spec 016): only recordings written after preparation.
                window["not_before"] = _parse_time(state.get("created_at"))
            selected = select_recording(
                sources=[Path(name) for name in state["sources"]],
                session_dir=self.store.directory(state["session_id"]),
                session_id=state["session_id"],
                live_id=state.get("live_id"),
                **window,
            )
        except (ValueError, RuntimeError, OSError) as exc:
            state["source_error"] = type(exc).__name__
            return None
        state.pop("source_error", None)
        if selected:
            if prior and prior["sha256"] != selected["sha256"]:
                state["candidates"].clear()
                state["formats"].clear()
                state.pop("source_chapters", None)
            state["source"] = selected
        return selected

    def prepare_media(
        self,
        session_id: str,
        *,
        kinds: Sequence[str],
        sources: Sequence[Path],
        required_studio: Sequence[str],
        reopen: bool = False,
        shorts_limit: int | None = None,
    ) -> dict:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        from src.application.services.daily_agents import enrich_market_analysis, review_packaging
        from src.application.services.daily_chapters import chapter_summary
        from src.application.services.daily_media import prepare_daily_media
        from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID

        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if state["phase"] in TERMINAL_STATES:
                if not (reopen and state.get("ended_at")):
                    return {"session_id": session_id, "status": state["phase"], "formats": {}}
                # Owner-ordered: published/cleaned candidates and their results stay.
                self.store.record(
                    state,
                    "reabrir derivados",
                    "POST_PROCESSING",
                    result={"reopened_from": state["phase"]},
                )
            if not state.get("ended_at"):
                # Keep blocking preparar os cortes before live finalizou, but record as status not exception
                self.store.record(
                    state,
                    "preparar derivados",
                    state["phase"],
                    result={"reason": "Session not yet finished with live finalizou"},
                    error="FAILED_BLOCKING",
                )
                return {
                    "session_id": session_id,
                    "status": "AGUARDANDO_FIM_DA_LIVE",
                    "reason": "Encerre a sessão com `live finalizou` para usar a fonte completa.",
                }
            self._remember_sources(state, sources)
            source = self._select_source(state)
            self.store.record(
                state,
                "preparar derivados",
                "POST_PROCESSING",
                inputs={"formats": list(kinds)},
                error=None if source else "FAILED_RECOVERABLE",
            )
            if not source:
                return {
                    "session_id": session_id,
                    "status": "AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO",
                    "source_error": state.get("source_error"),
                }
            research = self._research(state)
            advisory = asyncio.run(
                enrich_market_analysis(research, root=self.store.root, kinds=tuple(kinds))
            )
            directory = self.store.directory(session_id)
            outcomes: dict[str, _MediaOutcome] = {}
            for path in (
                directory / "media" / "analysis",
                directory / "media" / "analysis-proxies",
                directory / "media" / "working",
            ):
                self.store.register_temporary(state, path)
            from src.application.services.live_priority_markers import windows_for_source

            priority_by_format = {
                kind: windows_for_source(self.store.root.parent, state, source, kind)
                for kind in kinds
            }
            # Spec 007 RF-06: Shorts per live of the post-live policy; absent when not given.
            limit = {} if shorts_limit is None else {"shorts_limit": int(shorts_limit)}
            with ThreadPoolExecutor(max_workers=len(kinds)) as executor:
                pending = {
                    executor.submit(
                        prepare_daily_media,
                        source=source,
                        # Spec 002 RF-05: speech evidence (local Whisper) ranks Shorts.
                        context={
                            **state["context"],
                            "enable_whisper": True,
                            "live_id": state.get("live_id"),
                            "channel_id": state["channel_id"],
                            "priority_windows": priority_by_format[kind],
                            **limit,
                        },
                        kind=kind,
                        work_dir=directory / "media",
                        research=research,
                    ): kind
                    for kind in kinds
                }
                for future in as_completed(pending):
                    kind = pending[future]
                    try:
                        candidates = future.result()
                        results = []
                        for candidate in candidates:
                            item = dict(candidate)
                            key = item["candidate_id"]
                            if not isinstance(key, str) or not SESSION_ID.fullmatch(key):
                                raise DailySessionError("Identificador de candidato inválido.")
                            if key in state["candidates"]:
                                prior = state["candidates"][key]
                                if prior["video_sha256"] != item["video_sha256"] and prior.get(
                                    "order_id"
                                ):
                                    raise DailySessionError(
                                        "A mídia de candidato já autorizado mudou."
                                    )
                                if prior.get("order_id"):
                                    results.append(prior)
                                    continue
                            item["kind"] = kind
                            item["live_id"] = state.get("live_id")
                            cover = self._derivative_cover(state, kind)
                            if cover:
                                state.setdefault("art", {})[key] = cover
                            item["studio"] = []
                            item["report"] = {
                                "status": "READY_FOR_REVIEW",
                                "evidence": item.get("evidence"),
                                "quality": item.get("qc") or item.get("quality"),
                            }
                            if kind == "shorts":
                                from src.application.services.shorts_editorial_gate import (
                                    short_review_reasons,
                                )

                                reasons = short_review_reasons(item)
                                if reasons:
                                    item["report"]["status"] = "REVIEW_REQUIRED"
                                    item["report"]["review_reasons"] = reasons
                            prompts = self._prompts(
                                state,
                                kind,
                                evidence=item["title"],
                                candidate_id=key,
                                research=research,
                            )
                            item["report"]["packaging_review"] = review_packaging(
                                kind, item, prompts, advisory
                            )
                            item["thumbnail_prompts"] = str(
                                directory / f"prompts-{kind}-{key}.json"
                            )
                            state["candidates"][key] = item
                            results.append(item)
                        if results:
                            active_ids = {item["candidate_id"] for item in results}
                            stale_ids = [
                                key
                                for key, row in state["candidates"].items()
                                if row["kind"] == kind
                                and key not in active_ids
                                and not row.get("order_id")
                            ]
                            for key in stale_ids:
                                del state["candidates"][key]
                        outcomes[kind] = {
                            "status": (
                                "REVIEW_REQUIRED"
                                if results
                                and kind == "shorts"
                                and any(
                                    item.get("report", {}).get("status") == "REVIEW_REQUIRED"
                                    for item in results
                                )
                                else "READY_FOR_REVIEW"
                                if results
                                else "SEM_TRECHOS_ELEGÍVEIS"
                            ),
                            "candidates": [self._candidate_summary(item) for item in results],
                        }
                        if kind == "shorts" and state["channel_id"] == BERTO_EDITORIAL_CHANNEL_ID:
                            plan = (
                                directory
                                / "media"
                                / "analysis"
                                / source["sha256"]
                                / "narrative-plan.json"
                            )
                            if plan.is_file():
                                json.loads(plan.read_text(encoding="utf-8"))
                                outcomes[kind]["narrative"] = {
                                    "status": "RENDER_REVIEW_REQUIRED"
                                    if results
                                    else "REVIEW_REQUIRED",
                                    "manifest": str(plan),
                                    "upload_allowed": False,
                                }
                                state["short_narrative_plan"] = outcomes[kind]["narrative"]
                        if kind == "shorts":
                            # The target of three never exceeds the limit asked for.
                            target = min(3, limit.get("shorts_limit", 3))
                            outcomes[kind]["shortfall"] = max(0, target - len(results))
                    except Exception as exc:
                        logger.warning("Preparação de %s falhou (%s)", kind, type(exc).__name__)
                        outcomes[kind] = {"status": "PENDENTE", "reason": type(exc).__name__}
                    state["formats"][kind] = outcomes[kind]["status"]
                    self.store.save(state)
            source_chapters = chapter_summary(
                directory / "media" / "chapters.json", source_sha256=source["sha256"]
            )
            state["source_chapters"] = source_chapters or {
                "status": "UNAVAILABLE",
                "reason": "SOURCE_CHAPTER_REPORT_NOT_AVAILABLE",
            }
            result = {
                "session_id": session_id,
                "formats": outcomes,
                "source_chapters": state["source_chapters"],
            }
            self.store.record(
                state,
                "preparar derivados",
                "POST_PROCESSING",
                result=result,
                error="FAILED_RECOVERABLE"
                if any(outcome["status"] == "PENDENTE" for outcome in outcomes.values())
                else None,
            )
            return result

    @staticmethod
    def _candidate_summary(row: dict) -> dict:
        summary = {
            key: row.get(key)
            for key in (
                "candidate_id",
                "kind",
                "title",
                "video_path",
                "thumbnail_prompts",
                "studio",
                "result",
            )
        }
        if "chapters" in row:
            summary["chapters"] = row["chapters"]
        if row.get("report", {}).get("status") == "REVIEW_REQUIRED":
            summary["status"] = "REVIEW_REQUIRED"
            summary["review_reasons"] = row["report"].get("review_reasons", [])
        return summary

    def require_publication_allowed(self) -> None:
        """Fail closed before opening a publication adapter or reading remote slots."""
        require_daily_publication_allowed(self.store.channel_id)

    def publish(
        self,
        session_id: str,
        *,
        publication: Any,
        kinds: Sequence[str],
        privacy: str | None,
        publish_at: str | None,
        required_studio: Sequence[str],
        wait_seconds: int = 120,
        candidate_id: str | None = None,
        pin_comment_id: str | None = None,
        slots: dict[str, str] | None = None,
    ) -> dict:
        require_daily_publication_allowed(self.store.channel_id)
        if required_studio or pin_comment_id:
            raise DailySessionError("O Studio é manual no ciclo diário.")
        with self.store.lock(session_id):
            state = self.store.load(session_id)
            if state["phase"] == "CLEANED":
                results = {}
                for key, row in state.get("candidates", {}).items():
                    if (candidate_id and key != candidate_id) or (
                        kinds and row["kind"] not in kinds
                    ):
                        continue
                    existing_id = row.get("existing_video_id") or row.get("result", {}).get(
                        "video_id"
                    )
                    path = row.get("existing_package_path")
                    if not existing_id or not path:
                        continue
                    try:
                        reviewed = read_json(Path(path))
                        when = publish_at or (slots or {}).get(key) or reviewed.get("publish_at")
                        if when != reviewed.get("publish_at"):
                            path = _package(
                                self.store.directory(session_id),
                                key,
                                {**reviewed, "publish_at": when},
                            )
                        applied = self._publish_existing_candidate(
                            state,
                            publication=publication,
                            candidate_id=key,
                            package_path=str(path),
                            video_id=existing_id,
                        )
                        results.update(applied["results"])
                    except (OSError, ValueError, RuntimeError) as exc:
                        results[key] = {"status": "PENDENTE", "error_message": _error_message(exc)}
                if results:
                    return self._with_studio_tasks(
                        state,
                        {"session_id": session_id, "status": "LOTE_PROCESSADO", "results": results},
                    )
            if state["phase"] == "PUBLISHED":
                self._consolidate(state)
            if state["phase"] == "CLEANED":
                return self._with_studio_tasks(state, state["publish_result"])
            if not state.get("ended_at"):
                raise DailySessionError("Encerre a sessão antes de publicar os derivados.")
            if candidate_id and candidate_id not in state["candidates"]:
                raise DailySessionError("O ID informado não identifica um candidato da sessão.")
            self._resolve_source_live(state)
            self.store.save(state)
            # Record live_id resolution status if it couldn't be auto-detected
            if not state.get("live_id") and state.get("live_source_resolution"):
                # Ambiguous or not found, but proceed with publishing candidates
                # They will record individual failures if live_id is required
                logger.warning(
                    "Live ID auto-detection: %s",
                    state.get("live_source_resolution", {}).get("status"),
                )
            directory = self.store.directory(session_id)
            if state["phase"] == "LIVE_FINISHED":
                self.store.record(state, "publicar", "POST_PROCESSING")
            results = {}
            orders = {}
            for key, row in state["candidates"].items():
                if (kinds and row["kind"] not in kinds) or (candidate_id and key != candidate_id):
                    continue
                if row.get("result", {}).get("status") in VERIFIED:
                    results[key] = row["result"]
                    continue
                if row["kind"] == "shorts" and not row.get("existing_video_id"):
                    from src.application.services.shorts_editorial_gate import short_review_reasons

                    reasons = short_review_reasons(row)
                    if reasons:
                        results[key] = {"status": "REVIEW_REQUIRED", "review_reasons": reasons}
                        continue
                if row.get("report", {}).get("status") != "READY_FOR_REVIEW":
                    continue
                try:
                    art = _prior_art(state, row["kind"], key)
                    if not art.get("valid"):
                        art = self._derivative_cover(state, row["kind"])
                    _declare_candidate_language(row, state["context"].get("game"))
                    intent = {
                        key: value
                        for key, value in row.items()
                        if key not in {"order_id", "result", "release", "studio"}
                    }
                    # Check quality evaluation - if it has failures, downgrade to private instead of blocking
                    packaging_review = row.get("report", {}).get("packaging_review", {})
                    has_quality_issues = packaging_review and any(
                        not v for k, v in packaging_review.items() if isinstance(v, bool)
                    )
                    final_privacy = privacy or row.get("release", {}).get("final_privacy", "public")
                    row_publish_at = (slots or {}).get(key)
                    no_art_hold = False
                    if not art.get("valid") and row["kind"] in LONG_FORMATS_NEED_ART:
                        # Long formats without a validated thumbnail wait privately for
                        # `anexar thumbnail`; they are never scheduled or made public.
                        final_privacy = "private"
                        row_publish_at = None
                        no_art_hold = True
                    # Downgrade to private if quality gate has issues, never block
                    if has_quality_issues and final_privacy != "private":
                        final_privacy = "private"
                        logger.warning(
                            "Quality gate issues detected for %s; downgrading to private", key
                        )
                    intent.update(
                        {
                            "channel_id": state["channel_id"],
                            "session_id": session_id,
                            "run_id": state["run_id"],
                            "local_date": state["date"],
                            "live_id": state["live_id"],
                            "studio_policy": "manual",
                            "category_id": row.get("category_id") or "20",
                            "thumbnail_path": art.get("path") if art.get("valid") else None,
                            "thumbnail_sha256": art.get("sha256") if art.get("valid") else None,
                            "thumbnail_policy": "custom"
                            if art.get("valid")
                            else "platform_default",
                            "final_privacy": final_privacy,
                            "publish_at": None
                            if no_art_hold
                            else publish_at
                            or row_publish_at
                            or (
                                row.get("release", {}).get("publish_at")
                                if privacy is None
                                else None
                            ),
                        }
                    )
                    package = _package(directory, key, intent)
                    order_id = publication.register_candidate(
                        channel_id=state["channel_id"],
                        session_id=session_id,
                        live_id=state["live_id"],
                        package_path=package,
                    )
                    row.update(
                        {
                            "order_id": order_id,
                            "release": {
                                "path": str(package),
                                "final_privacy": intent["final_privacy"],
                                "publish_at": intent["publish_at"],
                            },
                        }
                    )
                    orders[key] = order_id
                    self.store.save(state)
                except Exception as exc:
                    logger.warning(
                        "Registro de publicação de %s falhou (%s)", key, _error_message(exc)
                    )
                    results[key] = {
                        "status": "FAILED_BLOCKING" if isinstance(exc, ValueError) else "PENDENTE",
                        "reason": type(exc).__name__,
                        "error_message": _error_message(exc),
                    }
            deadline = time.monotonic() + wait_seconds
            while orders:
                processing = {}
                for key, order_id in orders.items():
                    try:
                        existing = state["candidates"][key].get("existing_video_id")
                        if existing:
                            results[key] = publication.publish_existing_candidate(
                                order_id=order_id, session_id=session_id, video_id=existing
                            )
                        else:
                            results[key] = publication.publish_candidate(
                                order_id=order_id, session_id=session_id
                            )

                    except Exception as exc:
                        logger.warning("Publicação de %s pendente (%s)", key, _error_message(exc))
                        results[key] = {
                            "error_message": _error_message(exc),
                            "status": "FAILED_BLOCKING"
                            if isinstance(exc, ValueError)
                            else "PENDENTE",
                            "reason": type(exc).__name__,
                        }
                    state["candidates"][key]["result"] = results[key]
                    self.store.save(state)
                    if results[key]["status"] == "PENDING_PROCESSING":
                        processing[key] = order_id
                remaining = deadline - time.monotonic()
                if not processing or remaining <= 0:
                    break
                time.sleep(min(10, remaining))
                orders = processing
            result = {
                "session_id": session_id,
                "results": results,
                "status": "SEM_CANDIDATOS_ELEGÍVEIS" if not results else "LOTE_PROCESSADO",
            }
            all_verified = bool(state["candidates"]) and all(
                row.get("result", {}).get("status") in VERIFIED
                for row in state["candidates"].values()
            )
            complete = results and all_verified and "PENDENTE" not in state["formats"].values()
            if complete:
                state["publish_result"] = {
                    **result,
                    "results": {key: row["result"] for key, row in state["candidates"].items()},
                }
                self.store.record(state, "publicar", "PUBLISHED", result=state["publish_result"])
                self._consolidate(state)
                return self._with_studio_tasks(state, state["publish_result"])
            failure = None
            if results:
                failure = (
                    "FAILED_BLOCKING"
                    if all(row["status"] == "FAILED_BLOCKING" for row in results.values())
                    else "FAILED_RECOVERABLE"
                )
            self.store.record(
                state,
                "publicar",
                state["phase"],
                result=result,
                error=failure,
            )
            return self._with_studio_tasks(state, result)

    def _with_studio_tasks(self, state: dict, result: dict) -> dict:
        """Copy of a `publicar` result plus the manual Studio tasks of its Shorts.

        Spec 007 RF-11. Derived when the result is returned and never stored, so
        no package, hash or session record depends on it.
        """
        from src.application.services.daily_studio import related_video_tasks

        shorts = [
            {
                "candidate_id": key,
                "video_id": outcome.get("video_id"),
                "live_id": state.get("live_id"),
            }
            for key, outcome in (result.get("results") or {}).items()
            if isinstance(outcome, dict)
            and outcome.get("status") in VERIFIED
            and outcome.get("video_id") != state.get("live_id")
            and (state.get("candidates") or {}).get(key, {}).get("kind") == "shorts"
        ]
        try:
            tasks = related_video_tasks(shorts, sessions=self.store.all() if shorts else ())
        except Exception as exc:
            # Another session that cannot be read never fails a finished publication;
            # the Shorts then point to their source live, as before.
            logger.warning(
                "Vídeo da semana indisponível para as tarefas do Studio (%s)", _error_message(exc)
            )
            tasks = related_video_tasks(shorts)
        handoff = {**result, "tarefas_studio": tasks}
        from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID
        from src.application.services.daily_studio import studio_capability_checklist

        # Only the reference profile adopts spec 033. The receipt does not
        # establish live Studio access or the effective processing/privacy state.
        if state.get("channel_id") == self.store.channel_id == BERTO_EDITORIAL_CHANNEL_ID:
            checklist = []
            for key, outcome in (result.get("results") or {}).items():
                row = (state.get("candidates") or {}).get(key, {})
                if (
                    not isinstance(outcome, dict)
                    or outcome.get("status") not in VERIFIED
                    or row.get("kind") not in {"shorts", "cuts", "gameplay"}
                ):
                    continue
                candidate_video = outcome.get("video_id")
                if candidate_video == state.get("live_id") or not candidate_video:
                    continue
                related = next(
                    (task["related_video_id"] for task in tasks if task["candidate_id"] == key),
                    None,
                )
                try:
                    checklist.extend(
                        studio_capability_checklist(
                            channel_id=state["channel_id"],
                            video_id=candidate_video,
                            kind=row["kind"],
                            artifacts={"related_video": {"related_video_id": related}}
                            if related
                            else {},
                        )
                    )
                except ValueError:
                    # A malformed local receipt is not an actionable target.
                    continue
            handoff["checklist_studio"] = checklist
        return handoff

    def _publish_existing_candidate(
        self,
        state: dict,
        *,
        publication: Any,
        candidate_id: str,
        package_path: str,
        video_id: str,
    ) -> dict:
        row = state["candidates"][candidate_id]
        order_id = publication.register_candidate(
            channel_id=state["channel_id"],
            session_id=state["session_id"],
            live_id=state["live_id"],
            package_path=package_path,
        )
        row["existing_order_id"] = order_id
        self.store.save(state)
        result = publication.publish_existing_candidate(
            order_id=order_id,
            session_id=state["session_id"],
            video_id=video_id,
        )
        row["result"] = result
        self.store.save(state)
        return {
            "session_id": state["session_id"],
            "results": {candidate_id: result},
            "status": "LOTE_PROCESSADO",
        }

    def _consolidate(self, state: dict) -> None:
        rows = state["candidates"].values()
        if (
            not rows
            or "PENDENTE" in state["formats"].values()
            or any(row.get("result", {}).get("status") not in VERIFIED for row in rows)
        ):
            return
        directory = self.store.directory(state["session_id"])
        summary_path = directory / "research-summary.json"
        summary = read_json(summary_path) if summary_path.is_file() else {}
        base = self.store.root.parent / "learning"
        with file_lock(base / ".daily-learning.lock"):
            ensure_all_ledgers_exist(base_dir=base)
            for row in rows:
                format_ledger = (
                    "shorts_performance" if row["kind"] == "shorts" else "video_performance"
                )
                for ledger in ("channel_performance", "seo_packaging", format_ledger):
                    record_observation(
                        ledger,
                        f"daily:{row['candidate_id']}",
                        value=None,
                        source="VERIFIED_PUBLICATION",
                        evidence_id=row["video_sha256"],
                        dimensions={
                            "format": row["kind"],
                            "video_id": row["result"].get("video_id"),
                            "status": row["result"]["status"],
                            "game": state["context"]["game"],
                        },
                        base_dir=base,
                    )
            record_observation(
                "market_benchmarks",
                f"daily:{state['session_id']}",
                value=None,
                source="DAILY_RESEARCH",
                evidence_id=state["session_id"],
                dimensions={"counts": summary.get("counts"), "game": state["context"]["game"]},
                base_dir=base,
            )
            if state.get("live_result", {}).get("status") in VERIFIED:
                record_observation(
                    "live_performance",
                    f"daily:{state['session_id']}",
                    value=None,
                    source="VERIFIED_LIVE_PACKAGE",
                    evidence_id=state["session_id"],
                    dimensions={"live_id": state["live_id"], "game": state["context"]["game"]},
                    base_dir=base,
                )
        removed = []
        for relative in state["temporary_artifacts"]:
            path = directory / relative
            if (
                path == directory
                or path.is_symlink()
                or not path.resolve().is_relative_to(directory)
            ):
                continue
            if path.is_dir():
                shutil.rmtree(path)
                removed.append(relative)
            elif path.is_file():
                path.unlink()
                removed.append(relative)
        if summary_path.is_file():
            summary_path.unlink()
            removed.append("research-summary.json")
        state.pop("research_path", None)
        state["cleaned_at"] = datetime.now(UTC).isoformat()
        state["publish_result"].update(phase="CLEANED", cleaned_at=state["cleaned_at"])
        self.store.record(state, "limpeza", "CLEANED", result={"removed": removed})


def _parse_time(value):
    """ISO timestamp of the session (``created_at``) as an aware datetime, or None."""
    from datetime import datetime

    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None
