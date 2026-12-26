"""Hermetic spec 030 tests. Never use credentials, external media or network."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.application.services.learning.shorts_edit_review import (
    cohort_review,
    inspect_ids,
    metrics_from,
    window,
)

TODAY = date(2026, 12, 11)
METRICS = {"views": 100, "engagedViews": 40, "averageViewDuration": 10, "averageViewPercentage": 50}


def evidence(video_id, **updates):
    return {
        "video_id": video_id,
        "published_at": "2026-12-02T03:00:00Z",
        "start": "2026-12-01",
        "end": "2026-12-08",
        "own_public_short": True,
        "coverage_complete": True,
        "public_history_verified": True,
        "edit_history_verified": True,
        "unchanged_window": True,
        "rest_28d_verified": True,
        "hold": False,
        "active_experiment": False,
        "metrics": METRICS,
        **updates,
    }


def test_pacific_window_d0_partial_and_d7_inclusive():
    assert window("2026-12-02T03:00:00Z") == (date(2026, 12, 1), date(2026, 12, 8))


def test_cohort_requires_three_other_distinct_eligible_peers_and_excludes_target():
    target = evidence("target", metrics={**METRICS, "views": 9999})
    peers = [
        target,
        evidence("a"),
        evidence("a"),
        evidence("b"),
        evidence("c", metrics={**METRICS, "views": 0}),
    ]
    assert cohort_review(target, peers[:-1], TODAY)["status"] == "BLOCKED"
    result = cohort_review(target, peers, TODAY)
    assert result["status"] == "REVISAR"
    assert result["peer_ids"] == ["a", "b", "c"]
    assert result["median"] == METRICS
    assert result["target_metrics"]["views"] == 9999


@pytest.mark.parametrize(
    "updates",
    [
        {"coverage_complete": None},
        {"public_history_verified": None},
        {"edit_history_verified": False},
        {"rest_28d_verified": False},
        {"hold": True},
        {"active_experiment": None},
        {"unchanged_window": False},
        {"metrics": {"views": 0}},
        {"start": "2026-12-02"},
    ],
)
def test_cohort_fails_closed_without_history_or_complete_metrics(updates):
    peers = [evidence(i) for i in ("a", "b", "c")]
    assert cohort_review(evidence("target", **updates), peers, TODAY)["status"] == "BLOCKED"
    assert cohort_review(evidence("target"), peers, date(2026, 12, 10))["status"] == "BLOCKED"


@pytest.mark.asyncio
async def test_explicit_ids_own_public_identity_official_filter_but_still_blocked():
    own, other = "short000001", "short000002"
    youtube = SimpleNamespace(
        get_authenticated_channel=AsyncMock(return_value=SimpleNamespace(youtube_channel_id="own")),
        get_video_details=AsyncMock(
            side_effect=[
                {
                    "video_id": own,
                    "channel_id": "own",
                    "privacy_status": "public",
                    "published_at": "2026-12-02T03:00:00Z",
                    "duration_seconds": 9999,
                },
                {
                    "video_id": other,
                    "channel_id": "other",
                    "privacy_status": "public",
                    "published_at": "2026-12-02T03:00:00Z",
                    "duration_seconds": 10,
                },
            ]
        ),
    )
    analytics = SimpleNamespace(
        get_short_social_metrics=AsyncMock(
            return_value={"video": own, "views": 0, "engagedViews": 0}
        )
    )
    result = await inspect_ids(
        youtube, analytics, channel_id="own", video_ids=[own, other], today=TODAY
    )
    analytics.get_short_social_metrics.assert_awaited_once_with(
        own, date(2026, 12, 1), date(2026, 12, 8)
    )
    assert result["status"] == "BLOCKED"
    assert result["items"][0]["classification"] == "shorts"
    assert result["items"][0]["metrics"]["views"] == 0
    assert result["items"][0]["metrics"]["averageViewDuration"] is None
    assert result["items"][1]["classification"] == "UNKNOWN"


@pytest.mark.asyncio
async def test_wrong_authenticated_account_stops_before_video_queries():
    youtube = SimpleNamespace(
        get_authenticated_channel=AsyncMock(
            return_value=SimpleNamespace(youtube_channel_id="wrong")
        ),
        get_video_details=AsyncMock(),
    )
    analytics = SimpleNamespace(get_short_social_metrics=AsyncMock())
    result = await inspect_ids(
        youtube, analytics, channel_id="own", video_ids=["short000001"], today=TODAY
    )
    assert result["status"] == "BLOCKED"
    youtube.get_video_details.assert_not_awaited()
    analytics.get_short_social_metrics.assert_not_awaited()


def test_cli_invalid_ids_are_rejected_without_client_import_or_credentials():
    from click.testing import CliRunner

    from src.interfaces.cli.shorts_edit_review_commands import shorts_edit_review

    result = CliRunner().invoke(shorts_edit_review, ["wrong"])
    assert result.exit_code == 1
    assert "IDs válidos" in result.output


def test_cli_valid_ids_use_only_the_read_only_diagnostic(monkeypatch, tmp_path):
    import json

    from click.testing import CliRunner

    from src.application.services import channel_profile
    from src.application.services.learning import age_metrics
    from src.infrastructure.youtube import youtube_analytics_client
    from src.interfaces.cli import live_commands
    from src.interfaces.cli.shorts_edit_review_commands import shorts_edit_review

    video_id = "short000001"
    youtube = SimpleNamespace(
        credentials="fake-test-credential",
        get_authenticated_channel=AsyncMock(return_value=SimpleNamespace(youtube_channel_id="own")),
        get_video_details=AsyncMock(
            return_value={
                "video_id": video_id,
                "channel_id": "own",
                "privacy_status": "public",
                "published_at": "2020-12-02T03:00:00Z",
            }
        ),
    )
    analytics = SimpleNamespace(
        get_short_social_metrics=AsyncMock(return_value={"video": video_id, **METRICS})
    )
    forbidden = AsyncMock(side_effect=AssertionError("age ledger collection is a separate order"))
    monkeypatch.setattr(age_metrics, "measure_channel", forbidden)
    monkeypatch.setattr(
        live_commands, "_build_youtube_client_async", AsyncMock(return_value=youtube)
    )
    monkeypatch.setattr(channel_profile, "expected_channel_id", lambda: "own")
    monkeypatch.setattr(youtube_analytics_client, "YouTubeAnalyticsClient", lambda _: analytics)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))

    result = CliRunner().invoke(shorts_edit_review, [video_id])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["mode"] == "explicit_ids_read_only"
    assert data["status"] == "BLOCKED"
    assert data["items"][0]["metrics"] == METRICS
    analytics.get_short_social_metrics.assert_awaited_once_with(
        video_id,
        date(2020, 12, 1),
        date(2020, 12, 8),
    )
    forbidden.assert_not_called()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("invalid", [None, False, "10", -1, float("inf"), float("nan"), 10**400])
def test_metrics_reject_invalid_values_without_losing_numeric_zero(invalid):
    assert metrics_from({"views": invalid, "engagedViews": 0}) == {
        "views": None,
        "engagedViews": 0,
        "averageViewDuration": None,
        "averageViewPercentage": None,
    }
