from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

import structlog

from src.application.ports.video_understanding_provider import (
    ProviderCapabilityError,
    TransientProviderError,
)
from src.infrastructure.analysis.run_store import AnalysisRun, AnalysisRunStore
from src.infrastructure.vidiq.credit_guard import (
    CreditApprovalRequiredError,
    InsufficientCreditsError,
)
from src.infrastructure.vidiq.mcp_client import (
    VidIQMcpAuthError,
    VidIQMcpClient,
    VidIQMcpDependencyError,
)
from src.infrastructure.vidiq.oauth import VidIQAuthRequiredError
from src.infrastructure.vidiq.vidiq_video_understanding_provider import (
    PrivateVideoUnavailableError,
    VidIQVideoUnderstandingProvider,
)

logger = structlog.get_logger(__name__)

_STOPWORDS = {
    "the", "and", "for", "with", "this", "that", "from", "your", "video", "youtube",
    "https", "http", "www", "com", "watch",
}


class VidIQAnalysisPipeline:
    """Runs the full vidIQ analysis for one AnalysisRun and persists evidence.

    Order matters: real VIDEO_WATCH first, research only from content-derived
    seeds. Research is never seeded from the current (possibly generic) title.
    """

    def __init__(
        self,
        client: VidIQMcpClient,
        provider: VidIQVideoUnderstandingProvider,
        run_store: AnalysisRunStore,
    ):
        self.client = client
        self.provider = provider
        self.run_store = run_store

    async def execute(self, run: AnalysisRun, *, private: bool = False) -> AnalysisRun:
        self.run_store.mark_running(run)

        # Handle deterministic blockers early (before client initialization)
        try:
            await self.client.connect()
        except VidIQAuthRequiredError as exc:
            logger.error("vidiq_auth_required", run_id=run.run_id, error=str(exc))
            self.run_store.mark_blocked(run, "VIDIQ_AUTH_REQUIRED", str(exc))
            await self.client.close()
            return run
        except VidIQMcpAuthError as exc:
            logger.error("vidiq_mcp_auth_error", run_id=run.run_id, error=str(exc))
            self.run_store.mark_blocked(run, "VIDIQ_AUTH_REQUIRED", str(exc))
            await self.client.close()
            return run
        except VidIQMcpDependencyError as exc:
            logger.error("vidiq_runtime_integration_required", run_id=run.run_id, error=str(exc))
            self.run_store.mark_blocked(run, "VIDIQ_RUNTIME_INTEGRATION_REQUIRED", str(exc))
            await self.client.close()
            return run

        # Main analysis flow
        try:
            await self.client.list_tools()
            run.sections["TOOL_DISCOVERY"] = "PASS"

            balance = await self.provider.fetch_balance()
            self.provider.guard.balance = balance
            run.sections["BALANCE"] = balance if balance is not None else "UNKNOWN"

            evidence = await self.provider.analyze_video(run.youtube_video_id, private=private)
            run.sections["VIDEO_WATCH"] = "AVAILABLE"
            run.sections["TRANSCRIPT"] = (
                "AVAILABLE" if evidence.get("transcript") else "UNAVAILABLE"
            )

            seeds = derive_content_seeds(evidence)
            if seeds:
                research = await self.provider.run_research(seeds)
            else:
                research = {"status": "SKIPPED_NO_CONTENT_SEEDS"}
            evidence["research"] = research
            evidence["content_seeds"] = seeds
            for capability in (
                "keyword_research",
                "trending_videos",
                "outliers",
                "similar_videos",
                "similar_thumbnails",
                "analytics",
            ):
                section = research.get(capability) if isinstance(research, dict) else None
                run.sections[capability.upper()] = (
                    section.get("status") if isinstance(section, dict) else "UNAVAILABLE"
                )

            run.credits_used = self.provider.guard.spent
            self._write_artifacts(run, evidence)
            self.run_store.mark_completed(run)

        # Deterministic blockers (no retry)
        except VidIQAuthRequiredError as exc:
            logger.error("vidiq_auth_required_during_analysis", run_id=run.run_id, error=str(exc))
            self.run_store.mark_blocked(run, "VIDIQ_AUTH_REQUIRED", str(exc))
        except VidIQMcpAuthError as exc:
            logger.error("vidiq_mcp_auth_error_during_analysis", run_id=run.run_id, error=str(exc))
            self.run_store.mark_blocked(run, "VIDIQ_AUTH_REQUIRED", str(exc))
        except CreditApprovalRequiredError as exc:
            logger.error("vidiq_credit_approval_required", run_id=run.run_id, error=str(exc))
            run.sections["VIDEO_WATCH"] = "CREDIT_APPROVAL_REQUIRED"
            self.run_store.mark_blocked(run, "VIDIQ_CREDIT_APPROVAL_REQUIRED", str(exc))
        except InsufficientCreditsError as exc:
            logger.error("vidiq_credits_insufficient", run_id=run.run_id, error=str(exc))
            self.run_store.mark_blocked(run, "VIDIQ_CREDITS_INSUFFICIENT", str(exc))
        except PrivateVideoUnavailableError as exc:
            logger.error("private_video_unavailable", run_id=run.run_id, error=str(exc))
            run.sections["VIDEO_WATCH"] = "UNAVAILABLE"
            self.run_store.mark_blocked(run, "PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE", str(exc))
        except ProviderCapabilityError as exc:
            logger.error("provider_capability_error", run_id=run.run_id, error=str(exc))
            self.run_store.mark_blocked(run, "VIDIQ_RUNTIME_INTEGRATION_REQUIRED", str(exc))

        # Transient errors (can retry, but marked as failed)
        except TransientProviderError as exc:
            logger.error("transient_provider_error", run_id=run.run_id, error=str(exc))
            self.run_store.mark_failed(run, str(exc))

        # Catch-all for unexpected errors
        except Exception as exc:  # noqa: BLE001 - runs must always reach terminal state
            logger.error("vidiq_analysis_failed_unexpected", run_id=run.run_id, error=str(exc))
            self.run_store.mark_failed(run, str(exc))

        finally:
            run.credits_used = self.provider.guard.spent
            await self.client.close()

        return run

    def _write_artifacts(self, run: AnalysisRun, evidence: dict[str, Any]) -> None:
        run_dir = self.run_store.run_dir(run)
        run_dir.mkdir(parents=True, exist_ok=True)
        ids = {
            "youtube_video_id": run.youtube_video_id,
            "internal_video_id": run.internal_video_id,
            "analysis_run_id": run.run_id,
            "generated_at": datetime.now(UTC).isoformat(),
        }

        evidence_doc = {**ids, "evidence": evidence}
        evidence_path = run_dir / "evidence.json"
        evidence_path.write_text(json.dumps(evidence_doc, indent=2, default=str))
        run.evidence_path = str(evidence_path)

        watch = evidence.get("video_watch") or {}
        research = evidence.get("research") or {}
        analysis_doc = {
            **ids,
            "video_watch": watch,
            "transcript_available": bool(evidence.get("transcript")),
            "content_seeds": evidence.get("content_seeds", []),
            "sections": run.sections,
        }
        artifacts = {
            "video-analysis.json": analysis_doc,
            "cuts.json": {**ids, "cuts": _extract_list(watch, ("moments", "chapters", "highlights", "cuts"))},
            "seo.json": {
                **ids,
                "keywords": _extract_list(research.get("keyword_research", {}), ("result",)),
                "trends": _extract_list(research.get("trending_videos", {}), ("result",)),
            },
            "thumbnail.json": {
                **ids,
                "similar_thumbnails": _extract_list(research.get("similar_thumbnails", {}), ("result",)),
            },
            "shorts-plan.json": {**ids, "candidates": _extract_list(watch, ("moments", "highlights"))},
        }
        for name, payload in artifacts.items():
            (run_dir / name).write_text(json.dumps(payload, indent=2, default=str))

        report_lines = [
            f"# Analysis Report — {run.youtube_video_id}",
            "",
            f"- Internal ID: {run.internal_video_id}",
            f"- Run ID: {run.run_id}",
            f"- Credits used: {run.credits_used}",
            "",
            "## Sections",
        ]
        report_lines += [f"- {name}: {status}" for name, status in run.sections.items()]
        (run_dir / "report.md").write_text("\n".join(report_lines) + "\n")
        (run_dir / "video-analysis.md").write_text(
            f"# Video Analysis — {run.youtube_video_id}\n\n```json\n"
            + json.dumps(analysis_doc, indent=2, default=str)
            + "\n```\n"
        )
        run.artifacts = {name: str(run_dir / name) for name in artifacts}
        run.artifacts["report.md"] = str(run_dir / "report.md")
        run.artifacts["video-analysis.md"] = str(run_dir / "video-analysis.md")
        run.artifacts["evidence.json"] = str(evidence_path)


def derive_content_seeds(evidence: dict[str, Any]) -> list[str]:
    """Derive research seeds from REAL watched content, never from the
    current (possibly generic) metadata title."""
    watch = evidence.get("video_watch") or {}
    seeds: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, str) and value.strip():
            seeds.append(value.strip())
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip():
                    seeds.append(item.strip())

    def walk(node: Any, depth: int = 0) -> None:
        if depth > 4 or not isinstance(node, dict):
            return
        for key, value in node.items():
            if key.lower() in {"game", "topic", "topics", "keywords", "tags", "subject", "category", "intent"}:
                collect(value)
            elif isinstance(value, dict):
                walk(value, depth + 1)
            elif isinstance(value, list):
                for item in value:
                    walk(item, depth + 1)

    walk(watch)

    if not seeds:
        summary = _find_text(watch, ("summary", "description", "narrative", "analysis"))
        if summary:
            words = re.findall(r"[A-Za-z][A-Za-z0-9']{3,}", summary)
            ranked: dict[str, int] = {}
            for word in words:
                lower = word.lower()
                if lower in _STOPWORDS:
                    continue
                ranked[lower] = ranked.get(lower, 0) + 1
            seeds = [w for w, _ in sorted(ranked.items(), key=lambda kv: -kv[1])[:8]]

    deduped: list[str] = []
    for seed in seeds:
        if seed.lower() not in {s.lower() for s in deduped}:
            deduped.append(seed)
    return deduped[:10]


def _find_text(node: Any, keys: tuple[str, ...], depth: int = 0) -> str | None:
    if depth > 4:
        return None
    if isinstance(node, str):
        return node if len(node) > 40 else None
    if isinstance(node, dict):
        for key in keys:
            value = node.get(key)
            if isinstance(value, str) and value.strip():
                return value
        for value in node.values():
            found = _find_text(value, keys, depth + 1)
            if found:
                return found
    if isinstance(node, list):
        for item in node:
            found = _find_text(item, keys, depth + 1)
            if found:
                return found
    return None


def _extract_list(node: Any, keys: tuple[str, ...]) -> list:
    if not isinstance(node, dict):
        return []
    for key in keys:
        value = node.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            data = value.get("data")
            if isinstance(data, list):
                return data
    return []
