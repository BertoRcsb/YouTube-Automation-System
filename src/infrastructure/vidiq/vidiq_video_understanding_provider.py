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
from src.infrastructure.vidiq.result_parser import ParsedToolResult

logger = structlog.get_logger(__name__)

_COST_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*credits?", re.IGNORECASE)
_JOB_ID_KEYS = ("job_id", "jobId", "mcpJobId", "task_id", "taskId")
_PRIVATE_MARKERS = ("private", "unavailable", "forbidden", "not accessible", "permission")


class PrivateVideoUnavailableError(ProviderCapabilityError):
    blocker = "PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE"


class VidIQVideoUnderstandingProvider(VideoUnderstandingProvider):
    """Real vidIQ MCP-backed video understanding.

    Paid calls flow through the CreditBudgetGuard and the idempotent
    job store: a paid submit happens at most once per (video, tool).
    """

    def __init__(
        self,
        client: VidIQMcpClient,
        guard: CreditBudgetGuard,
        job_store: VidIQJobStore | None = None,
        poll_interval_seconds: float | None = None,
        poll_timeout_seconds: float | None = None,
    ):
        self.client = client
        self.guard = guard
        self.job_store = job_store or VidIQJobStore()
        self.poll_interval = poll_interval_seconds or client.settings.job_poll_interval_seconds
        self.poll_timeout = poll_timeout_seconds or client.settings.job_poll_timeout_seconds

    async def analyze_video(self, video_id: str, *, private: bool = False) -> VideoUnderstandingResult:
        capabilities = await self._ensure_tools()
        if not capabilities.is_available("video_watch"):
            raise ProviderCapabilityError("VIDEO_WATCH_UNAVAILABLE")

        tool_name = capabilities.resolve("video_watch")
        assert tool_name is not None
        cost = self._discover_cost(tool_name)

        record = self.job_store.find_reusable(video_id, tool_name)
        if record is not None and record.status == "COMPLETED" and record.result is not None:
            logger.info("vidiq_video_watch_reused", youtube_video_id=video_id, job_id=record.provider_job_id)
            watch_payload: dict[str, Any] = record.result
        else:
            if record is None:
                # New paid submit: requires credit authorization.
                self.guard.authorize(tool_name, cost)
                parsed = await self.client.call_tool(tool_name, self._video_arguments(tool_name, video_id))
                self._raise_if_private(parsed, private)
                job_id = self._extract_job_id(parsed.data)
                record = self.job_store.record_submission(video_id, tool_name, job_id)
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
            parsed = await self.client.call_tool(tool_name, self._video_arguments(tool_name, video_id))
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

    async def run_research(self, seeds: list[str], *, region: str | None = None) -> dict[str, Any]:
        """Run non-watch research tools using content-derived seeds.

        Each section is independent: unavailable tools report UNAVAILABLE,
        failures report FAILED with the error; nothing is mocked.
        """
        capabilities = await self._ensure_tools()
        sections: dict[str, Any] = {}
        research_caps = {
            "keyword_research": {"keywords": seeds, "query": " ".join(seeds[:3])},
            "trending_videos": {"query": " ".join(seeds[:3])},
            "outliers": {"query": " ".join(seeds[:3])},
            "similar_videos": {"query": " ".join(seeds[:3])},
            "similar_thumbnails": {"query": " ".join(seeds[:3])},
            "analytics": {},
        }
        for capability, default_args in research_caps.items():
            tool_name = capabilities.resolve(capability)
            if tool_name is None:
                sections[capability] = {"status": "UNAVAILABLE"}
                continue
            cost = self._discover_cost(tool_name)
            try:
                if cost:
                    self.guard.authorize(tool_name, cost)
                args = self._schema_arguments(tool_name, default_args)
                parsed = await self.client.call_tool(tool_name, args)
                if cost:
                    self.guard.record(tool_name, cost)
                sections[capability] = {
                    "status": "FAILED" if parsed.is_error else "AVAILABLE",
                    "tool": tool_name,
                    "result": parsed.as_dict(),
                }
            except Exception as exc:
                sections[capability] = {"status": "FAILED", "tool": tool_name, "error": str(exc)}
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
            parsed = await self.client.call_tool(
                poll_tool, self._schema_arguments(poll_tool, {"job_id": record.provider_job_id})
            )
            status = self._extract_status(parsed.data)
            if status in {"COMPLETED", "SUCCEEDED", "DONE", "FINISHED"}:
                self.job_store.mark_completed(record, parsed.as_dict(), record.credits)
                return parsed.as_dict()
            if status in {"FAILED", "ERROR"}:
                self.job_store.mark_failed(record, "FAILED")
                self._raise_if_private(parsed, private)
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
        return None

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
            return {k: v for k, v in desired.items() if v}
        args: dict[str, Any] = {}
        for key, value in desired.items():
            if key in properties and value:
                args[key] = value
        if not args and desired:
            # Fall back to the first schema property with the first value.
            first = next(iter(properties), None)
            value = next((v for v in desired.values() if v), None)
            if first and value is not None:
                args[first] = value
        return args

    def _schema_properties(self, tool_name: str) -> dict[str, Any]:
        for tool in self.client.discovered_tools():
            if tool.name == tool_name and isinstance(tool.input_schema, dict):
                props = tool.input_schema.get("properties")
                if isinstance(props, dict):
                    return props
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
