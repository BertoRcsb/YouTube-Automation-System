from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.application.use_cases.youtube_max_optimizer import (
    EvidenceValidationError,
    YouTubeMaxOptimizer,
)


def _write_run(
    run_dir: Path, run_id: str, status: str, evidence_path: str | None, updated_at: str
) -> None:
    payload = {
        "youtube_video_id": run_dir.name,
        "internal_video_id": "internal-id",
        "source": "youtube",
        "run_id": run_id,
        "status": status,
        "blocker": None,
        "error": None,
        "sections": {},
        "evidence_path": evidence_path,
        "artifacts": {},
        "credits_used": 0.0,
        "created_at": updated_at,
        "updated_at": updated_at,
    }
    (run_dir / f"{run_id}.json").write_text(json.dumps(payload, indent=2))


def _sample_evidence(video_id: str) -> dict[str, object]:
    return {
        "video_id": video_id,
        "channel_id": "channel",
        "channel_title": "Channel",
        "title": "Sample Video",
        "original_duration_seconds": 120,
        "frame_precision": "FRAME_PRECISION_UNAVAILABLE",
        "narrative": ["setup", "fight"],
        "timeline": [
            {
                "start": 0,
                "end": 30,
                "event": "slow setup",
                "action": 5,
                "tension": 10,
                "information": 20,
                "visual": 20,
                "retention_risk": "HIGH",
                "decision": "CUT",
                "source": "VIDEO_WATCH",
            },
            {
                "start": 30,
                "end": 90,
                "event": "combat",
                "action": 90,
                "tension": 85,
                "information": 30,
                "visual": 80,
                "retention_risk": "LOW",
                "decision": "KEEP",
                "source": "VIDEO_WATCH",
            },
        ],
        "hook_candidates": [
            {"start": 30, "end": 45, "label": "combat preview", "source": "VIDEO_WATCH"}
        ],
        "keywords": [
            {
                "keyword": "sample keyword",
                "volume": 1,
                "competition": 1,
                "overall": 1,
                "estimated_monthly_search": 1,
                "country_volume": 1,
                "source": "VIDIQ_KEYWORD",
            }
        ],
        "trending": [],
        "outliers": [],
        "similar_patterns": ["strong threat"],
        "analytics": {
            "retention": "RETENTION_DATA_UNAVAILABLE",
            "traffic_sources": [],
        },
    }


def _pipeline_evidence(video_id: str, analysis_text: str) -> dict[str, object]:
    return {
        "youtube_video_id": video_id,
        "privacy": "public",
        "video_watch": {
            "data": {
                "result": {
                    "videoId": video_id,
                    "analysisText": analysis_text,
                }
            }
        },
        "research": {},
        "credits_used": 30.0,
    }


def test_build_report_loads_evidence_from_storage(tmp_path):
    video_id = "abc123xyz45"
    run_dir = tmp_path / "storage" / "analysis_runs" / video_id
    run_dir.mkdir(parents=True)

    completed_evidence_path = run_dir / "evidence.json"
    completed_payload = {
        "youtube_video_id": video_id,
        "internal_video_id": "internal-id",
        "analysis_run_id": "run-completed",
        "generated_at": "2026-08-20T00:00:00+00:00",
        "evidence": _sample_evidence(video_id),
    }
    completed_evidence_path.write_text(json.dumps(completed_payload, indent=2))
    _write_run(
        run_dir,
        "run-completed",
        "COMPLETED",
        str(completed_evidence_path),
        "2026-08-20T00:00:00+00:00",
    )
    _write_run(
        run_dir,
        "run-blocked",
        "BLOCKED",
        None,
        "2026-08-20T01:00:00+00:00",
    )
    (run_dir / "latest.json").write_text(json.dumps({"run_id": "run-blocked"}))

    report = YouTubeMaxOptimizer(project_root=tmp_path).build_report(
        video_id, {"duration_seconds": 120}
    )

    assert "STATUS:\nREADY_FOR_REVIEW" in report
    assert "Sample Video" in report
    changesets = list((tmp_path / "storage" / "changesets").glob("*.json"))
    assert len(changesets) == 1
    changeset = json.loads(changesets[0].read_text())
    assert changeset["video_id"] == video_id
    assert changeset["state"] == "READY_FOR_REVIEW"


def test_build_report_uses_regression_fixture_when_no_storage_evidence(tmp_path):
    fixture_dir = tmp_path / ".skills" / "youtube-max-optimizer" / "references"
    fixture_dir.mkdir(parents=True)
    fixture_path = fixture_dir / "wJGPcNkPT-4-regression.json"
    fixture_path.write_text(
        (
            Path.cwd()
            / ".skills"
            / "youtube-max-optimizer"
            / "references"
            / "wJGPcNkPT-4-regression.json"
        ).read_text()
    )

    report = YouTubeMaxOptimizer(project_root=tmp_path).build_report("wJGPcNkPT-4")

    assert "STATUS:\nREADY_FOR_REVIEW" in report
    assert "GAMEPLAY ARMA REFORGER PS5" in report


def test_build_report_missing_evidence_for_unknown_video(tmp_path):
    optimizer = YouTubeMaxOptimizer(project_root=tmp_path)

    try:
        optimizer.build_report("xxAG9z7q1Es")
    except FileNotFoundError as exc:
        assert "make process VIDEO_ID=xxAG9z7q1Es" in str(exc)
    else:
        raise AssertionError("expected FileNotFoundError")


def test_build_report_normalizes_pipeline_evidence(tmp_path):
    video_id = "arma123"
    run_dir = tmp_path / "storage" / "analysis_runs" / video_id
    run_dir.mkdir(parents=True)

    evidence_path = run_dir / "evidence.json"
    payload = {
        "youtube_video_id": video_id,
        "internal_video_id": "internal-id",
        "analysis_run_id": "run-completed",
        "generated_at": "2026-08-25T00:00:00+00:00",
        "evidence": _pipeline_evidence(
            video_id,
            "\n".join(
                [
                    "### Scene 1: Arma Reforger firefight",
                    "**(00:00-00:15):** Arma Reforger infantry enters the base under fire.",
                    "### Scene 2: Defensive push",
                    "**(00:15-00:40):** Reforger squad holds the hill and returns fire.",
                    "---",
                    "### Summary",
                    "- **Core Thesis:** Arma Reforger base assault with sustained combat.",
                ]
            ),
        ),
    }
    evidence_path.write_text(json.dumps(payload, indent=2))
    _write_run(
        run_dir,
        "run-completed",
        "COMPLETED",
        str(evidence_path),
        "2026-08-25T00:00:00+00:00",
    )

    report = YouTubeMaxOptimizer(project_root=tmp_path).build_report(
        video_id,
        {
            "video_id": video_id,
            "title": "Arma Reforger PS5 Base Assault",
            "duration_seconds": 40,
            "published_at": "2026-08-25T00:00:00Z",
            "privacy_status": "public",
        },
    )

    assert "READY_FOR_REVIEW" in report
    assert "Arma Reforger PS5 Base Assault" in report


def test_build_report_blocks_video_watch_mismatch(tmp_path):
    video_id = "yqVPIMBfykI"
    run_dir = tmp_path / "storage" / "analysis_runs" / video_id
    run_dir.mkdir(parents=True)

    evidence_path = run_dir / "evidence.json"
    payload = {
        "youtube_video_id": video_id,
        "internal_video_id": "internal-id",
        "analysis_run_id": "run-completed",
        "generated_at": "2026-08-25T00:00:00+00:00",
        "evidence": _pipeline_evidence(
            video_id,
            "\n".join(
                [
                    "### Scene 1: Introduction to Quick Meal Options",
                    "**(00:00-00:05):** The host opens by talking about pizza and sandwiches.",
                    "### Scene 2: The Fast-Food Pitfall",
                    "**(00:05-00:10):** The host explains why takeout is not always fast.",
                    "### Scene 3: The 3-Step Solution for Quick Cooking",
                    "**(00:10-00:23):** The host builds a meal with protein, vegetable, and carb.",
                    "### Scene 4: Conclusion & Actionable Tip",
                    "**(00:23-00:28):** Pantry advice for quick cooking.",
                ]
            ),
        ),
    }
    evidence_path.write_text(json.dumps(payload, indent=2))
    _write_run(
        run_dir,
        "run-completed",
        "COMPLETED",
        str(evidence_path),
        "2026-08-25T00:00:00+00:00",
    )

    optimizer = YouTubeMaxOptimizer(project_root=tmp_path)

    with pytest.raises(EvidenceValidationError) as exc:
        optimizer.build_report(
            video_id,
            {
                "video_id": video_id,
                "title": "AO VIVO ARMA REFORGER SERVIDOR J4CKASS BR MILSIM E MODS NOVOS",
                "duration_seconds": 13654,
                "published_at": "2026-08-16T04:57:33Z",
                "privacy_status": "public",
            },
        )

    assert "VIDEO_WATCH_MISMATCH" in str(exc.value)


def test_extracts_current_vidiq_keyword_payload_shape():
    research = {
        "keyword_research": {
            "status": "AVAILABLE",
            "result": {
                "tool": "vidiq_keyword_research",
                "is_error": False,
                "data": {
                    "relatedKeywords": [
                        {
                            "keyword": "arma reforger ps5 gameplay",
                            "volume": 54.4,
                            "competition": 13.9,
                            "overall": 67.1,
                            "estimatedMonthlySearch": 4437,
                            "countryVolume": 1200,
                        }
                    ]
                },
            },
        }
    }

    keywords, sources = YouTubeMaxOptimizer._extract_keywords(research)

    assert keywords[0]["keyword"] == "arma reforger ps5 gameplay"
    assert keywords[0]["estimated_monthly_search"] == 4437
    assert keywords[0]["country_volume"] == 1200
    assert sources == ["arma reforger ps5 gameplay"]


def test_normalizes_real_source_oriented_brazil_global_and_channel_research():
    research = {
        "keyword_research": {
            "status": "AVAILABLE",
            "variants": {
                "PT_BR": {
                    "status": "AVAILABLE",
                    "arguments": {"country": "BR"},
                    "result": {
                        "data": "| keyword | volume | competition | overall | estimatedMonthlySearch | countryVolume |\n"
                        "|---|---|---|---|---|---|\n"
                        "| arma reforger ps5 | 0 | 41 | 12 | <750 | 0 |\n"
                        "| arma reforger pve | 8 | null | null | null | null |"
                    },
                },
                "GLOBAL": {
                    "status": "AVAILABLE",
                    "arguments": {},
                    "result": {
                        "data": "| keyword | volume | competition | overall | estimatedMonthlySearch |\n"
                        "|---|---|---|---|---|\n"
                        "| arma reforger gameplay | 12 | 30 | 22 | <750 |"
                    },
                },
            },
        },
        "youtube_search": {
            "status": "AVAILABLE",
            "region": "BR",
            "items": [{"title": "Arma Reforger PS5 Brasil", "video_id": "br1"}],
        },
        "youtube_search_international": {
            "status": "AVAILABLE",
            "region": "US",
            "items": [{"title": "Arma Reforger tactical gameplay", "video_id": "us1"}],
        },
        "youtube_trending": {
            "status": "AVAILABLE",
            "items": [{"title": "Arma Reforger tactical trend Brasil", "views": 123}],
        },
        "channel_history": {
            "status": "AVAILABLE",
            "items": [{"title": "Our previous Arma Reforger video", "views": 456}],
        },
    }
    evidence = _sample_evidence("video123")
    evidence["title"] = "Arma Reforger PS5 firefight"
    evidence["narrative"] = "Arma Reforger PS5 firefight with tactical squad combat."
    evidence["research"] = research

    normalized = YouTubeMaxOptimizer._normalize_evidence(
        YouTubeMaxOptimizer(), evidence, "video123", None
    )

    keywords = [row for row in normalized["keywords"] if row.get("market")]
    assert [(row["keyword"], row["market"]) for row in keywords] == [
        ("arma reforger ps5", "BR"),
        ("arma reforger pve", "BR"),
        ("arma reforger gameplay", "GLOBAL"),
    ]
    # A real zero is retained; null metrics stay absent rather than becoming 0.
    assert keywords[0]["volume"] == "0"
    assert keywords[0]["country_volume"] == "0"
    assert "competition" not in keywords[1]
    assert "estimated_monthly_search" not in keywords[1]
    assert {item["source"] for item in normalized["trending"]} >= {
        "YOUTUBE_TRENDING",
        "YOUTUBE_SEARCH_BR",
        "YOUTUBE_SEARCH_INTERNATIONAL",
    }
    assert normalized["source_evidence"]["market_research_sources"] == {
        "brazilian_search": "AVAILABLE",
        "international_search": "AVAILABLE",
        "brazilian_trending": "AVAILABLE",
        "own_channel_history": "AVAILABLE",
        "own_analytics": "UNKNOWN",
        "keyword_research": "AVAILABLE",
        "vidiq": "AVAILABLE",
    }


def test_normalizes_persisted_provider_payloads_and_keeps_evidence_in_final_changeset(tmp_path):
    video_id = "evidence123"
    run_dir = tmp_path / "storage" / "analysis_runs" / video_id
    run_dir.mkdir(parents=True)
    research = {
        "youtube_search": {
            "status": "AVAILABLE",
            "provider": "YouTubeSearchProvider",
            "payload": {
                "query": "Arma Reforger PS5",
                "items": [
                    {
                        "video_id": "br-video",
                        "title": "Arma Reforger PS5 Brasil",
                        "region_code": "BR",
                    },
                    {
                        "video_id": "us-video",
                        "title": "Arma Reforger tactical gameplay",
                        "region_code": "US",
                    },
                ],
            },
        },
        "channel_history": {
            "status": "AVAILABLE",
            "provider": "ChannelHistoryProvider",
            "payload": {
                "channel": "BertoRCSBPlays",
                "items": [
                    {"video_id": "own-video", "title": "Arma Reforger PS5 AO VIVO", "views": 321}
                ],
            },
        },
        "analytics": {
            "status": "AVAILABLE",
            "provider": "YouTubeAnalyticsEvidenceProvider",
            "payload": {
                "window_days": 90,
                "search_terms": [{"insightTrafficSourceDetail": "arma reforger ps5", "views": 12}],
                "traffic_sources": [{"insightTrafficSourceType": "YT_SEARCH", "views": 12}],
                "recent_videos": [
                    {"video_id": video_id, "views": 45, "averageViewPercentage": 32.5}
                ],
            },
        },
        "vidiq": {"status": "SKIPPED"},
        "trending_videos": {
            "status": "AVAILABLE",
            "variants": {
                "PT_BR": {
                    "status": "AVAILABLE",
                    "result": {
                        "data": {
                            "videos": [
                                {
                                    "videoId": "trend-br",
                                    "videoTitle": "Arma Reforger Brasil",
                                    "viewCount": 900,
                                }
                            ]
                        }
                    },
                },
                "EN_GLOBAL": {
                    "status": "AVAILABLE",
                    "result": {
                        "data": {
                            "videos": [
                                {
                                    "videoId": "trend-global",
                                    "videoTitle": "Arma Reforger tactical",
                                    "viewCount": 1200,
                                }
                            ]
                        }
                    },
                },
            },
        },
    }
    evidence = _sample_evidence(video_id)
    evidence["research"] = research
    evidence_path = run_dir / "evidence.json"
    evidence_path.write_text(
        json.dumps({"evidence": evidence}, ensure_ascii=False), encoding="utf-8"
    )
    _write_run(
        run_dir, "run-evidence", "COMPLETED", str(evidence_path), "2026-11-20T00:00:00+00:00"
    )

    report = YouTubeMaxOptimizer(project_root=tmp_path).build_report(
        video_id,
        {"video_id": video_id, "title": "Arma Reforger PS5 firefight", "duration_seconds": 120},
    )
    changeset_path = next((tmp_path / "storage" / "changesets").glob("*.json"))
    changeset = json.loads(changeset_path.read_text(encoding="utf-8"))

    assert "READY_FOR_REVIEW" in report
    assert "SEO EVIDENCE SUMMARY:" in report
    assert "YOUTUBE_SEARCH_BR" in report and "YOUTUBE_SEARCH_US" in report
    assert changeset["evidence"]["source_provenance"]["YOUTUBE_SEARCH_BR"]["item_count"] == 1
    assert changeset["evidence"]["source_provenance"]["YOUTUBE_SEARCH_US"]["item_count"] == 1
    assert changeset["evidence"]["source_provenance"]["CHANNEL_HISTORY"]["item_count"] == 1
    assert changeset["evidence"]["analytics"]["recent_videos"][0]["averageViewPercentage"] == 32.5
    assert (
        changeset["evidence"]["market_research"]["own_channel_references"][0]["video_id"]
        == "own-video"
    )
    assert changeset["evidence"]["market_research"]["sources"]["vidiq"] == "AVAILABLE"
    trend_rows = changeset["evidence"]["market_research"]["trending_references"]
    assert [(row["video_id"], row.get("region", row.get("region_code"))) for row in trend_rows] == [
        ("trend-br", "PT_BR"),
        ("trend-global", "EN_GLOBAL"),
        ("br-video", "BR"),
        ("us-video", "US"),
    ]
    assert changeset["remote_write"] == "NOT_EXECUTED"

    vidiq_analytics = {"status": "FAILED", "tool": "vidiq_channel_analytics"}
    assert (
        YouTubeMaxOptimizer._normalize_analytics(None, vidiq_analytics)["status"] == "UNAVAILABLE"
    )
    unavailable_analytics = YouTubeMaxOptimizer._normalize_analytics(None, None)
    assert "traffic_sources" not in unavailable_analytics
    uncollected = YouTubeMaxOptimizer._source_provenance({})
    assert uncollected["YOUTUBE_ANALYTICS"] == {"status": "NOT_COLLECTED", "item_count": None}
    assert "VIDIQ_ANALYTICS" in YouTubeMaxOptimizer._source_provenance(
        {"analytics": vidiq_analytics}
    )


def test_keyword_fallback_without_vidiq_uses_search_titles_without_metrics():
    research = {
        "youtube_search": {
            "status": "AVAILABLE",
            "items": [
                {"title": "Arma Reforger PS5 gameplay Brasil", "region_code": "BR"},
                {"title": "Arma Reforger tactical squad gameplay", "region_code": "US"},
            ],
        },
    }

    keywords, _sources = YouTubeMaxOptimizer._extract_keywords(research)

    assert [item["keyword"] for item in keywords] == [
        "Arma Reforger PS5 gameplay Brasil",
        "Arma Reforger tactical squad gameplay",
    ]
    assert [(item["source"], item["market"]) for item in keywords] == [
        ("YOUTUBE_SEARCH_TITLE_BR", "BR"),
        ("YOUTUBE_SEARCH_TITLE_INTERNATIONAL", "US"),
    ]
    assert all("volume" not in item and "competition" not in item for item in keywords)
