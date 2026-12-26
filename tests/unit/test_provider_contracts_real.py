"""Offline provider/ledger contracts; actual SDK exceptions and local subprocesses."""

import sys

import anthropic
import httpx
import pytest
from google.api_core.exceptions import ResourceExhausted

from src.application.services.retry_policy import RetryCategory
from src.application.services.vidiq_study import _itens
from src.infrastructure.ai.cli_text_providers import _run_cli
from src.infrastructure.ai.codex_cli_image_provider import _valid_usage
from src.infrastructure.ai.llm_seo_provider import LLMSeoProvider
from src.infrastructure.ai.routing import error_classifier
from src.infrastructure.vidiq.credit_ledger import CreditLedger, _valid_shape
from src.infrastructure.youtube.thumbnail_fetch import fetch_official_thumbnail


def test_real_sdk_rate_limits_are_classified_without_requests():
    response = httpx.Response(
        429,
        headers={"Retry-After": "7"},
        request=httpx.Request("POST", "https://example.invalid"),
    )
    anthropic_error = anthropic.RateLimitError("rate limit", response=response, body=None)
    result = error_classifier.classify(anthropic_error)
    assert result.category is RetryCategory.RATE_LIMIT
    assert result.retry_after_seconds == 7
    assert (
        error_classifier.classify(ResourceExhausted("limit")).category is RetryCategory.RATE_LIMIT
    )

    # OpenAI is an optional SDK, so verify its actual installed/absent contract.
    openai_sdk = error_classifier._openai_module
    if openai_sdk is not None:
        openai_error = openai_sdk.RateLimitError("rate limit", response=response, body=None)
        result = error_classifier.classify(openai_error)
        assert result.category is RetryCategory.RATE_LIMIT
        assert result.retry_after_seconds == 7
    else:
        assert error_classifier._optional_module("openai") is None


@pytest.mark.parametrize("payload", [[], "text", 4, None, {"text": []}, {"json": [1]}])
def test_llm_parser_rejects_non_object_payloads(payload):
    assert LLMSeoProvider._extract_json(payload) is None


def test_local_json_parsers_preserve_objects_and_list_values():
    assert LLMSeoProvider._extract_json({"json": {"title": "real"}}) == {"title": "real"}
    assert LLMSeoProvider._extract_json({"text": 'prefix {"title":"real"} suffix'}) == {
        "title": "real"
    }
    assert _itens({"items": ["a", "b"]}) == ["a", "b"]
    assert _itens({"items": "not a list"}) == []


@pytest.mark.asyncio
async def test_cli_reports_actual_subprocess_exit_and_stdout():
    stdout, returncode = await _run_cli(
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read()); sys.exit(7)",
        ],
        stdin_data=b"local-test",
        timeout_s=15,
        label="local process",
    )
    assert stdout == b"local-test"
    assert returncode == 7


def test_credit_ledger_persists_actual_costs_and_refuses_unknown_or_over_cap(tmp_path):
    path = tmp_path / "ledger.json"
    ledger = CreditLedger(path=path, monthly_cap=10, daily_cap=3)
    assert ledger.can_spend(None)[0] is False
    with pytest.raises(ValueError, match="desconhecido"):
        ledger.record("tool", None)
    ledger.record("tool", 2.0)
    reopened = CreditLedger(path=path, monthly_cap=10, daily_cap=3)
    assert reopened.known_cost("tool") == 2.0
    assert reopened.remaining_today() == 1.0
    assert reopened.can_spend(2.0)[0] is False
    assert _valid_shape(reopened.snapshot())
    assert not _valid_shape({"month": "x", "spent": True, "daily": {}, "tools": {}})
    assert _valid_usage({"today": 3})
    assert not _valid_usage({"today": True})


def test_official_thumbnail_guard_refuses_non_official_hosts_without_fetch():
    for value in ("http://i.ytimg.com/foo", "https://i.ytimg.com.example.invalid/foo"):
        with pytest.raises(ValueError, match="official HTTPS"):
            fetch_official_thumbnail(value)
