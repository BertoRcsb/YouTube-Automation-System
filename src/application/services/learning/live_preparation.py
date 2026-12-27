"""Spec 033: local, versioned evidence for the Berto live preparation."""

import csv
import hashlib
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from src.application.services.daily_session_store import file_lock, read_json, write_json
from src.application.services.learning.ledger_store import record_observation
from src.application.services.live_format_evidence import (
    completed_live_contradicted,
    completed_live_interval,
)

BERTO_CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
EVIDENCE_ROOT = Path(__file__).resolve().parents[4] / "specs" / "033-cadencia-editorial-j4ckass"
COACHING = (
    "Primeiros 30s: missao, contexto e o que esta em jogo.",
    "Narrar deslocamentos sem preencher toda pausa.",
    "Recapitular a cada 5-10 min quando possivel.",
    "Interagir com o chat quando o jogo permitir.",
    "Deixar o audio do jogo e da equipe conduzir momentos intensos.",
    "Fechar com resumo, proxima live e convite para inscricao.",
)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _source(name, *, evidence_root: Path = EVIDENCE_ROOT):
    path = evidence_root / name
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 2_000_000:
        return {"source": name, "status": "UNAVAILABLE"}
    return {
        "source": name,
        "sha256": _sha(path.read_bytes()),
        "status": "AVAILABLE",
        "historical": True,
        "observed_date": "2026-12-25",
    }


def _references(rows):
    return [
        {
            key: row[key]
            for key in (
                "video_id",
                "market",
                "search_cohort",
                "published_at",
                "format_evidence",
                "metrics",
            )
            if key in row
        }
        for row in rows[:30]
        if isinstance(row, dict)
        and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(row.get("video_id") or ""))
    ]


def _allowed_audit_terms(context: dict) -> set[str]:
    allowed = {
        "arma reforger",
        "arma reforger brasil",
        "arma reforger gameplay",
        "jogo de guerra realista",
    }
    if str(context.get("platform", "")).casefold() == "ps5":
        allowed.update(("arma reforger ps5", "arma reforger ps5 gameplay", "jogos de guerra ps5"))
    if re.search(r"\bpve\b", str(context.get("mode", "")), re.IGNORECASE):
        allowed.add("arma reforger pve")
    if re.search(r"\b(?:br|brasil|brasileiro)\b", str(context.get("server", "")), re.IGNORECASE):
        allowed.add("arma reforger servidor br")
    return allowed


def recent_live_comparison(
    research: dict, *, evidence_root: Path = EVIDENCE_ROOT, exclude_id: str | None = None
) -> dict:
    """Compare four actual public lives; history is never current research."""
    candidates: dict[str, dict] = {}
    contradicted: set[str] = set()
    now = datetime.now(UTC)

    def accept(row: dict, source: str) -> None:
        identifier = str(row.get("video_id") or "")
        title = str(row.get("title") or "").strip()
        try:
            stamp = datetime.fromisoformat(str(row.get("published_at")).replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp > now:
                return
        except (ValueError, TypeError):
            return
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier)
            or identifier == exclude_id
            or identifier in contradicted
            or "arma reforger" not in title.casefold()
            or "#shorts" in title.casefold()
            or row.get("privacy_status") != "public"
        ):
            return
        interval = (
            completed_live_interval(row, now=now) if source == "CHANNEL_HISTORY_LIVE" else None
        )
        if source == "CHANNEL_HISTORY_LIVE" and interval is None:
            return
        candidates.setdefault(
            identifier,
            {
                "video_id": identifier,
                "title": title,
                "published_at": stamp.astimezone(UTC).isoformat(),
                "source": source,
                **(
                    {
                        "live_actual_start": interval[0].isoformat(),
                        "live_actual_end": interval[1].isoformat(),
                    }
                    if interval is not None
                    else {}
                ),
            },
        )

    if research.get("channel_id") == BERTO_CHANNEL:
        for rejection in research.get("own_history_rejections") or []:
            if (
                isinstance(rejection, dict)
                and rejection.get("reason") == "VIDEOS_LIST_CHANNEL_MISMATCH"
                and rejection.get("actual_channel_id") not in (None, BERTO_CHANNEL)
            ):
                contradicted.add(str(rejection.get("video_id") or ""))
        for row in research.get("own_history") or []:
            if not isinstance(row, dict):
                continue
            if (
                row.get("channel_id") not in (None, BERTO_CHANNEL)
                or row.get("privacy_status") not in (None, "public")
                or completed_live_contradicted(row, now=now)
            ):
                identifier = str(row.get("video_id") or "")
                contradicted.add(identifier)
                candidates.pop(identifier, None)
                continue
            if row.get("channel_id") != BERTO_CHANNEL:
                continue
            evidence = row.get("format_evidence") or {}
            if (
                isinstance(evidence, dict)
                and evidence.get("basis") == "YOUTUBE_LIVE_STREAMING_DETAILS"
                and evidence.get("format") == "live"
                and completed_live_interval(row, now=now) is not None
            ):
                accept(row, "CHANNEL_HISTORY_LIVE")
    source = _source("inventario30d.csv", evidence_root=evidence_root)
    if source["status"] == "AVAILABLE":
        with (evidence_root / "inventario30d.csv").open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row.get("tipo_analytics") in {"live_data_api", "liveStream"}:
                    accept(
                        {
                            "video_id": row.get("id"),
                            "title": row.get("titulo"),
                            "published_at": row.get("publicado_utc"),
                            "privacy_status": row.get("privacidade"),
                        },
                        "HISTORICAL_INVENTORY_2026-12-25",
                    )
    selected = sorted(
        candidates.values(),
        key=lambda row: row.get("live_actual_start", row["published_at"]),
        reverse=True,
    )[:4]
    status = (
        "CURRENT_CHANNEL_HISTORY"
        if len(selected) == 4
        and all(row["source"] == "CHANNEL_HISTORY_LIVE" for row in selected)
        and research.get("complete") is True
        else "HISTORICAL_OR_INCOMPLETE"
    )
    return {
        "status": status,
        "count": len(selected),
        "required": 4,
        "references": selected,
        "historical_evidence": source,
        "scope": "public actual live title comparison only; not current footage or causal performance",
    }


def reuse_audit_terms(
    *, context: dict, research: dict, channel_id: str, evidence_root: Path = EVIDENCE_ROOT
) -> dict:
    """Offer verified historical search terms to the existing contextual SEO ranker.

    Audit views are visits via search, not market volume or mention frequency.
    Never treat a previous mode or platform as confirmed for the next session.
    """
    if channel_id != BERTO_CHANNEL or str(context.get("game", "")).casefold() != "arma reforger":
        return research
    source = "audit30d.md"
    evidence = _source(source, evidence_root=evidence_root)
    if evidence["status"] != "AVAILABLE":
        return research
    audit = (evidence_root / source).read_text(encoding="utf-8")
    if "UC6nfEaEIdeBvJzt_jTfE0Dw" not in audit:
        return research
    section = audit.partition("## Termos encontrados nas buscas reais")[2].partition("##")[0]
    paragraph = next((line for line in section.splitlines() if "arma reforger ps5" in line), "")
    measured = {}
    for part in paragraph.split(";"):
        match = re.match(r"\s*([a-z0-9 ]+) (\d+)(?: views)?(?:\.|$)", part)
        if match:
            measured[match.group(1).strip()] = int(match.group(2))
    allowed = _allowed_audit_terms(context)
    rows = [
        {
            "keyword": term,
            "source": "OWN_SEARCH_AUDIT_HISTORICAL",
            "historical_search_views": views,
            "analytics_window": "2026-11-26/2026-12-22",
            "evidence_sha256": evidence["sha256"],
            "priority": 1,
        }
        for term, views in measured.items()
        if term in allowed
    ]
    existing = list(research.get("keywords") or [])
    seen = {row.get("keyword", "").casefold() for row in existing if isinstance(row, dict)}
    return {
        **research,
        "keywords": [*existing, *(row for row in rows if row["keyword"] not in seen)],
        "historical_search_terms": rows,
    }


# Only fields used by collection queries / editorial context; unrelated owner
# segment orders must not invalidate otherwise relevant market research.
def research_scope(context: dict) -> dict:
    return {
        key: str(context.get(key) or "").strip().casefold()
        for key in ("game", "platform", "map", "server", "campaign", "hook", "mode", "scenario")
    }


def cache_rejection(research: dict, state: dict, *, now: datetime | None = None) -> str | None:
    """A complete checkpoint is not necessarily today's research."""
    now = now or datetime.now(ZoneInfo("America/Sao_Paulo"))
    today = now.astimezone(ZoneInfo("America/Sao_Paulo")).date().isoformat()
    if research.get("channel_id") != state["channel_id"]:
        return "CHANNEL_MISMATCH"
    if any(
        str(research.get(key) or "").strip().casefold()
        != str(state["context"].get(key) or "").strip().casefold()
        for key in ("game", "platform")
    ) or research.get("research_scope") != research_scope(state["context"]):
        return "CONTEXT_MISMATCH_OR_UNVERIFIED"
    if (
        research_freshness({**research, "complete": True}, today)["status"]
        != "SAME_DAY_RESEARCH_REPORTED"
    ):
        return "STALE_OR_UNDATED"
    if datetime.fromisoformat(str(research["generated_at"]).replace("Z", "+00:00")) > now:
        return "FUTURE_TIMESTAMP"
    return None


def historical_checkpoint(research: dict, reason: str) -> dict:
    return {
        "status": "HISTORICAL_NOT_CURRENT",
        "reason": reason,
        "generated_at": research.get("generated_at"),
        "scope": research.get("research_scope"),
        "game": research.get("game"),
        "platform": research.get("platform"),
        "brazil": _references(research.get("brazilian_references") or []),
        "international": _references(research.get("international_references") or []),
    }


def validate_package_research(research: dict, state: dict) -> dict:
    # Do not turn an unscoped, stale or different-game cache into current SEO.
    if (
        state["channel_id"] != BERTO_CHANNEL
        or not research.get("generated_at")
        and not research.get("complete")
    ):
        return research
    reason = cache_rejection(research, state)
    if reason:
        return {
            "complete": False,
            "error": reason,
            "historical_checkpoint": historical_checkpoint(research, reason),
        }
    return research


def research_freshness(research: dict, local_date: str) -> dict:
    """Grade actual collection separately from historical reference files."""
    try:
        instant = datetime.fromisoformat(str(research.get("generated_at")).replace("Z", "+00:00"))
        freshness_date = (
            instant.astimezone(ZoneInfo("America/Sao_Paulo")).date().isoformat()
            if instant.tzinfo
            else None
        )
    except (TypeError, ValueError):
        freshness_date = None
    if research.get("complete") is not True:
        status = "MISSING_OR_INCOMPLETE"
    elif freshness_date != local_date:
        status = "STALE_OR_UNDATED"
    else:
        status = "SAME_DAY_RESEARCH_REPORTED"
    warnings = [
        "Cerebro/Hermes independent execution not established by this local hook.",
        "Historical benchmark and audit are not new research.",
    ]
    if status != "SAME_DAY_RESEARCH_REPORTED":
        warnings.append(
            "Fresh complete research not established; local SEO package is provisional."
        )
    if research.get("vidiq", {}).get("used") is not True:
        warnings.append("vidIQ not used for this package; no additional credits spent by the hook.")
    return {"status": status, "collection_local_date": freshness_date, "warnings": warnings}


def review_live_preparation(metadata: dict, research: dict, packaging: dict, art: dict) -> dict:
    """Owner-channel quality receipt, distinct from permission to apply."""
    from src.application.services.shorts_metadata_generator import tag_list_cost

    reasons = []
    comparison = metadata.get("live_title_comparison") or {}
    if research.get("complete") is not True:
        reasons.append("Atualizar pesquisa do dia; vidIQ permanece opt-in.")
    if comparison.get("status") != "CURRENT_CHANNEL_HISTORY":
        reasons.append("Confirmar as quatro ultimas lives reais; historico nao e pesquisa atual.")
    if metadata.get("title_gate") is not True:
        reasons.append("Confirmar objetivo, mapa ou modo para um gancho de titulo especifico.")
    if not (metadata.get("term_coverage") or {}).get("ok"):
        reasons.append("Revisar coerencia dos termos factuais do titulo, descricao e tags.")
    description = metadata.get("description") or ""
    if not 4000 <= len(description.encode("utf-8")) <= 5000:
        reasons.append("Completar descricao com contexto confirmado e referencias pertinentes.")
    tags = metadata.get("tags") or []
    if not (
        len(tags) >= 30 and 490 <= tag_list_cost(tags) <= 500 and all(t == t.lower() for t in tags)
    ):
        reasons.append("Revisar nucleo de tags pertinentes e orcamento de 500.")
    hashtags = metadata.get("hashtags") or []
    if len(hashtags) > 15 or any(tag != tag.lower() for tag in hashtags):
        reasons.append("Revisar hashtags visiveis.")
    if not all(
        link in description
        for link in (
            "https://j4ckass.pages.dev/",
            "https://www.instagram.com/gameplay_do_berto",
            "https://discord.gg/MaEzQTxwMm",
        )
    ):
        reasons.append("Verificar links de comunidade confirmados.")
    checks = packaging.get("checks") or {}
    if not checks or any(value is not True for value in checks.values()):
        reasons.append("Conferir gates editoriais e prompt da capa.")
    art_verified = False
    if art.get("valid") is True and art.get("attested") is True and art.get("path"):
        try:
            file = Path(art["path"])
            art_verified = (
                file.is_file()
                and not file.is_symlink()
                and _sha(file.read_bytes()) == art.get("sha256")
            )
        except OSError:
            pass
    if not art_verified:
        # Default keep_current is not owner-confirmed remote thumbnail evidence.
        # No mandatory new image: user can preserve the current verified art.
        reasons.append(
            "Conferir capa atual ou anexar imagem aprovada; sem evidencia de verificacao."
        )
    return {
        "preparation_status": "INCOMPLETA" if reasons else "COMPLETA",
        "preparation_reasons": reasons,
        "thumbnail_verified": art_verified,
    }


def persist_live_learning(*, package_path: Path, base_dir: Path) -> Path | None:
    """Reuse existing research and package review; never call network or models."""
    package = read_json(package_path)
    if package.get("channel_id") != BERTO_CHANNEL or package.get("kind") != "live":
        return None
    digest = _sha(package_path.read_bytes())
    research, metadata = package["research"], package["metadata"]
    report, context = package["report"], package["context"]
    tags = metadata.get("tags", [])
    selected = {tag.casefold() for tag in tags}
    terms = [
        {
            "term": row["keyword"],
            "source": row.get("source"),
            "decision": "ADOPTED" if row["keyword"].casefold() in selected else "NOT_ADOPTED",
            "reason": "present_in_final_tags"
            if row["keyword"].casefold() in selected
            else metadata.get("tag_rejections", {}).get(
                row["keyword"].casefold(), "not_in_final_tags; ranking/context/budget"
            ),
        }
        for row in [*research.get("keywords", []), *research.get("historical_search_terms", [])][
            :30
        ]
        if isinstance(row, dict) and isinstance(row.get("keyword"), str)
    ]
    sources = [
        _source(name)
        for name in (
            "learning-benchmark-nicho-2026-12-25.md",
            "audit30d.md",
            "inventario30d.csv",
            "learning-live-natal-2026-12-25.md",
        )
    ]
    record = {
        "schema_version": 1,
        "channel_id": BERTO_CHANNEL,
        "session_id": package["session_id"],
        "local_date": package["local_date"],
        "package_sha256": digest,
        "package_name": package_path.name,
        "cerebro": {
            "scope": {key: context.get(key) for key in ("game", "platform", "map", "mode")},
            "packaging_review": report["packaging_review"],
            **{
                key: report[key]
                for key in ("preparation_status", "preparation_reasons", "thumbnail_verified")
                if key in report
            },
            "status": "LOCAL_PACKAGE_REVIEW",
        },
        "hermes": {
            "status": "LOCAL_EVIDENCE_CONSOLIDATION",
            "research_complete": research.get("complete") is True,
            "freshness": research_freshness(
                research, datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat()
            ),
            "research_date": research.get("research_date"),
            "generated_at": research.get("generated_at"),
            "counts_reported": research.get("counts", {}),
            "brazil": _references(research.get("brazilian_references") or []),
            "international": _references(research.get("international_references") or []),
            "vidiq": {
                "used": research.get("vidiq", {}).get("used") is True,
                "status": research.get("vidiq", {}).get("status"),
            },
            "historical_sources": sources,
            **(
                {"live_title_comparison": metadata["live_title_comparison"]}
                if "live_title_comparison" in metadata
                else {}
            ),
            "historical_checkpoint": research.get("historical_checkpoint"),
            "analytics": research.get("analytics", {}),
            "format_comparisons": research.get("format_comparisons", {}),
            "own_format_comparisons": research.get("own_format_comparisons", {}),
            "visual_evidence_count": research.get("visual_benchmarks", {}).get("measured_count"),
            "limitations": [
                "Local consolidation is not an independent Hermes execution.",
                "Historical sources are not refreshed by this hook.",
                "Calendar windows and cumulative views are not equal-age cohorts.",
                "Association does not establish causation; absent metrics are unknown.",
            ],
        },
        "decisions": {
            "title": metadata.get("title"),
            "title_source": metadata.get("title_source"),
            "title_rejected": metadata.get("title_rejected", []),
            "tags": tags,
            "term_decisions": terms,
            "historical_search_terms": research.get("historical_search_terms", []),
            "thumbnail_policy": package.get("thumbnail_policy"),
            "thumbnail_sha256": package.get("thumbnail_sha256"),
            "thumbnail_prompt_sha256": _sha(
                json.dumps(
                    package.get("thumbnail_prompts", {}).get("live", {}),
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode()
            ),
            "hypotheses": [
                "Use truthful game/map/mode/platform and relevant gaming terms.",
                "Test opening and packaging at comparable ages, not raw cumulative views.",
            ],
        },
        "live_delivery_checklist": {
            "status": "RECOMMENDATIONS_NOT_OBSERVATIONS",
            "items": list(COACHING),
        },
        "follow_up": {
            "ages_days": [7, 14, 28],
            "status": "PENDING_PUBLICATION_DATE_AND_MEASUREMENT",
            "metrics": [
                "views",
                "watch_time",
                "avd",
                "retention",
                "subscribers",
                "impressions",
                "ctr",
            ],
            "existing_measurement_command": "medir o canal",
            "limitations": "D+14 is not currently collected by legacy age measurement; no automatic scheduling.",
        },
    }
    local_date = package["local_date"]
    if not isinstance(local_date, str) or date.fromisoformat(local_date).isoformat() != local_date:
        raise ValueError("Invalid canonical local date")
    path = base_dir / "live_preparation" / local_date / f"{digest}.json"
    with file_lock(base_dir / ".daily-learning.lock"):
        if path.exists():
            # Historical sources may change later. Preserve the original evidence.
            prior = read_json(path)
            if (
                prior.get("package_sha256") != digest
                or prior.get("session_id") != package["session_id"]
            ):
                raise ValueError("Existing learning artifact does not match package")
        else:
            write_json(path, record)
        for name in ("seo_packaging", "market_benchmarks"):
            record_observation(
                name,
                f"prepare:{package['session_id']}",
                value=None,
                source="LOCAL_PREPARATION_EVIDENCE",
                evidence_id=digest,
                dimensions={
                    "artifact": str(path.relative_to(base_dir)),
                    "channel_id": BERTO_CHANNEL,
                    "format": "live",
                    "research_complete": record["hermes"]["research_complete"],
                },
                base_dir=base_dir,
            )
    return path
