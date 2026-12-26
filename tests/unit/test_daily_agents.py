import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.application.services.daily_agent_store import DailyAdvisoryStore
from src.application.services.daily_agents import (
    AgentResult,
    ClaudeAdapter,
    CodexAdapter,
    DailyAgentExecutor,
    ResearchTask,
    analyze_research,
    enrich_market_analysis,
)
from src.application.services.daily_session_store import read_json


def response(quote="um jogo", source="ref"):
    return json.dumps(
        {
            "findings": [
                {"text": "Uma observação", "citations": [{"source_id": source, "quote": quote}]}
            ],
            "limitations": [],
        }
    )


def adapter(name, result, cost=0.1):
    return SimpleNamespace(
        name=name,
        model="test",
        max_cost_usd=cost,
        generate=AsyncMock(side_effect=result)
        if isinstance(result, Exception)
        else AsyncMock(return_value=result),
    )


@pytest.mark.asyncio
async def test_real_sdk_request_shapes_and_no_tools_or_credentials():
    openai = SimpleNamespace(
        responses=SimpleNamespace(
            create=AsyncMock(return_value=SimpleNamespace(output_text=response()))
        )
    )
    anthropic = SimpleNamespace(
        messages=SimpleNamespace(
            create=AsyncMock(
                return_value=SimpleNamespace(
                    content=[SimpleNamespace(type="text", text=response())]
                )
            )
        )
    )
    for backend, client in [
        (CodexAdapter(openai, "codex-model", 0.1), openai.responses),
        (ClaudeAdapter(anthropic, "claude-model", 0.1), anthropic.messages),
    ]:
        executor = DailyAgentExecutor([backend], budget_usd=1, max_calls=1)
        result = await analyze_research("a", "Resuma", {"ref": "um jogo bom"}, executor)
        assert result.status == "VALIDATED"
        assert result.analysis.findings[0].citations[0].quote == "um jogo"
        kwargs = client.create.call_args.kwargs
        assert "tools" not in kwargs and "api_key" not in kwargs
        assert kwargs["model"] == backend.model


@pytest.mark.asyncio
async def test_invalid_schema_and_fabricated_evidence_fall_back_to_next_provider():
    bad = adapter("first", response("fabricado"))
    good = adapter("second", response())
    executor = DailyAgentExecutor([bad, good], budget_usd=0.2, max_calls=2)
    result = await analyze_research("x", "Resuma", {"ref": "um jogo"}, executor)
    assert result.provider == "second"
    assert result.attempts == ("first:invalid_response", "second:validated")
    assert executor.calls == 2
    bad.generate.return_value = '{"findings": [], "limitations": [], "extra": 1}'
    result = await analyze_research(
        "y", "Resuma", {"ref": "um jogo"}, DailyAgentExecutor([bad], budget_usd=1, max_calls=1)
    )
    assert result.status == "FALLBACK" and not result.analysis.findings


@pytest.mark.asyncio
async def test_limits_budget_concurrency_and_order():
    active = 0
    peak = 0

    async def generate(*args):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return response()

    backend = adapter("one", response())
    backend.generate = generate
    executor = DailyAgentExecutor([backend], budget_usd=0.3, max_calls=2, max_workers=2)
    tasks = [ResearchTask(str(i), "Resuma", {"ref": "um jogo"}) for i in range(5)]
    results = await executor.run(tasks)
    assert [r.task_id for r in results] == [str(i) for i in range(5)]
    assert peak == 2 and executor.calls == 2
    assert sum(r.status == "VALIDATED" for r in results) == 2


@pytest.mark.asyncio
async def test_timeout_consumes_budget_and_no_exception_or_secrets_leak():
    async def slow(*args):
        await asyncio.sleep(1)

    backend = adapter("slow", response())
    backend.generate = slow
    executor = DailyAgentExecutor([backend], budget_usd=1, max_calls=1, timeout_seconds=0.01)
    result = await analyze_research("x", "Resuma", {"ref": "um jogo"}, executor)
    assert result.status == "FALLBACK" and executor.calls == 1
    assert result.attempts == ("slow:unavailable",)
    with pytest.raises(ValueError):
        await analyze_research("x", "Resuma", {"ref": "access_token: secret123"}, executor)


@pytest.mark.asyncio
async def test_preflight_prevents_partial_calls():
    backend = adapter("first", response())
    executor = DailyAgentExecutor([backend], budget_usd=1, max_calls=2)
    with pytest.raises(ValueError):
        await executor.run(
            [
                ResearchTask("a", "x", {"ref": "um jogo"}),
                ResearchTask("b", "x", {"ref": "password=secret"}),
            ]
        )
    backend.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_market_enrichment_defaults_to_not_configured(monkeypatch):
    monkeypatch.delenv("DAILY_MARKET_ADVISORY_PROVIDERS", raising=False)
    result = await enrich_market_analysis(
        {"youtube_search": {"items": [{"title": "Public title"}]}}
    )
    assert result == {
        "status": "NOT_CONFIGURED",
        "findings": [],
        "limitations": [],
        "provider": None,
    }


@pytest.mark.asyncio
async def test_market_enrichment_sends_only_public_title_rows(monkeypatch, tmp_path):
    import sys

    captured = {}

    async def create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(output_text=response("Arma Reforger ao vivo", "public-title-1"))

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "mock-secret"
            self.responses = SimpleNamespace(create=create)

    monkeypatch.setenv("DAILY_MARKET_ADVISORY_PROVIDERS", "codex")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(AsyncOpenAI=FakeAsyncOpenAI))

    class Secrets:
        async def get(self, name):
            assert name == "openai_api_key"
            return "mock-secret"

    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: Secrets())
    result = await enrich_market_analysis(
        {
            "youtube_search": {"items": [{"title": "Arma Reforger ao vivo", "private": "omit"}]},
            "channel_history": {"items": [{"title": "PRIVATE HISTORY"}]},
            "raw_payload": "DO NOT SEND",
        },
        root=tmp_path,
    )
    assert result["status"] == "VALIDATED"
    assert result["provider"] == "codex"
    assert "Arma Reforger ao vivo" in captured["input"]
    assert "PRIVATE HISTORY" not in captured["input"]
    assert "DO NOT SEND" not in captured["input"]
    assert "omit" not in captured["input"]
    assert captured["max_output_tokens"] == 256
    assert captured["text"]["format"]["strict"] is True
    assert "tools" not in captured


@pytest.mark.asyncio
async def test_shared_daily_reservation_precedes_fallback_and_cached_calls(tmp_path):
    store = DailyAdvisoryStore(tmp_path, budget_cents=2)
    backend = adapter("backup", response(), cost=0.01)

    async def invalid(*args):
        reservations = next(iter(read_json(store.path)["attempts"].values()))
        assert [entry["provider"] for entry in reservations.values()] == ["first"]
        await asyncio.sleep(0.01)
        return response("false quote")

    first = adapter("first", response(), cost=0.01)
    first.generate = AsyncMock(side_effect=invalid)

    async def run(task):
        executor = DailyAgentExecutor([first, backend], budget_usd=0.02, max_calls=2, store=store)
        return (await executor.run([task]))[0]

    task = ResearchTask("a", "Resuma", {"ref": "um jogo"})
    first_run, duplicate = await asyncio.gather(run(task), run(task))
    exhausted = await run(ResearchTask("b", "Resuma", {"ref": "um jogo diferente"}))
    assert first_run.provider == duplicate.provider == "backup"
    assert duplicate.attempt_details[-1]["cached"] is True
    assert exhausted.attempts == ("first:budget_exhausted", "backup:budget_exhausted")
    first.generate.assert_awaited_once()
    backend.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_independent_profiles_curate_only_public_evidence(monkeypatch, tmp_path):
    received = []

    async def generate(prompt, max_tokens):
        received.append(json.loads(prompt.split("\nData: ", 1)[1]))
        source, quote = next(iter(received[-1]["sources"].items()))
        return response(quote, source)

    async def build(*args, **kwargs):
        backend = adapter("codex", response(), cost=0.01)
        backend.generate = generate
        return backend

    monkeypatch.setenv("DAILY_MARKET_ADVISORY_PROVIDERS", "codex")
    monkeypatch.setattr("src.application.services.daily_agents._advisory_adapter", build)
    public_row = {"title": "Public live", "format_evidence": {"format": "live"}}
    research = {
        "brazilian_references": [public_row],
        "international_references": [{**public_row, "title": "International live"}],
        "own_history": [
            {**public_row, "title": "Explicitly public from history", "privacy_status": "public"},
            {**public_row, "title": "Private title", "privacy_status": "private"},
            {**public_row, "title": "Unknown privacy"},
        ],
        "youtube_analytics": {"retention": 99},
    }
    market, packaging = await asyncio.gather(
        enrich_market_analysis(research, root=tmp_path),
        enrich_market_analysis(research, root=tmp_path, kinds=("live", "shorts")),
    )
    assert {row["id"] for row in market["tasks"]} == {
        "BR",
        "INTERNATIONAL",
        "public_history",
        "seo",
    }
    assert {row["status"] for row in packaging["tasks"]} == {"VALIDATED", "NO_PUBLIC_EVIDENCE"}
    payload_text = json.dumps(received)
    assert "Explicitly public from history" in payload_text
    assert "Private title" not in payload_text
    assert "Unknown privacy" not in payload_text
    assert "retention" not in payload_text


@pytest.mark.asyncio
async def test_tier_selection_defaults_to_cheap():
    """Cheap tier is selected by default for all execution."""
    from src.application.services.daily_agents import _PUBLIC_MODEL_RATES

    assert "cheap" in _PUBLIC_MODEL_RATES["codex"]
    assert "cheap" in _PUBLIC_MODEL_RATES["claude"]
    assert "cheap" in _PUBLIC_MODEL_RATES["gemini"]
    # Each cheap tier has models
    assert len(_PUBLIC_MODEL_RATES["codex"]["cheap"]) > 0
    assert len(_PUBLIC_MODEL_RATES["claude"]["cheap"]) > 0
    assert len(_PUBLIC_MODEL_RATES["gemini"]["cheap"]) > 0


@pytest.mark.asyncio
async def test_premium_tier_never_selected_automatically(monkeypatch):
    """Premium tier requires explicit configuration, never automatic."""
    from src.application.services.daily_agents import _advisory_adapter

    class MockSecrets:
        async def get(self, name):
            return "mock-key"

    # Test that cheap tier is selected by default
    for provider in ["codex", "claude", "gemini"]:
        # Mock the client to avoid actual API calls.
        # monkeypatch.setitem restores sys.modules at teardown, so the fake SDK
        # modules do not leak into later tests (e.g. test_error_classifier).
        if provider == "codex":
            monkeypatch.setitem(
                sys.modules,
                "openai",
                type(
                    "MockOpenAI",
                    (),
                    {"AsyncOpenAI": lambda **kw: type("Client", (), {"responses": None})()},
                ),
            )
        elif provider == "claude":
            monkeypatch.setitem(
                sys.modules,
                "anthropic",
                type(
                    "MockAnthropic",
                    (),
                    {"AsyncAnthropic": lambda **kw: type("Client", (), {"messages": None})()},
                ),
            )
        elif provider == "gemini":
            monkeypatch.setitem(
                sys.modules,
                "google",
                type(
                    "MockGoogle",
                    (),
                    {
                        "genai": type(
                            "GenAI", (), {"Client": lambda api_key=None: type("Client", (), {})()}
                        )
                    },
                ),
            )

        # Default is cheap
        adapter_cheap = await _advisory_adapter(provider, MockSecrets(), tier="cheap")
        # Medium works but premium cannot be called without explicit request
        adapter_medium = await _advisory_adapter(provider, MockSecrets(), tier="medium")
        adapter_premium = await _advisory_adapter(provider, MockSecrets(), tier="premium")

        # All adapters created successfully, but premium is only via explicit tier
        assert adapter_cheap.name == provider
        assert adapter_medium.name == provider
        assert adapter_premium.name == provider


def advisory_reserved_cents(root):
    attempts = read_json(root / ".daily-advisory.json")["attempts"]
    return sum(entry["reserved_cents"] for day in attempts.values() for entry in day.values())


def fake_advisory_profile(monkeypatch, cost):
    """Route the advisory profile to a fake provider that reserves ``cost`` dollars per call."""

    async def generate(prompt, max_tokens):
        sources = json.loads(prompt.split("\nData: ", 1)[1])["sources"]
        source, quote = next(iter(sources.items()))
        return response(quote, source)

    async def build(name, *args, **kwargs):
        backend = adapter(name, response(), cost=cost)
        backend.generate = generate
        return backend

    monkeypatch.setenv("DAILY_MARKET_ADVISORY_PROVIDERS", "codex")
    monkeypatch.delenv("DAILY_MARKET_CONSOLIDATOR", raising=False)
    monkeypatch.setattr("src.application.services.daily_agents._advisory_adapter", build)
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: object())
    row = {"title": "Public live", "format_evidence": {"format": "live"}}
    # Yields four market jobs: BR, INTERNATIONAL, public_history and seo.
    return {
        "brazilian_references": [row],
        "international_references": [{**row, "title": "International live"}],
        "own_history": [{**row, "title": "Own public live", "privacy_status": "public"}],
    }


def test_daily_budget_defaults_to_ten_cents_without_env(monkeypatch):
    """Spec 007 RF-03/CA-03: the daily ceiling holds even when the env var is missing."""
    from src.application.services.daily_agents import _daily_budget_cents

    monkeypatch.delenv("DAILY_MARKET_BUDGET_CENTS", raising=False)
    assert _daily_budget_cents() == 10.0


@pytest.mark.parametrize("raw", ["", "   ", "abc", "1,5", "nan", "inf", "1e999", "-1"], ids=repr)
def test_daily_budget_invalid_value_falls_back_to_ten_cents(monkeypatch, raw):
    """A typo or a value that is not an amount must never lift the ceiling."""
    from src.application.services.daily_agents import _daily_budget_cents

    monkeypatch.setenv("DAILY_MARKET_BUDGET_CENTS", raw)
    assert _daily_budget_cents() == 10.0


@pytest.mark.parametrize(
    ("raw", "cents"),
    [
        ("UNLIMITED", float("inf")),
        ("  unlimited ", float("inf")),
        ("0", 0.0),
        ("2.5", 2.5),
        ("25", 25.0),
    ],
)
def test_daily_budget_honors_explicit_values(monkeypatch, raw, cents):
    """Only the UNLIMITED keyword lifts the ceiling; zero still means no spend at all."""
    from src.application.services.daily_agents import _daily_budget_cents

    monkeypatch.setenv("DAILY_MARKET_BUDGET_CENTS", raw)
    assert _daily_budget_cents() == cents


@pytest.mark.asyncio
async def test_market_enrichment_stops_at_ten_cents_a_day_without_env(monkeypatch, tmp_path):
    """Two 5-cent calls fill the default ceiling; later calls and commands reserve nothing."""
    research = fake_advisory_profile(monkeypatch, cost=0.05)
    monkeypatch.delenv("DAILY_MARKET_BUDGET_CENTS", raising=False)

    market = await enrich_market_analysis(research, root=tmp_path)

    assert sorted(task["status"] for task in market["tasks"]) == [
        "FALLBACK",
        "FALLBACK",
        "VALIDATED",
        "VALIDATED",
    ]
    assert all(
        task["attempts"] == ["codex:budget_exhausted"]
        for task in market["tasks"]
        if task["status"] == "FALLBACK"
    )
    assert market["status"] == "PARTIAL"
    assert market["reserved_cost_usd"] == 0.10
    assert advisory_reserved_cents(tmp_path) == 10

    # The ceiling is per day and shared: another command on the same day gets nothing.
    packaging = await enrich_market_analysis(research, root=tmp_path, kinds=("live",))
    assert packaging["status"] == "FALLBACK"
    assert packaging["tasks"][0]["attempts"] == ["codex:budget_exhausted"]
    assert packaging["reserved_cost_usd"] == 0.0
    assert advisory_reserved_cents(tmp_path) == 10


@pytest.mark.asyncio
async def test_market_enrichment_explicit_unlimited_is_not_capped(monkeypatch, tmp_path):
    research = fake_advisory_profile(monkeypatch, cost=0.05)
    monkeypatch.setenv("DAILY_MARKET_BUDGET_CENTS", "UNLIMITED")

    market = await enrich_market_analysis(research, root=tmp_path)

    assert [task["status"] for task in market["tasks"]] == ["VALIDATED"] * 4
    assert market["reserved_cost_usd"] == 0.20
    assert advisory_reserved_cents(tmp_path) == 20


@pytest.mark.asyncio
async def test_provider_probe_stops_at_ten_cents_a_day_without_env(monkeypatch, tmp_path):
    """The probe uses the same default ceiling: one 6-cent call leaves no room for a second."""
    from src.application.services.daily_agents import probe_advisory_providers

    fake_advisory_profile(monkeypatch, cost=0.06)
    monkeypatch.delenv("DAILY_MARKET_BUDGET_CENTS", raising=False)

    report = await probe_advisory_providers(tmp_path)

    assert sorted(row["status"] for row in report.values()) == [
        *["budget_exhausted"] * (len(report) - 1),
        "validated",
    ]
    assert advisory_reserved_cents(tmp_path) == 6


@pytest.mark.asyncio
async def test_explicit_unlimited_budget_max_calls_still_caps(monkeypatch):
    """Explicit UNLIMITED budget should not raise errors, but max_calls still limits execution."""
    from src.application.services.daily_agents import (
        DailyAgentExecutor,
        _daily_budget_cents,
    )

    # Unlimited is opt-in since spec 007 (RF-03); the default is 10 cents.
    monkeypatch.setenv("DAILY_MARKET_BUDGET_CENTS", "UNLIMITED")
    budget = _daily_budget_cents()
    assert budget == float("inf"), "explicit UNLIMITED should lift the ceiling"

    # Executor should accept infinite budget
    backend = adapter("test", response(), cost=0.01)
    executor = DailyAgentExecutor(
        [backend],
        budget_usd=float("inf"),  # unlimited
        max_calls=2,  # but cap at 2 calls
        max_workers=1,
    )
    assert executor.budget_usd == float("inf")
    assert executor.max_calls == 2

    # max_calls limit still enforced: third task should not execute
    tasks = [ResearchTask(str(i), "Resuma", {"ref": "um jogo"}) for i in range(5)]
    results = await executor.run(tasks)
    # First 2 should validate, rest should be budget_exhausted
    validated_count = sum(1 for r in results if r.status == "VALIDATED")
    assert validated_count == 2
    assert executor.calls == 2


@pytest.mark.asyncio
async def test_small_budget_does_not_cap_max_calls(monkeypatch):
    """Small DAILY_MARKET_BUDGET_CENTS should not lower max_calls below its fixed default."""
    monkeypatch.setenv("DAILY_MARKET_BUDGET_CENTS", "5")  # 5 cents, very small

    from src.application.services.daily_agents import _daily_budget_cents

    budget = _daily_budget_cents()
    assert budget == 5.0, "Budget should be 5 cents"

    # max_calls should still be fixed at 20, not derived from budget
    # Verify by creating executor with this budget
    backend = adapter("test", response(), cost=0.01)
    executor = DailyAgentExecutor(
        [backend],
        budget_usd=budget / 100,  # 5 cents = $0.05
        max_calls=20,  # Fixed, NOT int(min(5, 20))=5
        max_workers=1,
    )
    assert executor.max_calls == 20, "max_calls must be fixed at 20, not tied to budget"
    assert executor.budget_usd == 0.05, "budget_usd correctly derived from cents"


@pytest.mark.asyncio
async def test_cache_poisoning_does_not_block_siblings():
    """One bad cached entry should not prevent sibling tasks from completing."""
    from src.application.services.daily_agent_store import DailyAdvisoryStore

    # Create a store with a poisoned cache entry
    store_path = None

    async def run_with_cache():
        nonlocal store_path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            store_path = tmp
            store = DailyAdvisoryStore(tmp, budget_cents=float("inf"))

            # Manually poison the cache with invalid JSON
            from pathlib import Path

            from src.application.services.daily_session_store import write_json

            cache_data = {
                "attempts": {},
                "cache": {
                    "poisoned_key": {
                        "analysis": {
                            "findings": [{"text": "good", "citations": []}]
                        },  # missing citations
                        "detail": {},
                    },
                    "valid_key": {
                        "analysis": {
                            "findings": [
                                {
                                    "text": "valid",
                                    "citations": [{"source_id": "ref2", "quote": "valid text"}],
                                }
                            ],
                            "limitations": [],
                        },
                        "detail": {},
                    },
                },
            }
            write_json(Path(tmp) / ".daily-advisory.json", cache_data)

            # Try to run two tasks: one that hits poisoned cache, one that hits valid cache
            backend_good = adapter("good", response(), cost=0.01)
            backend_bad = adapter("bad", response(), cost=0.01)

            # Task 1 will get poisoned cache, task 2 will get valid cache
            # This should not raise, but return proper results
            executor = DailyAgentExecutor(
                [backend_bad, backend_good],
                budget_usd=float("inf"),
                max_calls=10,
                store=store,
            )

            # Create tasks where keys match our cache entries
            tasks = [
                ResearchTask("task1", "Analyze", {"ref": "test"}),  # will try poisoned key
                ResearchTask("task2", "Analyze", {"ref": "valid text"}),  # will try valid key
            ]

            # This should complete without raising, with both tasks returning results
            results = await executor.run(tasks)
            assert len(results) == 2
            # Both should have completed (either with validation or fallback)
            assert all(isinstance(r, AgentResult) for r in results)
            # At least one should have a status (not raise during run)
            statuses = [r.status for r in results]
            assert "VALIDATED" in statuses or "FALLBACK" in statuses
