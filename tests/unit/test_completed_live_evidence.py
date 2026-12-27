from datetime import UTC, datetime, timedelta

import pytest

from src.application.services.daily_research import _classify_reference_format
from src.application.services.learning.live_preparation import BERTO_CHANNEL, recent_live_comparison
from src.infrastructure.youtube.youtube_client import YouTubeClient


def _times():
    now = datetime.now(UTC)
    return ((now - timedelta(hours=4)).isoformat(), (now - timedelta(hours=2)).isoformat())


def test_official_video_mapper_preserves_completed_live_details():
    start, end = _times()
    row = YouTubeClient.map_video_metadata(
        {
            "id": "fixture0001",
            "snippet": {
                "title": "Arma Reforger",
                "channelId": BERTO_CHANNEL,
                "liveBroadcastContent": "none",
            },
            "contentDetails": {"duration": "PT2H"},
            "status": {"privacyStatus": "public"},
            "liveStreamingDetails": {"actualStartTime": start, "actualEndTime": end},
        }
    )
    assert row.channel_id == BERTO_CHANNEL
    assert row.live_actual_start == start
    assert row.live_actual_end == end


@pytest.mark.parametrize("marker", ["none", None, "completed"])
def test_actual_interval_classifies_completion_without_title(marker):
    start, end = _times()
    assert _classify_reference_format(
        {
            "title": "gameplay",
            "live_broadcast_content": marker,
            "live_actual_start": start,
            "live_actual_end": end,
        },
        {},
    ) == {"format": "live", "basis": "YOUTUBE_LIVE_STREAMING_DETAILS"}


@pytest.mark.parametrize("case", ["missing", "inverted", "future", "naive", "live", "upcoming"])
def test_invalid_interval_never_presents_completed_proof(case):
    start, end = _times()
    row = {
        "title": "Arma Reforger AO VIVO",
        "live_broadcast_content": "none",
        "live_actual_start": start,
        "live_actual_end": end,
    }
    if case == "missing":
        row["live_actual_end"] = None
    elif case == "inverted":
        row["live_actual_start"], row["live_actual_end"] = end, start
    elif case == "future":
        row["live_actual_end"] = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    elif case == "naive":
        row["live_actual_start"] = start.removesuffix("+00:00")
    else:
        row["live_broadcast_content"] = case
    assert _classify_reference_format(row, {})["basis"] != "YOUTUBE_LIVE_STREAMING_DETAILS"


def test_recent_comparison_revalidates_interval_owner_and_order(tmp_path):
    now = datetime.now(UTC)
    rows = []
    for i in range(1, 6):
        start = (now - timedelta(days=6 - i)).isoformat()
        end = (now - timedelta(days=6 - i, hours=-2)).isoformat()
        row = {
            "video_id": f"fixture{i:04d}",
            "channel_id": BERTO_CHANNEL,
            "title": "Arma Reforger gameplay",
            "published_at": (now - timedelta(days=i)).isoformat(),
            "privacy_status": "public",
            "live_actual_start": start,
            "live_actual_end": end,
            "live_broadcast_content": None,
            "format_evidence": {"format": "live", "basis": "YOUTUBE_LIVE_STREAMING_DETAILS"},
        }
        rows.append(row)
    for i, delta in enumerate(
        [
            {"channel_id": None},
            {"channel_id": "foreign"},
            {"privacy_status": "private"},
            {"live_actual_end": None},
            {"live_broadcast_content": "upcoming"},
        ],
        6,
    ):
        rows.append({**rows[-1], "video_id": f"fixture{i:04d}", **delta})
    research = {"channel_id": BERTO_CHANNEL, "complete": True, "own_history": rows}
    comparison = recent_live_comparison(research, evidence_root=tmp_path)
    assert comparison["status"] == "CURRENT_CHANNEL_HISTORY"
    assert [x["video_id"] for x in comparison["references"]] == [
        "fixture0005",
        "fixture0004",
        "fixture0003",
        "fixture0002",
    ]
    assert all(x["live_actual_start"] and x["live_actual_end"] for x in comparison["references"])
    comparison = recent_live_comparison(research, evidence_root=tmp_path, exclude_id="fixture0005")
    assert [x["video_id"] for x in comparison["references"]] == [
        "fixture0004",
        "fixture0003",
        "fixture0002",
        "fixture0001",
    ]


def test_local_package_preserves_completed_history_evidence(tmp_path):
    import json

    from src.application.services.daily_session_store import DailySessionStore
    from src.application.services.daily_workflow import DailyWorkflow
    from src.application.services.learning.live_preparation import research_scope

    now = datetime.now(UTC)
    rows = []
    for i in range(1, 5):
        start = (now - timedelta(hours=12 - i)).isoformat()
        end = (now - timedelta(hours=11 - i)).isoformat()
        item = {
            "id": f"fixture{i:04d}",
            "snippet": {
                "title": "Arma Reforger gameplay",
                "channelId": BERTO_CHANNEL,
                "publishedAt": start,
                "liveBroadcastContent": "none",
            },
            "contentDetails": {"duration": "PT1H"},
            "status": {"privacyStatus": "public"},
            "liveStreamingDetails": {"actualStartTime": start, "actualEndTime": end},
        }
        mapped = YouTubeClient.map_video_metadata(item)
        row = {
            "video_id": mapped.youtube_video_id,
            "channel_id": mapped.channel_id,
            "title": mapped.title,
            "privacy_status": mapped.privacy_status,
            "published_at": mapped.published_at,
            "live_actual_start": mapped.live_actual_start,
            "live_actual_end": mapped.live_actual_end,
            "live_broadcast_content": mapped.live_broadcast_content,
            "duration_seconds": mapped.duration_seconds,
        }
        row["format_evidence"] = _classify_reference_format(row, row)
        rows.append(row)
    store = DailySessionStore(tmp_path / "sessions", BERTO_CHANNEL)
    session = store.prepare_id("g11-package", game="Arma Reforger", platform="PS5")
    state = store.load(session)
    research = {
        "channel_id": BERTO_CHANNEL,
        "game": "Arma Reforger",
        "platform": "PS5",
        "complete": True,
        "checkpointable": True,
        "generated_at": now.isoformat(),
        "research_scope": research_scope(state["context"]),
        "counts": {"brazilian_references": 10, "international_references": 10, "own_history": 4},
        "own_history": rows,
    }
    workflow = DailyWorkflow(store, None, lambda _: None)
    package = workflow._live_package(state, research)
    assert package.is_relative_to(tmp_path)
    data = json.loads(package.read_text())
    comparison = data["metadata"]["live_title_comparison"]
    assert comparison["status"] == "CURRENT_CHANNEL_HISTORY"
    assert [r["video_id"] for r in comparison["references"]] == [
        "fixture0004",
        "fixture0003",
        "fixture0002",
        "fixture0001",
    ]
    assert all(
        r["channel_id"] == BERTO_CHANNEL and r["live_actual_end"]
        for r in data["research"]["own_history"]
    )
    assert data["report"]["thumbnail_verified"] is False


def _historical_inventory(tmp_path, video_id="fixture0001"):
    (tmp_path / "inventario30d.csv").write_text(
        "id,titulo,publicado_utc,privacidade,tipo_analytics\n"
        f"{video_id},Arma Reforger live,2026-12-24T12:00:00Z,public,live_data_api\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "contradiction",
    [
        {"channel_id": "foreign"},
        {"privacy_status": "private"},
        {"privacy_status": "unknown"},
        {"privacy_status": {"invalid": True}},
        {"live_broadcast_content": "live"},
        {"live_broadcast_content": "upcoming"},
        {"live_broadcast_content": "unknown"},
        {"live_broadcast_content": 42},
        {"live_actual_start": "malformed", "live_actual_end": "malformed"},
        {"live_actual_start": "2026-12-24T15:00:00Z", "live_actual_end": "2026-12-24T14:00:00Z"},
        {"live_actual_start": "2026-12-24T12:00:00Z", "live_actual_end": "9999-01-01T00:00:00Z"},
        {"live_actual_start": "2026-12-24T12:00:00Z"},
        {"format_evidence": {"basis": "YOUTUBE_LIVE_STREAMING_DETAILS", "format": "live"}},
    ],
)
def test_current_contradiction_cannot_reenter_from_dated_inventory(tmp_path, contradiction):
    _historical_inventory(tmp_path)
    row = {"video_id": "fixture0001", "channel_id": BERTO_CHANNEL, **contradiction}
    result = recent_live_comparison(
        {"channel_id": BERTO_CHANNEL, "complete": True, "own_history": [row]},
        evidence_root=tmp_path,
    )
    assert result["status"] == "HISTORICAL_OR_INCOMPLETE"
    assert result["references"] == []


@pytest.mark.parametrize(
    "legacy",
    [
        {},
        {
            "live_actual_start": None,
            "live_actual_end": None,
            "live_broadcast_content": None,
            "privacy_status": None,
        },
        {"live_broadcast_content": "none", "privacy_status": "public"},
    ],
)
def test_legacy_missing_actual_evidence_keeps_dated_fallback(tmp_path, legacy):
    _historical_inventory(tmp_path)
    result = recent_live_comparison(
        {
            "channel_id": BERTO_CHANNEL,
            "complete": True,
            "own_history": [
                {"video_id": "fixture0001", **legacy},
            ],
        },
        evidence_root=tmp_path,
    )
    assert result["status"] == "HISTORICAL_OR_INCOMPLETE"
    assert [r["video_id"] for r in result["references"]] == ["fixture0001"]
    assert result["references"][0]["source"] == "HISTORICAL_INVENTORY_2026-12-25"


def test_foreign_enriched_detail_rejection_survives_compact_summary(tmp_path):
    from src.application.services.daily_research import (
        owner_history_rejection,
        summarize_daily_research,
    )

    _historical_inventory(tmp_path)
    item = {
        "id": "fixture0001",
        "snippet": {"title": "Arma Reforger", "channelId": "foreign"},
        "status": {"privacyStatus": "public"},
    }
    mapped = YouTubeClient.map_video_metadata(item)
    rejection = owner_history_rejection(
        mapped.youtube_video_id, mapped.channel_id, BERTO_CHANNEL, datetime.now(UTC).isoformat()
    )
    assert rejection is not None
    assert rejection["reason"] == "VIDEOS_LIST_CHANNEL_MISMATCH"
    data = {
        "channel_id": BERTO_CHANNEL,
        "complete": False,
        "own_history": [],
        "own_history_rejections": [rejection],
    }
    compact = summarize_daily_research(data)
    assert compact["own_history_rejections"] == [rejection]
    assert recent_live_comparison(compact, evidence_root=tmp_path)["references"] == []
