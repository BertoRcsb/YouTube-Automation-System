"""Unit tests for the vidIQ MCP integration.

Covers: OAuth token storage, result parsing, capability discovery,
credit guard, paid-submit idempotency, async job polling, composition
root wiring and blocker handling.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from src.application.ports.video_understanding_provider import (
    ProviderCapabilityError,
    TransientProviderError,
)
from src.infrastructure.analysis.run_store import AnalysisRunStore
from src.infrastructure.vidiq.credit_guard import (
    CreditApprovalRequiredError,
    CreditBudgetGuard,
    CreditPolicy,
    InsufficientCreditsError,
)
from src.infrastructure.vidiq.job_store import VidIQJobStore
from src.infrastructure.vidiq.mcp_client import VidIQCapabilities
from src.infrastructure.vidiq.models import VidIQTool
from src.infrastructure.vidiq.research_cache import VidIQResearchCache
from src.infrastructure.vidiq.result_parser import parse_tool_result
from src.infrastructure.vidiq.settings import VidIQSettings
from src.infrastructure.vidiq.token_storage import SecretProviderMcpTokenStorage
from src.infrastructure.vidiq.vidiq_video_understanding_provider import (
    PaidJobRetryRequiredError,
    PrivateVideoUnavailableError,
    VidIQVideoUnderstandingProvider,
    extract_balance,
)

pytestmark = pytest.mark.unit

CANARY = "YyjPoVyb46E"


class FakeSecretProvider:
    def __init__(self):
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str:
        return self.data[key]

    async def set(self, key: str, value: str) -> None:
        self.data[key] = value

    async def exists(self, key: str) -> bool:
        return key in self.data


# ---------------------------------------------------------------------------
# OAuth TokenStorage
# ---------------------------------------------------------------------------


class TestSecretProviderTokenStorage:
    async def test_roundtrip_tokens_with_refresh(self):
        from mcp.shared.auth import OAuthToken

        secrets = FakeSecretProvider()
        storage = SecretProviderMcpTokenStorage(secrets)
        assert await storage.get_tokens() is None

        tokens = OAuthToken(access_token="at-123", token_type="Bearer", refresh_token="rt-456")
        await storage.set_tokens(tokens)

        loaded = await storage.get_tokens()
        assert loaded is not None
        assert loaded.access_token == "at-123"
        assert loaded.refresh_token == "rt-456"
        # Persisted under the dedicated secret key, as JSON.
        assert "vidiq_mcp_oauth_tokens" in secrets.data
        assert json.loads(secrets.data["vidiq_mcp_oauth_tokens"])["access_token"] == "at-123"

    async def test_roundtrip_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull

        secrets = FakeSecretProvider()
        storage = SecretProviderMcpTokenStorage(secrets)
        assert await storage.get_client_info() is None

        info = OAuthClientInformationFull(
            client_id="client-abc",
            redirect_uris=["http://localhost:8889/integrations/vidiq/oauth/callback"],
        )
        await storage.set_client_info(info)
        loaded = await storage.get_client_info()
        assert loaded is not None
        assert loaded.client_id == "client-abc"
        assert "vidiq_mcp_client_info" in secrets.data

    async def test_corrupt_payload_returns_none(self):
        secrets = FakeSecretProvider()
        secrets.data["vidiq_mcp_oauth_tokens"] = "not-json"
        storage = SecretProviderMcpTokenStorage(secrets)
        assert await storage.get_tokens() is None

    async def test_refreshed_tokens_overwrite(self):
        from mcp.shared.auth import OAuthToken

        secrets = FakeSecretProvider()
        storage = SecretProviderMcpTokenStorage(secrets)
        await storage.set_tokens(
            OAuthToken(access_token="old", token_type="Bearer", refresh_token="r1")
        )
        await storage.set_tokens(
            OAuthToken(access_token="new", token_type="Bearer", refresh_token="r2")
        )
        loaded = await storage.get_tokens()
        assert loaded.access_token == "new"
        assert loaded.refresh_token == "r2"

    async def test_refresh_without_new_refresh_token_keeps_old_and_stamps_time(self):
        from mcp.shared.auth import OAuthToken

        secrets = FakeSecretProvider()
        storage = SecretProviderMcpTokenStorage(secrets)
        await storage.set_tokens(
            OAuthToken(access_token="old", token_type="Bearer", refresh_token="r1")
        )
        before = time.time()
        # RFC 6749 section 6: a refresh answer may omit the refresh token.
        await storage.set_tokens(
            OAuthToken(access_token="new", token_type="Bearer", expires_in=1800)
        )

        loaded = await storage.get_tokens()
        assert loaded.access_token == "new"
        assert loaded.refresh_token == "r1"
        stored = json.loads(secrets.data["vidiq_mcp_oauth_tokens"])
        assert before <= stored["obtained_at"] <= time.time()

    async def test_stored_json_with_obtained_at_still_loads_as_oauth_token(self):
        from mcp.shared.auth import OAuthToken

        raw = json.dumps(
            {
                "access_token": "at-1",
                "token_type": "Bearer",
                "expires_in": 1800,
                "refresh_token": "rt-1",
                "obtained_at": 1765000000.5,
            }
        )
        # The SDK model must keep ignoring the extra field, or stored logins stop loading.
        parsed = OAuthToken.model_validate_json(raw)
        assert (parsed.access_token, parsed.refresh_token, parsed.expires_in) == (
            "at-1",
            "rt-1",
            1800,
        )

        secrets = FakeSecretProvider()
        secrets.data["vidiq_mcp_oauth_tokens"] = raw
        loaded = await SecretProviderMcpTokenStorage(secrets).get_tokens()
        assert isinstance(loaded, OAuthToken)
        assert loaded.access_token == "at-1"

    async def test_token_expires_at_is_obtained_at_plus_expires_in(self):
        from mcp.shared.auth import OAuthToken

        secrets = FakeSecretProvider()
        storage = SecretProviderMcpTokenStorage(secrets)
        before = time.time()
        await storage.set_tokens(
            OAuthToken(access_token="at", token_type="Bearer", refresh_token="rt", expires_in=1800)
        )
        expires_at = await storage.token_expires_at()
        assert before + 1800 <= expires_at <= time.time() + 1800

    @pytest.mark.parametrize(
        "stored",
        [
            None,
            "not-json",
            "[]",
            # Stored before obtained_at existed: the age is unknown.
            json.dumps({"access_token": "at", "token_type": "Bearer", "expires_in": 1800}),
            # The server did not say how long the token lasts.
            json.dumps({"access_token": "at", "token_type": "Bearer", "obtained_at": 1765000000.0}),
        ],
        ids=["no-token", "not-json", "not-an-object", "no-obtained-at", "no-expires-in"],
    )
    async def test_token_expires_at_is_none_when_the_expiry_is_unknown(self, stored):
        secrets = FakeSecretProvider()
        if stored is not None:
            secrets.data["vidiq_mcp_oauth_tokens"] = stored
        assert await SecretProviderMcpTokenStorage(secrets).token_expires_at() is None


# ---------------------------------------------------------------------------
# Result parser
# ---------------------------------------------------------------------------


def _result(structured=None, texts=(), is_error=False):
    content = [SimpleNamespace(type="text", text=t) for t in texts]
    return SimpleNamespace(structuredContent=structured, content=content, isError=is_error)


class TestResultParser:
    def test_prefers_structured_content(self):
        parsed = parse_tool_result("t", _result(structured={"a": 1}, texts=['{"a": 2}']))
        assert parsed.data == {"a": 1}
        assert parsed.raw["structured_content"] == {"a": 1}

    def test_parses_json_text_content(self):
        parsed = parse_tool_result("t", _result(texts=['{"balance": 42}']))
        assert parsed.data == {"balance": 42}
        assert parsed.text == '{"balance": 42}'

    def test_plain_text_preserved(self):
        parsed = parse_tool_result("t", _result(texts=["hello world"]))
        assert parsed.data == "hello world"

    def test_parses_labelled_trailing_json(self):
        parsed = parse_tool_result(
            "t",
            _result(
                texts=[
                    'Summary first.\n\nKeyword data (JSON):\n{"relatedKeywords":[{"keyword":"arma"}]}'
                ]
            ),
        )
        assert parsed.data == {"relatedKeywords": [{"keyword": "arma"}]}

    def test_invalid_json_falls_back_to_text(self):
        parsed = parse_tool_result("t", _result(texts=["{broken json"]))
        assert parsed.data == "{broken json"

    def test_error_flag_and_raw_preserved(self):
        parsed = parse_tool_result("t", _result(texts=["boom"], is_error=True))
        assert parsed.is_error is True
        assert parsed.raw["content"][0]["text"] == "boom"


# ---------------------------------------------------------------------------
# Capability discovery
# ---------------------------------------------------------------------------


class TestCapabilities:
    def test_resolves_expected_aliases(self):
        tools = [
            VidIQTool(name="vidiq_balance"),
            VidIQTool(name="vidiq_video_watch"),
            VidIQTool(name="vidiq_keyword_research"),
            VidIQTool(name="vidiq_job_poll"),
        ]
        caps = VidIQCapabilities.from_tools(tools)
        assert caps.resolve("balance") == "vidiq_balance"
        assert caps.resolve("video_watch") == "vidiq_video_watch"
        assert caps.resolve("keyword_research") == "vidiq_keyword_research"
        assert caps.resolve("job_poll") == "vidiq_job_poll"

    def test_missing_tool_is_unavailable_never_mocked(self):
        caps = VidIQCapabilities.from_tools([VidIQTool(name="vidiq_balance")])
        assert caps.resolve("video_watch") is None
        assert caps.matrix()["video_watch"] == "UNAVAILABLE"
        assert caps.matrix()["balance"] == "AVAILABLE"

    def test_hint_matching(self):
        caps = VidIQCapabilities.from_tools([VidIQTool(name="watch_video_deep")])
        assert caps.resolve("video_watch") == "watch_video_deep"

    def test_resolves_youtube_authorization(self):
        caps = VidIQCapabilities.from_tools([VidIQTool(name="vidiq_authorize_with_youtube")])
        assert caps.resolve("youtube_authorization") == "vidiq_authorize_with_youtube"


# ---------------------------------------------------------------------------
# Credit guard
# ---------------------------------------------------------------------------


class TestCreditBudgetGuard:
    def test_approval_required_by_default(self):
        guard = CreditBudgetGuard(CreditPolicy())
        with pytest.raises(CreditApprovalRequiredError):
            guard.authorize("vidiq_video_watch", 5.0)

    def test_authorized_within_budget(self):
        guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True, max_credits_per_video=10))
        guard.authorize("vidiq_video_watch", 5.0)
        guard.record("vidiq_video_watch", 5.0)
        assert guard.spent == 5.0

    def test_budget_exceeded(self):
        guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True, max_credits_per_video=4))
        with pytest.raises(InsufficientCreditsError):
            guard.authorize("vidiq_video_watch", 5.0)

    def test_balance_reserve_enforced(self):
        guard = CreditBudgetGuard(
            CreditPolicy(allow_credit_usage=True, max_credits_per_video=50, min_credit_reserve=10),
            balance=12.0,
        )
        with pytest.raises(InsufficientCreditsError):
            guard.authorize("vidiq_video_watch", 5.0)

    def test_unknown_cost_requires_approval_when_policy_demands(self):
        guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True, require_known_cost=True))
        with pytest.raises(CreditApprovalRequiredError):
            guard.authorize("vidiq_video_watch", None)

    def test_unknown_cost_allowed_when_authorized(self):
        guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True))
        guard.authorize("vidiq_video_watch", None)

    def test_initialize_run_resets_lifecycle_preserves_policy(self):
        """Test that initialize_run clears spent/ledger but keeps the policy."""
        guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True, max_credits_per_video=50))
        guard.record("tool1", 5.0)
        guard.record("tool2", 3.0)
        assert guard.spent == 8.0
        assert len(guard.ledger) == 2

        # Initialize run with a new balance
        guard.initialize_run(balance=100.0)
        assert guard.spent == 0.0
        assert guard.balance == 100.0
        assert len(guard.ledger) == 0
        # Policy should be unchanged
        assert guard.policy.allow_credit_usage is True
        assert guard.policy.max_credits_per_video == 50


# ---------------------------------------------------------------------------
# Provider: idempotency, polling, private video, balance
# ---------------------------------------------------------------------------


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

    async def call_capability(self, capability, arguments=None):
        tool = self.capabilities().resolve(capability)
        return await self.call_tool(tool, arguments)

    async def close(self) -> None:
        pass


WATCH_TOOLS = [
    VidIQTool(
        name="vidiq_video_watch",
        description="Watch a video. Costs 5 credits.",
        input_schema={"properties": {"video_id": {"type": "string"}}},
    ),
    VidIQTool(
        name="vidiq_job_poll",
        input_schema={
            "properties": {"mcpJobId": {"type": "string"}},
            "required": ["mcpJobId"],
        },
    ),
    VidIQTool(name="vidiq_balance"),
]


def _provider(client, tmp_path, allow=True, **kwargs):
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=allow, max_credits_per_video=50))
    return VidIQVideoUnderstandingProvider(
        client,
        guard,
        allow_paid_job_retry=kwargs.get("allow_paid_job_retry"),
        job_store=VidIQJobStore(str(tmp_path)),
        research_cache=VidIQResearchCache(str(tmp_path)),
        poll_interval_seconds=0.01,
        poll_timeout_seconds=kwargs.get("poll_timeout_seconds", 5),
    )


class TestProvider:
    async def test_credit_approval_required_blocks_video_watch(self, tmp_path):
        client = FakeMcpClient(WATCH_TOOLS, {})
        provider = _provider(client, tmp_path, allow=False)
        with pytest.raises(CreditApprovalRequiredError):
            await provider.analyze_video(CANARY)
        assert client.calls == []  # nothing paid was submitted

    async def test_video_watch_unavailable(self, tmp_path):
        client = FakeMcpClient([VidIQTool(name="vidiq_balance")], {})
        provider = _provider(client, tmp_path)
        with pytest.raises(ProviderCapabilityError):
            await provider.analyze_video(CANARY)

    async def test_synchronous_watch_result(self, tmp_path):
        client = FakeMcpClient(
            WATCH_TOOLS,
            {
                "vidiq_video_watch": _result(
                    structured={"summary": "gameplay of Elden Ring boss fight"}
                )
            },
        )
        provider = _provider(client, tmp_path)
        evidence = await provider.analyze_video(CANARY)
        assert evidence["capability"] == "AVAILABLE"
        assert evidence["youtube_video_id"] == CANARY
        assert provider.guard.spent == 5.0

    async def test_async_job_polled_to_completion(self, tmp_path):
        polls = {"count": 0}

        def poll_response(args):
            polls["count"] += 1
            if polls["count"] < 3:
                return _result(structured={"status": "RUNNING", "job_id": "job-1"})
            return _result(structured={"status": "COMPLETED", "job_id": "job-1", "summary": "done"})

        client = FakeMcpClient(
            WATCH_TOOLS,
            {
                "vidiq_video_watch": _result(structured={"job_id": "job-1", "status": "PENDING"}),
                "vidiq_job_poll": poll_response,
            },
        )
        provider = _provider(client, tmp_path)
        evidence = await provider.analyze_video(CANARY)
        assert evidence["capability"] == "AVAILABLE"
        submits = [c for c in client.calls if c[0] == "vidiq_video_watch"]
        assert len(submits) == 1  # submitted exactly once
        poll_calls = [args for name, args in client.calls if name == "vidiq_job_poll"]
        assert poll_calls[0] == {"mcpJobId": "job-1"}

    async def test_poll_timeout_does_not_resubmit(self, tmp_path):
        client = FakeMcpClient(
            WATCH_TOOLS,
            {
                "vidiq_video_watch": _result(structured={"job_id": "job-1", "status": "PENDING"}),
                "vidiq_job_poll": _result(structured={"status": "RUNNING"}),
            },
        )
        provider = _provider(client, tmp_path, poll_timeout_seconds=0.05)
        with pytest.raises(TransientProviderError):
            await provider.analyze_video(CANARY)

        # Retry: must poll the SAME job, never resubmit the paid call.
        client2 = FakeMcpClient(
            WATCH_TOOLS,
            {
                "vidiq_video_watch": _result(structured={"job_id": "job-2", "status": "PENDING"}),
                "vidiq_job_poll": _result(structured={"status": "COMPLETED", "summary": "ok"}),
            },
        )
        provider2 = _provider(client2, tmp_path)
        evidence = await provider2.analyze_video(CANARY)
        assert evidence["capability"] == "AVAILABLE"
        assert [c for c in client2.calls if c[0] == "vidiq_video_watch"] == []
        assert provider2.guard.spent == 5.0
        assert provider2.guard.ledger[0]["source"] == "persisted_job"
        record = provider2.job_store.find(CANARY, "vidiq_video_watch")
        assert record.provider_job_id == "job-1"
        assert record.status == "COMPLETED"

    async def test_legacy_submitted_job_restores_inferred_credit_cost(self, tmp_path):
        client = FakeMcpClient(
            WATCH_TOOLS,
            {"vidiq_job_poll": _result(structured={"status": "COMPLETED", "summary": "ok"})},
        )
        provider = _provider(client, tmp_path)
        legacy = provider.job_store.record_submission(
            CANARY,
            "vidiq_video_watch",
            "legacy-job",
        )
        assert legacy.credits is None

        await provider.analyze_video(CANARY)

        migrated = provider.job_store.find(CANARY, "vidiq_video_watch")
        assert migrated is not None
        assert migrated.credits == 5.0
        assert provider.guard.spent == 5.0
        assert [call for call in client.calls if call[0] == "vidiq_video_watch"] == []

    async def test_completed_job_reused_without_new_call(self, tmp_path):
        client = FakeMcpClient(
            WATCH_TOOLS,
            {"vidiq_video_watch": _result(structured={"summary": "first run"})},
        )
        provider = _provider(client, tmp_path)
        await provider.analyze_video(CANARY)

        client2 = FakeMcpClient(WATCH_TOOLS, {})
        provider2 = _provider(client2, tmp_path, allow=False)  # no credits needed for reuse
        evidence = await provider2.analyze_video(CANARY)
        assert evidence["capability"] == "AVAILABLE"
        assert [c for c in client2.calls if c[0] == "vidiq_video_watch"] == []

    async def test_failed_paid_job_is_not_resubmitted_automatically(self, tmp_path):
        first = FakeMcpClient(
            WATCH_TOOLS,
            {"vidiq_video_watch": _result(structured={"summary": "first run"})},
        )
        provider = _provider(first, tmp_path)
        record = provider.job_store.record_submission(CANARY, "vidiq_video_watch", "job-failed")
        provider.job_store.mark_failed(record)

        second = FakeMcpClient(WATCH_TOOLS, {})
        provider2 = _provider(second, tmp_path)
        with pytest.raises(PaidJobRetryRequiredError):
            await provider2.analyze_video(CANARY)
        assert second.calls == []

    async def test_failed_private_job_requests_private_access_or_local_asset(self, tmp_path):
        client = FakeMcpClient(WATCH_TOOLS, {})
        provider = _provider(client, tmp_path)
        record = provider.job_store.record_submission(CANARY, "vidiq_video_watch", "job-failed")
        provider.job_store.mark_failed(record)

        with pytest.raises(PrivateVideoUnavailableError, match="verified local asset"):
            await provider.analyze_video(CANARY, private=True)
        assert client.calls == []

    async def test_failed_paid_job_retry_requires_explicit_flag_and_archives_record(self, tmp_path):
        client = FakeMcpClient(
            WATCH_TOOLS,
            {"vidiq_video_watch": _result(structured={"summary": "retried safely"})},
        )
        provider = _provider(client, tmp_path, allow_paid_job_retry=True)
        failed = provider.job_store.record_submission(CANARY, "vidiq_video_watch", "old-job")
        provider.job_store.mark_failed(failed)

        result = await provider.analyze_video(CANARY)

        assert result["capability"] == "AVAILABLE"
        assert len([call for call in client.calls if call[0] == "vidiq_video_watch"]) == 1
        archives = list((tmp_path / "vidiq_jobs" / CANARY).glob("vidiq_video_watch.failed.*.json"))
        assert len(archives) == 1

    async def test_private_video_unavailable(self, tmp_path):
        client = FakeMcpClient(
            WATCH_TOOLS,
            {
                "vidiq_video_watch": _result(
                    texts=["Video is private and not accessible"], is_error=True
                )
            },
        )
        provider = _provider(client, tmp_path)
        with pytest.raises(PrivateVideoUnavailableError):
            await provider.analyze_video(CANARY, private=True)

    async def test_refunded_job_persists_error_payload_and_releases_budget(self, tmp_path):
        client = FakeMcpClient(
            WATCH_TOOLS,
            {
                "vidiq_video_watch": _result(
                    structured={"job_id": "job-refunded", "status": "PENDING"}
                ),
                "vidiq_job_poll": _result(
                    structured={
                        "status": "refunded",
                        "refunded": True,
                        "message": "upstream parse error",
                        "errorCode": "upstream_parse_error",
                    }
                ),
            },
        )
        provider = _provider(client, tmp_path)

        with pytest.raises(PrivateVideoUnavailableError, match="upstream parse error"):
            await provider.analyze_video(CANARY, private=True)

        record = provider.job_store.find(CANARY, "vidiq_video_watch")
        assert record is not None
        assert record.status == "REFUNDED"
        assert record.refunded is True
        assert record.result["data"]["errorCode"] == "upstream_parse_error"
        assert provider.guard.spent == 0.0
        assert provider.guard.ledger[-1]["source"] == "provider_refund"

    async def test_balance_unavailable_returns_none(self, tmp_path):
        client = FakeMcpClient([VidIQTool(name="vidiq_video_watch")], {})
        provider = _provider(client, tmp_path)
        assert await provider.fetch_balance() is None

    def test_extract_balance_variants(self):
        assert extract_balance(parse_tool_result("b", _result(structured={"balance": 37}))) == 37.0
        assert (
            extract_balance(parse_tool_result("b", _result(texts=["You have 12 credits"]))) == 12.0
        )
        assert extract_balance(parse_tool_result("b", _result(texts=["no numbers here"]))) is None

    def test_unknown_server_cost_uses_configured_conservative_estimate(self, tmp_path):
        client = FakeMcpClient([VidIQTool(name="vidiq_keyword_research")], {})
        client.settings.default_credit_cost = 5.0
        provider = _provider(client, tmp_path)
        assert provider._discover_cost("vidiq_keyword_research") == 5.0

    async def test_research_uses_current_vidiq_contracts_and_two_markets(self, tmp_path):
        tools = [
            VidIQTool(
                name="vidiq_keyword_research",
                input_schema={
                    "properties": {
                        "mode": {"type": "string", "enum": ["research"]},
                        "keyword": {"type": "string"},
                        "country": {"type": "string"},
                        "includeRelated": {"type": "boolean"},
                    }
                },
            ),
            VidIQTool(
                name="vidiq_trending_videos",
                input_schema={
                    "properties": {
                        "videoFormat": {"type": "string", "enum": ["long", "short"]},
                        "titleQuery": {"type": "string"},
                        "videoTitleLanguage": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                    "required": ["videoFormat"],
                },
            ),
            VidIQTool(
                name="vidiq_outliers",
                input_schema={
                    "properties": {
                        "keyword": {"type": "string"},
                        "contentType": {"type": "string"},
                        "language": {"type": "string"},
                        "publishedWithin": {"type": "string"},
                        "limit": {"type": "integer"},
                    }
                },
            ),
            VidIQTool(
                name="vidiq_similar_videos",
                input_schema={
                    "properties": {
                        "videoId": {"type": "string"},
                        "matchOn": {"type": "string"},
                        "contentType": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                    "required": ["videoId"],
                },
            ),
            VidIQTool(
                name="vidiq_similar_thumbnails",
                input_schema={
                    "properties": {
                        "videoId": {"type": "string"},
                        "publishedWithin": {"type": "string"},
                        "limit": {"type": "integer"},
                    }
                },
            ),
        ]
        responses = {tool.name: _result(structured={"videos": []}) for tool in tools}
        client = FakeMcpClient(tools, responses)
        provider = _provider(client, tmp_path)

        research = await provider.run_research(
            ["arma reforger", "ps5", "pve"], video_id=CANARY, region="BR"
        )

        keyword_calls = [args for name, args in client.calls if name == "vidiq_keyword_research"]
        assert keyword_calls[0]["mode"] == "research"
        assert keyword_calls[0]["keyword"] == "arma reforger ps5 pve"
        assert keyword_calls[0]["country"] == "BR"
        trending_calls = [args for name, args in client.calls if name == "vidiq_trending_videos"]
        assert {args["videoTitleLanguage"] for args in trending_calls} == {"pt", "en"}
        assert all(args["videoFormat"] == "long" for args in trending_calls)
        similar_call = next(args for name, args in client.calls if name == "vidiq_similar_videos")
        assert similar_call["videoId"] == CANARY
        assert research["keyword_research"]["status"] == "AVAILABLE"

        calls_after_first_run = len(client.calls)
        await provider.run_research(["arma reforger", "ps5", "pve"], video_id=CANARY, region="BR")
        assert len(client.calls) == calls_after_first_run

    def test_schema_arguments_never_put_query_into_required_enum(self, tmp_path):
        tool = VidIQTool(
            name="vidiq_trending_videos",
            input_schema={
                "properties": {
                    "videoFormat": {"type": "string", "enum": ["long", "short"]},
                    "titleQuery": {"type": "string"},
                },
                "required": ["videoFormat"],
            },
        )
        provider = _provider(FakeMcpClient([tool], {}), tmp_path)
        with pytest.raises(ProviderCapabilityError, match="videoFormat"):
            provider._schema_arguments(tool.name, {"query": "arma reforger"})


# ---------------------------------------------------------------------------
# Analysis pipeline blockers + evidence identity
# ---------------------------------------------------------------------------


class TestAnalysisPipeline:
    async def test_credit_blocker_marks_run_blocked(self, tmp_path, monkeypatch):
        from src.application.use_cases.video.vidiq_analysis_pipeline import VidIQAnalysisPipeline

        client = FakeMcpClient(WATCH_TOOLS, {"vidiq_balance": _result(structured={"balance": 100})})

        async def noop_connect():
            return None

        async def noop_close():
            return None

        client.connect = noop_connect
        client.close = noop_close
        provider = _provider(client, tmp_path, allow=False)
        store = AnalysisRunStore(str(tmp_path))
        run = store.create(CANARY, "065258ad-627f-4c97-99b7-db6d98443f4d", "youtube")

        pipeline = VidIQAnalysisPipeline(client, provider, store)
        result = await pipeline.execute(run, private=True)
        assert result.status == "BLOCKED"
        assert result.blocker == "VIDIQ_CREDIT_APPROVAL_REQUIRED"

    async def test_auth_required_blocker(self, tmp_path):
        from src.application.use_cases.video.vidiq_analysis_pipeline import VidIQAnalysisPipeline
        from src.infrastructure.vidiq.oauth import VidIQAuthRequiredError

        client = FakeMcpClient(WATCH_TOOLS, {})

        async def failing_connect():
            raise VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED")

        client.connect = failing_connect
        provider = _provider(client, tmp_path)
        store = AnalysisRunStore(str(tmp_path))
        run = store.create(CANARY, "065258ad-627f-4c97-99b7-db6d98443f4d", "youtube")

        result = await VidIQAnalysisPipeline(client, provider, store).execute(run)
        assert result.status == "BLOCKED"
        assert result.blocker == "VIDIQ_AUTH_REQUIRED"

    async def test_completed_run_writes_evidence_for_correct_video(self, tmp_path):
        from src.application.use_cases.video.vidiq_analysis_pipeline import VidIQAnalysisPipeline

        client = FakeMcpClient(
            WATCH_TOOLS,
            {
                "vidiq_balance": _result(structured={"balance": 100}),
                "vidiq_video_watch": _result(
                    structured={
                        "summary": "elden ring malenia boss fight gameplay",
                        "topics": ["elden ring"],
                    }
                ),
            },
        )

        async def noop():
            return None

        client.connect = noop
        client.close = noop
        provider = _provider(client, tmp_path)
        store = AnalysisRunStore(str(tmp_path))
        run = store.create(CANARY, "065258ad-627f-4c97-99b7-db6d98443f4d", "youtube")

        result = await VidIQAnalysisPipeline(client, provider, store).execute(run)
        assert result.status == "COMPLETED"
        assert result.evidence_path is not None
        with open(result.evidence_path) as evidence_file:
            evidence = json.loads(evidence_file.read())
        assert evidence["youtube_video_id"] == CANARY
        assert evidence["internal_video_id"] == "065258ad-627f-4c97-99b7-db6d98443f4d"
        assert evidence["analysis_run_id"] == result.run_id
        for artifact in (
            "video-analysis.json",
            "video-analysis.md",
            "cuts.json",
            "seo.json",
            "thumbnail.json",
            "shorts-plan.json",
            "report.md",
        ):
            assert artifact in result.artifacts


# ---------------------------------------------------------------------------
# Composition root
# ---------------------------------------------------------------------------


class TestCompositionRoot:
    def test_youtube_source_uses_real_provider(self):
        from src.interfaces.cli.tasks import _build_video_understanding_provider

        provider = _build_video_understanding_provider("youtube")
        assert isinstance(provider, VidIQVideoUnderstandingProvider)
        assert type(provider.client).__name__ == "VidIQMcpClient"
        assert "mock" not in type(provider).__name__.lower()

    def test_local_file_source_uses_local_analyzer(self):
        from src.interfaces.cli.tasks import _build_video_understanding_provider

        assert _build_video_understanding_provider("local_file") is None

    def test_production_composition_never_uses_mock(self):
        import inspect

        from src.interfaces.cli import tasks, vidiq_commands

        for module in (tasks, vidiq_commands):
            source = inspect.getsource(module)
            assert "MockVideoUnderstandingProvider" not in source


# ---------------------------------------------------------------------------
# Process command guardrails
# ---------------------------------------------------------------------------


class TestProcessCommand:
    def test_process_blocked_stops_before_remote_write(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from src.interfaces.cli import vidiq_commands

        monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
        store = AnalysisRunStore(str(tmp_path))
        run = store.create(CANARY, "065258ad-627f-4c97-99b7-db6d98443f4d", "youtube")
        store.mark_blocked(run, "VIDIQ_CREDIT_APPROVAL_REQUIRED")

        async def fake_resolve(video_id):
            return {
                "youtube_video_id": CANARY,
                "internal_video_id": "065258ad-627f-4c97-99b7-db6d98443f4d",
                "source": "youtube",
                "private": True,
                "title": "canary",
            }

        monkeypatch.setattr(vidiq_commands, "_resolve_video", fake_resolve)
        monkeypatch.setenv("VIDIQ_ANALYSIS_MAX_AGE_HOURS", "999999")

        # A fresh BLOCKED run is not COMPLETED -> process would re-queue; make
        # queueing fail loudly so we verify it never reaches remote writes.
        def no_queue(video_id):
            return None

        monkeypatch.setattr(vidiq_commands, "_queue_analysis", no_queue)

        result = CliRunner().invoke(vidiq_commands.process, [CANARY])
        assert "REMOTE_WRITE" not in result.output or "NOT_EXECUTED" in result.output
        assert "publish" not in result.output.lower()

    def test_process_completed_run_requires_video_watch(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from src.interfaces.cli import vidiq_commands

        monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
        store = AnalysisRunStore(str(tmp_path))
        run = store.create(CANARY, "065258ad-627f-4c97-99b7-db6d98443f4d", "youtube")
        run.sections["VIDEO_WATCH"] = "CREDIT_APPROVAL_REQUIRED"
        run.evidence_path = str(tmp_path / "evidence.json")
        store.mark_completed(run)

        async def fake_resolve(video_id):
            return {
                "youtube_video_id": CANARY,
                "internal_video_id": "065258ad-627f-4c97-99b7-db6d98443f4d",
                "source": "youtube",
                "private": True,
                "title": "canary",
            }

        monkeypatch.setattr(vidiq_commands, "_resolve_video", fake_resolve)

        result = CliRunner().invoke(vidiq_commands.process, [CANARY])
        assert result.exit_code == 0
        assert "READY_FOR_REVIEW" not in result.output
        assert "NOT_EXECUTED" in result.output


class TestResolveVideo:
    async def test_queue_carries_paid_retry_authorization_to_worker(self, tmp_path, monkeypatch):
        from unittest.mock import MagicMock

        from src.interfaces.cli import tasks, vidiq_commands

        monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
        monkeypatch.setenv("VIDIQ_CREDITS", "1")
        monkeypatch.setenv("VIDIQ_RETRY_PAID_JOB", "1")

        async def fake_resolve(video_id):
            assert video_id == CANARY
            return {
                "youtube_video_id": CANARY,
                "internal_video_id": "065258ad-627f-4c97-99b7-db6d98443f4d",
                "source": "youtube_private",
                "private": True,
                "title": "private canary",
            }

        send = MagicMock(return_value=SimpleNamespace(message_id="message-1"))
        monkeypatch.setattr(vidiq_commands, "_resolve_video", fake_resolve)
        monkeypatch.setattr(tasks.vidiq_analysis_task, "send", send)

        queued = await vidiq_commands._queue_analysis_async(CANARY)

        assert queued is not None
        args = send.call_args.args
        assert args[4] is True  # allow_credits
        assert args[5] is True  # private
        assert args[6] is True  # allow_paid_job_retry

    async def test_resolve_video_fetches_live_privacy_when_not_persisted(self, monkeypatch):
        from types import SimpleNamespace

        from src.infrastructure.persistence import database as database_module
        from src.infrastructure.persistence.repositories import video_repository_impl as repo_module
        from src.interfaces.cli import vidiq_commands

        video = SimpleNamespace(
            source="youtube",
            youtube_video_id=CANARY,
            id=SimpleNamespace(value="065258ad-627f-4c97-99b7-db6d98443f4d"),
            title=SimpleNamespace(value="private canary"),
        )

        class FakeRepo:
            def __init__(self, session):
                self.session = session

            async def find_by_id(self, value):
                return None

            async def find_by_youtube_id(self, value):
                assert value == CANARY
                return video

        class FakeContext:
            async def __aenter__(self):
                return object()

            async def __aexit__(self, exc_type, exc, tb):
                return False

        async def fake_fetch_video_details(video_id):
            assert video_id == CANARY
            return {"privacy_status": "private"}

        monkeypatch.setattr(database_module, "get_db_context", lambda: FakeContext())
        monkeypatch.setattr(repo_module, "VideoRepositoryImpl", FakeRepo)
        monkeypatch.setattr(
            "src.application.services.optimization_flow.fetch_video_details",
            fake_fetch_video_details,
        )

        resolved = await vidiq_commands._resolve_video(CANARY)
        assert resolved["source"] == "youtube_private"
        assert resolved["private"] is True
        assert resolved["youtube_video_id"] == CANARY


@pytest.mark.unit
class TestUnknownCostNeverBypassesCap:
    """Custo nao divulgado pelo servidor nao pode driblar max_credits_per_video.

    Regressao: authorize() retornava cedo quando cost=None, e record() somava
    zero. O resultado era que uma sequencia de chamadas de custo desconhecido
    gastava sem limite, porque `spent` nunca saia de zero.
    """

    def _guard(self, **policy_kwargs):
        policy = CreditPolicy(
            allow_credit_usage=True,
            max_credits_per_video=5.0,
            assumed_unknown_cost=2.0,
            **policy_kwargs,
        )
        guard = CreditBudgetGuard(policy=policy)
        guard.initialize_run(balance=100.0)
        return guard

    def test_unknown_cost_accumulates_and_eventually_blocks(self):
        guard = self._guard()
        for _ in range(2):
            guard.authorize("vidiq_video_watch", None)
            guard.record("vidiq_video_watch", None)
        assert guard.spent == pytest.approx(4.0)
        with pytest.raises(InsufficientCreditsError):
            guard.authorize("vidiq_video_watch", None)

    def test_assumed_unknown_cost_is_never_zero(self):
        assert CreditPolicy().assumed_unknown_cost > 0.0

    def test_refund_releases_the_assumed_amount(self):
        guard = self._guard()
        guard.authorize("vidiq_video_watch", None)
        guard.record("vidiq_video_watch", None)
        assert guard.spent == pytest.approx(2.0)
        guard.refund("vidiq_video_watch", None)
        assert guard.spent == pytest.approx(0.0)

    def test_known_cost_path_is_unaffected(self):
        guard = self._guard()
        guard.authorize("vidiq_keywords", 1.5)
        guard.record("vidiq_keywords", 1.5)
        assert guard.spent == pytest.approx(1.5)
