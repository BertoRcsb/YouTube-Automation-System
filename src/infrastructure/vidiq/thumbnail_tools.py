"""vidIQ thumbnail tools: generate / refine / score, credit-guarded and idempotent."""

from __future__ import annotations

import base64
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import structlog

from src.application.ports.providers import GeneratedImage
from src.infrastructure.vidiq.job_store import VidIQJobStore
from src.infrastructure.vidiq.jobs import JobFailedError, JobPollTimeoutError, poll_job
from src.infrastructure.vidiq.schema_args import schema_arguments

if TYPE_CHECKING:
    from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard
    from src.infrastructure.vidiq.mcp_client import VidIQMcpClient

logger = structlog.get_logger(__name__)

_DOWNLOAD_TIMEOUT = 30.0


def _image_mime(image_bytes: bytes) -> str:
    return "image/png" if image_bytes[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


@dataclass(slots=True)
class VidIQThumbnailScore:
    score: int
    summary: str
    strengths: list[dict]
    improvements: list[dict]
    credits_used: float


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=_DOWNLOAD_TIMEOUT) as resp:  # noqa: S310
        payload = resp.read()
    if not isinstance(payload, bytes):
        raise ValueError("thumbnail response did not contain bytes")
    return payload


class VidIQThumbnailTools:
    def __init__(
        self,
        client: VidIQMcpClient,
        guard: CreditBudgetGuard,
        *,
        job_store: VidIQJobStore | None = None,
        known_costs: dict[str, float] | None = None,
        poll_interval: float = 3.0,
        poll_timeout: float = 180.0,
    ):
        self.client = client
        self.guard = guard
        self.job_store = job_store or VidIQJobStore()
        self.known_costs = known_costs or {}
        self._poll_interval = poll_interval
        self._poll_timeout = poll_timeout

    async def _tools(self):
        if not self.client.discovered_tools():
            await self.client.list_tools()
        return self.client.discovered_tools()

    async def _submit_and_wait(
        self,
        *,
        job_key: str,
        tool_name: str,
        desired_args: dict[str, Any],
    ) -> dict[str, Any]:
        cost = self.known_costs.get(tool_name)
        existing = self.job_store.find_reusable(job_key, tool_name)
        if existing is not None and existing.status == "COMPLETED" and existing.result is not None:
            logger.info("vidiq_thumbnail_job_reused", job_key=job_key, tool=tool_name)
            return existing.result

        tools = await self._tools()
        if existing is not None:
            record = existing
        else:
            self.guard.authorize(tool_name, cost)
            args = schema_arguments(tools, tool_name, desired_args)
            result = await self.client.call_tool(tool_name, args)
            self.guard.record(tool_name, cost)
            job_id = _job_id_from(result.data)
            record = self.job_store.record_submission(job_key, tool_name, job_id, credit_cost=cost)
            if job_id is None:
                # Synchronous completion: no job to poll.
                self.job_store.mark_completed(record, result.as_dict(), cost)
                return result.as_dict()

        try:
            return await poll_job(
                self.client,
                record,
                job_store=self.job_store,
                poll_interval=self._poll_interval,
                poll_timeout=self._poll_timeout,
            )
        except (JobFailedError, JobPollTimeoutError):
            self.guard.refund(tool_name, cost)
            raise

    async def generate(
        self,
        *,
        job_key: str,
        prompt: str,
        reference_image: bytes | None = None,
        video_id: str | None = None,
    ) -> GeneratedImage:
        tool_name = "vidiq_generate_thumbnail"
        desired: dict[str, Any] = {"prompt": prompt, "videoId": video_id}
        # NOTE: reference_image (raw bytes, no hosted URL) is intentionally not
        # forwarded here — the discovered schema for this tool expects a
        # hosted URL for referenceImages, which we don't have for raw bytes.
        payload = await self._submit_and_wait(
            job_key=job_key, tool_name=tool_name, desired_args=desired
        )
        cost = self.known_costs.get(tool_name)
        return self._to_generated_image(payload, tool_name=tool_name, prompt=prompt, cost=cost)

    async def refine(self, *, job_key: str, image: bytes, feedback: str) -> GeneratedImage:
        tool_name = "vidiq_refine_thumbnail"
        source = f"data:{_image_mime(image)};base64,{base64.b64encode(image).decode()}"
        desired: dict[str, Any] = {"instructions": feedback, "sourceThumbnail": source}
        payload = await self._submit_and_wait(
            job_key=job_key, tool_name=tool_name, desired_args=desired
        )
        cost = self.known_costs.get(tool_name)
        return self._to_generated_image(payload, tool_name=tool_name, prompt=feedback, cost=cost)

    def _to_generated_image(
        self, payload: dict[str, Any], *, tool_name: str, prompt: str, cost: float | None
    ) -> GeneratedImage:
        # The real vidIQ job-poll shape nests the tool's own output one level
        # deeper than the MCP envelope: {"data": {"result": {"imageUrl": ...}}}
        # (verified against a real vidiq_generate_thumbnail completion) --
        # also tolerate a flatter {"data": {"imageUrl": ...}} or top-level
        # shape in case the API changes.
        data = payload.get("data") if isinstance(payload, dict) else None
        image_url = None
        if isinstance(data, dict):
            result = data.get("result")
            if isinstance(result, dict):
                image_url = result.get("imageUrl") or result.get("image_url")
            if image_url is None:
                image_url = data.get("imageUrl") or data.get("image_url")
        if image_url is None and isinstance(payload, dict):
            image_url = payload.get("imageUrl") or payload.get("image_url")
        if not image_url:
            raise JobFailedError(f"{tool_name} completed without an imageUrl")
        image_bytes = _download(image_url)
        mime = "image/png" if image_bytes[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
        return GeneratedImage(
            image_bytes=image_bytes,
            mime=mime,
            provider="vidiq",
            model=tool_name,
            prompt=prompt,
            negative_prompt=None,
            width=1280,
            height=720,
            cost_usd_estimate=None,
            raw={"credits_used": cost, "payload": payload},
        )

    async def score(
        self,
        *,
        image: bytes | None = None,
        image_url: str | None = None,
        video_id: str | None = None,
        title: str | None = None,
    ) -> VidIQThumbnailScore:
        sources = [s for s in (image, image_url) if s is not None]
        if len(sources) > 1:
            raise ValueError("Provide at most one of image/image_url")
        if not sources and video_id is None:
            raise ValueError("One of image, image_url, or video_id must be given")

        tool_name = "vidiq_score_thumbnail"
        cost = self.known_costs.get(tool_name)
        tools = await self._tools()
        desired: dict[str, Any] = {"videoId": video_id, "title": title}
        if image is not None:
            desired["image"] = (
                f"data:{_image_mime(image)};base64,{base64.b64encode(image).decode()}"
            )
        elif image_url is not None:
            desired["image"] = image_url
        args = schema_arguments(tools, tool_name, desired)
        self.guard.authorize(tool_name, cost)
        result = await self.client.call_tool(tool_name, args)
        self.guard.record(tool_name, cost)
        data = result.data if isinstance(result.data, dict) else {}
        feedback = data.get("feedback") or {}
        credits_block = data.get("_credits") or {}
        return VidIQThumbnailScore(
            score=int(data.get("score", 0)),
            summary=str(feedback.get("summary", "")),
            strengths=list(feedback.get("strengths") or []),
            improvements=list(feedback.get("improvements") or []),
            credits_used=float(credits_block.get("used", cost or 0.0)),
        )

    async def score_title(
        self, title: str, *, video_id: str | None = None, channel_id: str | None = None
    ) -> dict:
        tool_name = "vidiq_score_title"
        cost = self.known_costs.get(tool_name)
        tools = await self._tools()
        desired = {"title": title, "videoId": video_id, "channelId": channel_id}
        args = schema_arguments(tools, tool_name, desired)
        self.guard.authorize(tool_name, cost)
        result = await self.client.call_tool(tool_name, args)
        self.guard.record(tool_name, cost)
        return result.data if isinstance(result.data, dict) else {}


def _job_id_from(data: Any) -> str | None:
    from src.infrastructure.vidiq.jobs import extract_job_id

    return extract_job_id(data)
