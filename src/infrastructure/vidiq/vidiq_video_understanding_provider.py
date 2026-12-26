from __future__ import annotations

import asyncio
import re
from typing import Any

import structlog

from src.application.ports.video_understanding_provider import (
    ProviderCapabilityError,
    TransientProviderError,
    VideoUnderstandingProvider,
    VideoUnderstandingResult,
)
from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard
from src.infrastructure.vidiq.job_store import VidIQJobRecord, VidIQJobStore
from src.infrastructure.vidiq.mcp_client import VidIQMcpClient
from src.infrastructure.vidiq.research_cache import VidIQResearchCache
from src.infrastructure.vidiq.result_parser import ParsedToolResult

logger = structlog.get_logger(__name__)

_COST_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*credits?", re.IGNORECASE)
_JOB_ID_KEYS = ("job_id", "jobId", "mcpJobId", "task_id", "taskId")
_PRIVATE_MARKERS = ("private", "unavailable", "forbidden", "not accessible", "permission")


class PrivateVideoUnavailableError(ProviderCapabilityError):
    blocker = "PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE"


class PaidJobRetryRequiredError(ProviderCapabilityError):
    blocker = "VIDIQ_PAID_JOB_RETRY_REQUIRED"


class VidIQVideoUnderstandingProvider(VideoUnderstandingProvider):
    """Real vidIQ MCP-backed video understanding.

    Paid calls flow through the CreditBudgetGuard and the idempotent
    job store: a paid submit happens at most once per (video, tool).
    """

    def __init__(
        self,
        client: VidIQMcpClient,
        guard: CreditBudgetGuard,
        *,
        allow_paid_job_retry: bool | None = None,
        job_store: VidIQJobStore | None = None,
        research_cache: VidIQResearchCache | None = None,
        poll_interval_seconds: float | None = None,
        poll_timeout_seconds: float | None = None,
    ):
        self.client = client
        self.guard = guard
        self.allow_paid_job_retry = (
            client.settings.allow_paid_job_retry
            if allow_paid_job_retry is None
            else allow_paid_job_retry
        )
        self.job_store = job_store or VidIQJobStore()
        self.research_cache = research_cache or VidIQResearchCache()
        self.poll_interval = poll_interval_seconds or client.settings.job_poll_interval_seconds
        self.poll_timeout = poll_timeout_seconds or client.settings.job_poll_timeout_seconds

    async def analyze_video(
        self, video_id: str, *, private: bool = False
    ) -> VideoUnderstandingResult:
        capabilities = await self._ensure_tools()
        if not capabilities.is_available("video_watch"):
            raise ProviderCapabilityError("VIDEO_WATCH_UNAVAILABLE")

        tool_name = capabilities.resolve("video_watch")
        assert tool_name is not None
        cost = self._discover_cost(tool_name)

        persisted = self.job_store.find(video_id, tool_name)
        if persisted is not None and persisted.status in {"FAILED", "EXPIRED"}:
            if self.allow_paid_job_retry:
                archived = self.job_store.archive_failed(video_id, tool_name)
                logger.warning(
                    "vidiq_failed_paid_job_archived_for_explicit_retry",
                    youtube_video_id=video_id,
                    tool=tool_name,
                    archive=str(archived) if archived else None,
                )
                persisted = None
            elif private:
                raise PrivateVideoUnavailableError(
                    "PRIVATE_VIDEO_WATCH_JOB_FAILED; authorize private YouTube access or use a verified local asset"
                )
            else:
                raise PaidJobRetryRequiredError(
                    "VIDIQ_PAID_JOB_RETRY_REQUIRED; refusing to resubmit a paid job automatically"
                )

        record = self.job_store.find_reusable(video_id, tool_name)
        if record is not None and record.credits is None:
            # Compatibility migration for jobs submitted before credit_cost
            # became part of the durable record. A provider job id is only
            # persisted after the paid submit returned successfully.
            record.credits = cost
            self.job_store.save(record)
        if record is not None and record.credits:
            self.guard.restore(tool_name, record.credits)
        if record is not None and record.status == "COMPLETED" and record.result is not None:
            logger.info(
                "vidiq_video_watch_reused", youtube_video_id=video_id, job_id=record.provider_job_id
            )
            watch_payload: dict[str, Any] = record.result
        else:
            if record is None:
                # New paid submit: requires credit authorization.
                self.guard.authorize(tool_name, cost)
                parsed = await self.client.call_tool(
                    tool_name, self._video_arguments(tool_name, video_id)
                )
                self._raise_if_private(parsed, private)
                job_id = self._extract_job_id(parsed.data)
                record = self.job_store.record_submission(
                    video_id,
                    tool_name,
                    job_id,
                    credit_cost=cost,
                )
                self.guard.record(tool_name, cost)
                if job_id is None:
                    # Synchronous result.
                    self.job_store.mark_completed(record, parsed.as_dict(), cost)
                    watch_payload = parsed.as_dict()
                else:
                    watch_payload = await self._poll_job(record, private)
            else:
                # Submitted earlier: poll only, never resubmit the paid call.
                logger.info(
                    "vidiq_video_watch_poll_existing",
                    youtube_video_id=video_id,
                    job_id=record.provider_job_id,
                )
                watch_payload = await self._poll_job(record, private)

        transcript = await self.get_transcript(video_id, private=private)

        return VideoUnderstandingResult(
            {
                "capability": "AVAILABLE",
                "youtube_video_id": video_id,
                "privacy": "private" if private else "public",
                "video_watch": watch_payload,
                "transcript": transcript,
                "credits_used": self.guard.spent,
                "credit_ledger": list(self.guard.ledger),
                "tools": [tool.name for tool in self.client.discovered_tools()],
            }
        )

    async def get_transcript(self, video_id: str, *, private: bool = False) -> str | None:
        capabilities = await self._ensure_tools()
        if not capabilities.is_available("transcript"):
            return None
        tool_name = capabilities.resolve("transcript")
        assert tool_name is not None
        cost = self._discover_cost(tool_name)
        if cost:
            self.guard.authorize(tool_name, cost)
        try:
            parsed = await self.client.call_tool(
                tool_name, self._video_arguments(tool_name, video_id)
            )
        except Exception as exc:
            logger.warning("vidiq_transcript_failed", youtube_video_id=video_id, error=str(exc))
            return None
        if cost:
            self.guard.record(tool_name, cost)
        if parsed.is_error:
            return None
        if isinstance(parsed.data, str):
            return parsed.data
        if isinstance(parsed.data, dict):
            for key in ("transcript", "text", "content"):
                value = parsed.data.get(key)
                if isinstance(value, str) and value.strip():
                    return value
        return parsed.text

    async def run_research(
        self,
        seeds: list[str],
        *,
        video_id: str | None = None,
        region: str = "BR",
    ) -> dict[str, Any]:
        """Run non-watch research tools using content-derived seeds.

        Each section is independent: unavailable tools report UNAVAILABLE,
        failures report FAILED with the error; nothing is mocked.
        """
        capabilities = await self._ensure_tools()
        sections: dict[str, Any] = {}
        query = " ".join(seeds[:3]).strip()
        research_caps: dict[str, list[tuple[str, dict[str, Any]]]] = {
            "keyword_research": [
                (
                    "PT_BR",
                    {
                        "mode": "research",
                        "keyword": query,
                        "includeRelated": True,
                        "country": region.upper(),
                    },
                ),
                (
                    "GLOBAL",
                    {"mode": "research", "keyword": query, "includeRelated": True},
                ),
            ],
            "trending_videos": [
                (
                    "PT_BR",
                    {
                        "videoFormat": "long",
                        "titleQuery": query,
                        "videoTitleLanguage": "pt",
                        "limit": 20,
                    },
                ),
                (
                    "EN_GLOBAL",
                    {
                        "videoFormat": "long",
                        "titleQuery": query,
                        "videoTitleLanguage": "en",
                        "limit": 20,
                    },
                ),
            ],
            "outliers": [
                (
                    "PT_BR",
                    {
                        "keyword": query,
                        "contentType": "long",
                        "language": "pt",
                        "publishedWithin": "sixMonths",
                        "limit": 20,
                    },
                ),
                (
                    "EN_GLOBAL",
                    {
                        "keyword": query,
                        "contentType": "long",
                        "language": "en",
                        "publishedWithin": "sixMonths",
                        "limit": 20,
                    },
                ),
            ],
            "similar_videos": [
                (
                    "DIRECT",
                    {
                        "videoId": video_id,
                        "matchOn": "both",
                        "contentType": "long",
                        "limit": 20,
                    },
                )
            ],
            "similar_thumbnails": [
                ("DIRECT", {"videoId": video_id, "publishedWithin": "oneYear", "limit": 20})
            ],
            "analytics": [("CHANNEL", {})],
        }
        for capability, variants in research_caps.items():
            tool_name = capabilities.resolve(capability)
            if tool_name is None:
                sections[capability] = {"status": "UNAVAILABLE"}
                continue
            variant_results: dict[str, dict[str, Any]] = {}
            for market, desired_args in variants:
                if any(value is None for value in desired_args.values()):
                    variant_results[market] = {
                        "status": "SKIPPED",
                        "reason": "VIDEO_ID_REQUIRED",
                    }
                    continue
                cost = self._discover_cost(tool_name)
                try:
                    args = self._schema_arguments(tool_name, desired_args)
                    cached = self.research_cache.get(tool_name, args)
                    if cached is not None:
                        variant_results[market] = {
                            "status": "AVAILABLE",
                            "arguments": args,
                            "result": cached,
                            "cache": "HIT",
                        }
                        continue
                    self.guard.authorize(tool_name, cost)
                    parsed = await self.client.call_tool(tool_name, args)
                    self.guard.record(tool_name, cost)
                    parsed_result = parsed.as_dict()
                    if not parsed.is_error:
                        self.research_cache.put(tool_name, args, parsed_result)
                    variant_results[market] = {
                        "status": "FAILED" if parsed.is_error else "AVAILABLE",
                        "arguments": args,
                        "result": parsed_result,
                        "cache": "MISS",
                    }
                except Exception as exc:
                    variant_results[market] = {"status": "FAILED", "error": str(exc)}

            available = [v for v in variant_results.values() if v.get("status") == "AVAILABLE"]
            primary: dict[str, Any] = (
                available[0] if available else next(iter(variant_results.values()), {})
            )
            sections[capability] = {
                "status": "AVAILABLE" if available else "FAILED",
                "tool": tool_name,
                "result": primary.get("result", {}),
                "variants": variant_results,
            }
        return sections

    async def fetch_balance(self) -> float | None:
        capabilities = await self._ensure_tools()
        if not capabilities.is_available("balance"):
            return None
        parsed = await self.client.call_capability("balance")
        return extract_balance(parsed)

    async def _poll_job(self, record: VidIQJobRecord, private: bool) -> dict[str, Any]:
        if record.provider_job_id is None:
            raise TransientProviderError("Job record has no provider_job_id to poll")
        capabilities = await self._ensure_tools()
        poll_tool = capabilities.resolve("job_poll")
        if poll_tool is None:
            raise ProviderCapabilityError("JOB_POLL_UNAVAILABLE")

        deadline = asyncio.get_event_loop().time() + self.poll_timeout
        while True:
            # vidIQ currently requires ``mcpJobId``. Keep the documented
            # aliases in the desired map so schema filtering remains
            # compatible with older provider revisions without guessing.
            poll_arguments = self._schema_arguments(
                poll_tool,
                {
                    "mcpJobId": record.provider_job_id,
                    "jobId": record.provider_job_id,
                    "job_id": record.provider_job_id,
                },
            )
            parsed = await self.client.call_tool(
                poll_tool,
                poll_arguments,
            )
            status = self._extract_status(parsed.data)
            if status in {"COMPLETED", "SUCCEEDED", "DONE", "FINISHED"}:
                self.job_store.mark_completed(record, parsed.as_dict(), record.credits)
                return parsed.as_dict()
            if status in {"FAILED", "ERROR", "REFUNDED"}:
                refunded = status == "REFUNDED" or self._is_refunded(parsed.data)
                self.job_store.mark_failed(
                    record,
                    "REFUNDED" if refunded else "FAILED",
                    result=parsed.as_dict(),
                    refunded=refunded,
                )
                if refunded:
                    self.guard.refund(record.tool, record.credits)
                self._raise_if_private(parsed, private)
                if private:
                    message = self._extract_message(parsed.data)
                    raise PrivateVideoUnavailableError(
                        "PRIVATE_VIDEO_WATCH_JOB_FAILED"
                        + (f": {message}" if message else "")
                        + "; use a verified local asset or retry after provider recovery"
                    )
                raise TransientProviderError(f"vidIQ job {record.provider_job_id} failed")
            if status == "EXPIRED":
                self.job_store.mark_failed(record, "EXPIRED")
                raise TransientProviderError(f"vidIQ job {record.provider_job_id} expired")
            if asyncio.get_event_loop().time() >= deadline:
                # Timeout is NOT terminal: keep the record so a later run
                # resumes polling instead of resubmitting the paid call.
                record.status = "RUNNING"
                self.job_store.save(record)
                raise TransientProviderError(
                    f"vidIQ job {record.provider_job_id} still running after {self.poll_timeout}s"
                )
            record.status = "RUNNING"
            self.job_store.save(record)
            await asyncio.sleep(self.poll_interval)

    async def _ensure_tools(self):
        if not self.client.discovered_tools():
            await self.client.list_tools()
        return self.client.capabilities()

    def _discover_cost(self, tool_name: str) -> float | None:
        for tool in self.client.discovered_tools():
            if tool.name == tool_name and tool.description:
                match = _COST_PATTERN.search(tool.description)
                if match:
                    return float(match.group(1))
        # The current vidIQ server omits cost metadata for several research
        # tools that still debit credits. Use the centrally configured
        # conservative estimate so the per-video budget remains enforceable.
        return self.client.settings.default_credit_cost

    def _video_arguments(self, tool_name: str, video_id: str) -> dict[str, Any]:
        """Map the video identifier onto the tool's real input schema."""
        properties = self._schema_properties(tool_name)
        url = f"https://www.youtube.com/watch?v={video_id}"
        for key in ("video_id", "videoId"):
            if key in properties:
                return {key: video_id}
        for key in ("url", "video_url", "videoUrl", "link"):
            if key in properties:
                return {key: url}
        if properties:
            first = next(iter(properties))
            return {first: video_id}
        return {"video_id": video_id}

    def _schema_arguments(self, tool_name: str, desired: dict[str, Any]) -> dict[str, Any]:
        properties = self._schema_properties(tool_name)
        if not properties:
            return {k: v for k, v in desired.items() if v is not None}
        args: dict[str, Any] = {}
        for key, value in desired.items():
            if key in properties and value is not None:
                args[key] = value

        schema = self._tool_schema(tool_name)
        required = schema.get("required", []) if isinstance(schema, dict) else []
        for key in required:
            if key in args:
                continue
            spec = properties.get(key, {})
            if isinstance(spec, dict) and "default" in spec:
                args[key] = spec["default"]
                continue
            raise ProviderCapabilityError(f"VIDIQ_SCHEMA_ARGUMENT_REQUIRED: {tool_name}.{key}")
        return args

    def _schema_properties(self, tool_name: str) -> dict[str, Any]:
        schema = self._tool_schema(tool_name)
        if isinstance(schema, dict):
            props = schema.get("properties")
            if isinstance(props, dict):
                return props
        return {}

    def _tool_schema(self, tool_name: str) -> dict[str, Any]:
        for tool in self.client.discovered_tools():
            if tool.name == tool_name and isinstance(tool.input_schema, dict):
                return tool.input_schema
        return {}

    @staticmethod
    def _extract_job_id(data: Any) -> str | None:
        if isinstance(data, dict):
            for key in _JOB_ID_KEYS:
                value = data.get(key)
                if value:
                    return str(value)
            nested = data.get("job")
            if isinstance(nested, dict):
                for key in ("id", *(_JOB_ID_KEYS)):
                    value = nested.get(key)
                    if value:
                        return str(value)
        return None

    @staticmethod
    def _extract_status(data: Any) -> str | None:
        if isinstance(data, dict):
            for key in ("status", "state", "job_status"):
                value = data.get(key)
                if isinstance(value, str):
                    return value.upper()
            nested = data.get("job")
            if isinstance(nested, dict):
                value = nested.get("status") or nested.get("state")
                if isinstance(value, str):
                    return value.upper()
        return None

    @staticmethod
    def _is_refunded(data: Any) -> bool:
        return isinstance(data, dict) and data.get("refunded") is True

    @staticmethod
    def _extract_message(data: Any) -> str | None:
        if not isinstance(data, dict):
            return None
        for key in ("message", "error", "errorMessage"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    @staticmethod
    def _raise_if_private(parsed: ParsedToolResult, private: bool) -> None:
        if not parsed.is_error:
            return
        text = (parsed.text or "").lower()
        if private and any(marker in text for marker in _PRIVATE_MARKERS):
            raise PrivateVideoUnavailableError("PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE")
        raise TransientProviderError(f"vidIQ tool error: {parsed.text or 'unknown error'}")


def extract_balance(parsed: ParsedToolResult) -> float | None:
    """Pull a numeric credit balance out of a balance tool result."""
    data = parsed.data
    if isinstance(data, (int, float)):
        return float(data)
    if isinstance(data, dict):
        for key in ("balance", "credits", "credit_balance", "creditsRemaining", "remaining"):
            value = data.get(key)
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                try:
                    return float(value)
                except ValueError:
                    continue
    if isinstance(data, str):
        match = re.search(r"(\d+(?:\.\d+)?)", data)
        if match:
            return float(match.group(1))
    if parsed.text:
        match = re.search(r"(\d+(?:\.\d+)?)", parsed.text)
        if match:
            return float(match.group(1))
    return None
