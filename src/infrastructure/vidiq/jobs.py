"""Shared async job-polling helper for vidIQ MCP tools.

Standalone mirror of ``VidIQVideoUnderstandingProvider._poll_job`` (that
provider file is left untouched; this module is written fresh by reading its
exact behavior so thumbnail_tools.py can share the same polling contract
without importing a private method from an unrelated provider).
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import structlog

from src.infrastructure.vidiq.schema_args import schema_arguments

if TYPE_CHECKING:
    from src.infrastructure.vidiq.job_store import VidIQJobRecord, VidIQJobStore
    from src.infrastructure.vidiq.mcp_client import VidIQMcpClient

logger = structlog.get_logger(__name__)

_TERMINAL_SUCCESS = {"COMPLETED", "SUCCEEDED", "DONE", "FINISHED"}
_TERMINAL_FAILURE = {"FAILED", "ERROR", "REFUNDED"}


class JobPollTimeoutError(Exception):
    """Raised when a job never reaches a terminal state within the timeout."""


class JobFailedError(Exception):
    """Raised when a job reaches a terminal failure state."""

    def __init__(self, message: str, *, refunded: bool = False):
        super().__init__(message)
        self.refunded = refunded


def extract_status(data: Any) -> str | None:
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


def is_refunded(data: Any) -> bool:
    return isinstance(data, dict) and data.get("refunded") is True


def extract_message(data: Any) -> str | None:
    if not isinstance(data, dict):
        return None
    for key in ("message", "error", "errorMessage"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def extract_job_id(data: Any) -> str | None:
    keys = ("job_id", "jobId", "mcpJobId", "task_id", "taskId")
    if isinstance(data, dict):
        for key in keys:
            value = data.get(key)
            if value:
                return str(value)
        nested = data.get("job")
        if isinstance(nested, dict):
            for key in ("id", *keys):
                value = nested.get(key)
                if value:
                    return str(value)
    return None


async def poll_job(
    client: VidIQMcpClient,
    record: VidIQJobRecord,
    *,
    job_store: VidIQJobStore | None = None,
    poll_tool: str = "vidiq_job_poll",
    poll_interval: float = 3.0,
    poll_timeout: float = 180.0,
) -> dict[str, Any]:
    """Poll ``poll_tool`` until ``record``'s job reaches a terminal state.

    Returns the final parsed payload (``.as_dict()``) on success. Raises
    ``JobFailedError`` on a terminal failure/refund, or ``JobPollTimeoutError``
    if ``poll_timeout`` elapses first. ``job_store``, if given, is updated via
    ``mark_completed``/``mark_failed``/``save`` exactly like the original.
    """
    if record.provider_job_id is None:
        raise JobFailedError("Job record has no provider_job_id to poll")

    tools = client.discovered_tools()
    deadline = asyncio.get_event_loop().time() + poll_timeout
    while True:
        poll_arguments = schema_arguments(
            tools,
            poll_tool,
            {
                "mcpJobId": record.provider_job_id,
                "jobId": record.provider_job_id,
                "job_id": record.provider_job_id,
            },
        )
        parsed = await client.call_tool(poll_tool, poll_arguments)
        status = extract_status(parsed.data)

        if status in _TERMINAL_SUCCESS:
            if job_store is not None:
                job_store.mark_completed(record, parsed.as_dict(), record.credits)
            return parsed.as_dict()

        if status in _TERMINAL_FAILURE:
            refunded = status == "REFUNDED" or is_refunded(parsed.data)
            if job_store is not None:
                job_store.mark_failed(
                    record,
                    "REFUNDED" if refunded else "FAILED",
                    result=parsed.as_dict(),
                    refunded=refunded,
                )
            message = extract_message(parsed.data)
            raise JobFailedError(
                f"vidIQ job {record.provider_job_id} failed" + (f": {message}" if message else ""),
                refunded=refunded,
            )

        if status == "EXPIRED":
            if job_store is not None:
                job_store.mark_failed(record, "EXPIRED")
            raise JobFailedError(f"vidIQ job {record.provider_job_id} expired")

        if asyncio.get_event_loop().time() >= deadline:
            record.status = "RUNNING"
            if job_store is not None:
                job_store.save(record)
            raise JobPollTimeoutError(
                f"vidIQ job {record.provider_job_id} still running after {poll_timeout}s"
            )

        record.status = "RUNNING"
        if job_store is not None:
            job_store.save(record)
        await asyncio.sleep(poll_interval)
