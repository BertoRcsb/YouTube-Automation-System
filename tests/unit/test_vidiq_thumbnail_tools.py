"""Tests for VidIQThumbnailTools: generate/refine/score, idempotency, refunds."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
from src.infrastructure.vidiq.job_store import VidIQJobStore
from src.infrastructure.vidiq.jobs import JobFailedError
from src.infrastructure.vidiq.mcp_client import VidIQCapabilities
from src.infrastructure.vidiq.models import VidIQTool
from src.infrastructure.vidiq.result_parser import parse_tool_result
from src.infrastructure.vidiq.settings import VidIQSettings
from src.infrastructure.vidiq.thumbnail_tools import VidIQThumbnailTools

pytestmark = pytest.mark.unit

TOOLS = [
    VidIQTool(
        name="vidiq_generate_thumbnail",
        input_schema={"properties": {"prompt": {"type": "string"}, "videoId": {"type": "string"}}},
    ),
    VidIQTool(
        name="vidiq_refine_thumbnail",
        input_schema={
            "properties": {
                "instructions": {"type": "string"},
                "sourceThumbnail": {"type": "string"},
            }
        },
    ),
    VidIQTool(
        name="vidiq_score_thumbnail",
        input_schema={
            "properties": {
                "videoId": {"type": "string"},
                "title": {"type": "string"},
                "image": {"type": "string"},
            }
        },
    ),
    VidIQTool(
        name="vidiq_score_title",
        input_schema={
            "properties": {
                "title": {"type": "string"},
                "videoId": {"type": "string"},
                "channelId": {"type": "string"},
            }
        },
    ),
    VidIQTool(
        name="vidiq_job_poll",
        input_schema={"properties": {"mcpJobId": {"type": "string"}}, "required": ["mcpJobId"]},
    ),
]


class FakeMcpClient:
    def __init__(self, tools, responses):
        self.settings = VidIQSettings()
        self._tools = tools
        self._responses = responses
        self.calls: list[tuple[str, dict]] = []

    def discovered_tools(self):
        return list(self._tools)

    def capabilities(self):
        return VidIQCapabilities.from_tools(self._tools)

    async def list_tools(self):
        return list(self._tools)

    async def call_tool(self, name, arguments=None):
        self.calls.append((name, arguments or {}))
        response = self._responses[name]
        if callable(response):
            response = response(arguments or {})
        return parse_tool_result(name, response)


def _result(structured=None, texts=(), is_error=False):
    content = [SimpleNamespace(type="text", text=t) for t in texts]
    return SimpleNamespace(structuredContent=structured, content=content, isError=is_error)


def _guard(allow=True, max_credits=100.0):
    return CreditBudgetGuard(
        CreditPolicy(allow_credit_usage=allow, max_credits_per_video=max_credits)
    )


async def test_generate_success(tmp_path):
    poll_count = {"n": 0}

    def poll_response(args):
        poll_count["n"] += 1
        return _result(
            structured={"status": "completed", "imageUrl": "https://example.com/hero.jpg"}
        )

    client = FakeMcpClient(
        TOOLS,
        {
            "vidiq_generate_thumbnail": _result(structured={"mcpJobId": "job-1"}),
            "vidiq_job_poll": poll_response,
        },
    )
    guard = _guard()
    store = VidIQJobStore(str(tmp_path))
    tools = VidIQThumbnailTools(
        client,
        guard,
        job_store=store,
        known_costs={"vidiq_generate_thumbnail": 22.0},
        poll_interval=0.001,
    )

    with patch("src.infrastructure.vidiq.thumbnail_tools._download", return_value=b"fakejpegbytes"):
        image = await tools.generate(job_key="run1#concept_A", prompt="a hero")

    assert image.provider == "vidiq"
    assert image.image_bytes == b"fakejpegbytes"
    assert guard.spent == 22.0
    assert poll_count["n"] >= 1


async def test_generate_parses_real_nested_job_poll_shape(tmp_path):
    """Regression: the real vidiq_job_poll completion nests the tool's own
    output one level deeper than a flat {"imageUrl": ...} -- the structured
    content is {"data": {..., "result": {"imageUrl": ...}}}. Captured from a
    real vidiq_generate_thumbnail run; a prior version of this parser only
    checked payload["data"]["imageUrl"] and raised JobFailedError despite
    the job having completed successfully (after real credits were spent).
    """

    def poll_response(args):
        return _result(
            structured={
                "mcpJobId": "job-1",
                "toolName": "vidiq_generate_thumbnail",
                "status": "completed",
                "result": {
                    "videoId": "kpp5maZCiyg",
                    "imageUrl": "https://example.com/real-shape-hero.png",
                    "score": 91,
                },
            }
        )

    client = FakeMcpClient(
        TOOLS,
        {
            "vidiq_generate_thumbnail": _result(structured={"mcpJobId": "job-1"}),
            "vidiq_job_poll": poll_response,
        },
    )
    guard = _guard()
    store = VidIQJobStore(str(tmp_path))
    tools = VidIQThumbnailTools(
        client,
        guard,
        job_store=store,
        known_costs={"vidiq_generate_thumbnail": 22.0},
        poll_interval=0.001,
    )

    with patch(
        "src.infrastructure.vidiq.thumbnail_tools._download", return_value=b"fakepngbytes"
    ) as mock_download:
        image = await tools.generate(job_key="run1#concept_nested", prompt="a hero")

    mock_download.assert_called_once_with("https://example.com/real-shape-hero.png")
    assert image.image_bytes == b"fakepngbytes"


async def test_generate_idempotent_single_submit(tmp_path):
    def poll_response(args):
        return _result(
            structured={"status": "completed", "imageUrl": "https://example.com/hero.jpg"}
        )

    client = FakeMcpClient(
        TOOLS,
        {
            "vidiq_generate_thumbnail": _result(structured={"mcpJobId": "job-1"}),
            "vidiq_job_poll": poll_response,
        },
    )
    guard = _guard()
    store = VidIQJobStore(str(tmp_path))
    tools = VidIQThumbnailTools(
        client,
        guard,
        job_store=store,
        known_costs={"vidiq_generate_thumbnail": 22.0},
        poll_interval=0.001,
    )

    with patch("src.infrastructure.vidiq.thumbnail_tools._download", return_value=b"fakejpegbytes"):
        await tools.generate(job_key="run1#concept_A", prompt="a hero")
        await tools.generate(job_key="run1#concept_A", prompt="a hero")

    submit_calls = [c for c in client.calls if c[0] == "vidiq_generate_thumbnail"]
    assert len(submit_calls) == 1
    assert guard.spent == 22.0  # only charged once


async def test_generate_refund_on_failure(tmp_path):
    def poll_response(args):
        return _result(structured={"status": "failed", "refunded": True})

    client = FakeMcpClient(
        TOOLS,
        {
            "vidiq_generate_thumbnail": _result(structured={"mcpJobId": "job-2"}),
            "vidiq_job_poll": poll_response,
        },
    )
    guard = _guard()
    store = VidIQJobStore(str(tmp_path))
    tools = VidIQThumbnailTools(
        client,
        guard,
        job_store=store,
        known_costs={"vidiq_generate_thumbnail": 22.0},
        poll_interval=0.001,
    )

    with pytest.raises(JobFailedError):
        await tools.generate(job_key="run1#concept_B", prompt="a hero")

    assert guard.spent == 0.0  # charged then refunded


async def test_score_thumbnail_parses_shape(tmp_path):
    client = FakeMcpClient(
        TOOLS,
        {
            "vidiq_score_thumbnail": _result(
                structured={
                    "score": 83,
                    "feedback": {
                        "summary": "good",
                        "strengths": [{"k": "v"}],
                        "improvements": [{"k": "v2"}],
                    },
                    "_credits": {"used": 5},
                }
            )
        },
    )
    guard = _guard()
    tools = VidIQThumbnailTools(client, guard, known_costs={"vidiq_score_thumbnail": 5.0})

    result = await tools.score(video_id="abc123")

    assert result.score == 83
    assert result.summary == "good"
    assert result.credits_used == 5.0
    assert guard.spent == 5.0


async def test_score_title_parses_shape(tmp_path):
    client = FakeMcpClient(
        TOOLS, {"vidiq_score_title": _result(structured={"score": 80, "_credits": {"used": 5}})}
    )
    guard = _guard()
    tools = VidIQThumbnailTools(client, guard, known_costs={"vidiq_score_title": 5.0})

    result = await tools.score_title("My Title", video_id="abc123")

    assert result["score"] == 80
    assert guard.spent == 5.0


async def test_default_known_costs_values():
    from src.infrastructure.vidiq.settings import DEFAULT_KNOWN_COSTS

    assert DEFAULT_KNOWN_COSTS["vidiq_generate_thumbnail"] == 22.0
    assert DEFAULT_KNOWN_COSTS["vidiq_score_thumbnail"] == 5.0


def test_similar_thumbnails_capability_hint_does_not_match_generate_thumbnail():
    tools = [
        VidIQTool(name="vidiq_similar_thumbnails"),
        VidIQTool(name="vidiq_generate_thumbnail"),
    ]
    caps = VidIQCapabilities.from_tools(tools)
    assert caps.resolve("similar_thumbnails") == "vidiq_similar_thumbnails"
    assert caps.resolve("generate_thumbnail") == "vidiq_generate_thumbnail"
